import csv
import os
from datetime import date, datetime

from django.contrib import messages
from django.contrib.auth.hashers import check_password
from django.http import HttpResponse
from django.shortcuts import redirect, render
from django.utils.http import urlencode
from django.views.decorators.csrf import ensure_csrf_cookie
from django.views.decorators.http import require_POST

from .forms import AdmissionForm, CourseForm, PaymentForm, StudentForm
from .models import Activity, Admission, Analytics, Course, Payment, Student, LoginGuard, money
from .security import admin_required


def _int(value, default=1):
    try:
        return max(1, int(value))
    except (TypeError, ValueError):
        return default


def _client_ip(request):
    return request.META.get("REMOTE_ADDR", "unknown")


def _csv_response(filename, header, rows):
    response = HttpResponse(content_type="text/csv; charset=utf-8")
    response["Content-Disposition"] = f'attachment; filename="{filename}"'
    response.write("﻿")  # BOM so Excel opens UTF-8 (₹, Tamil names) correctly
    writer = csv.writer(response)
    writer.writerow(header)
    for row in rows:
        # Neutralise spreadsheet formula injection (=, +, -, @ at the start of a cell).
        writer.writerow(["'" + str(v) if isinstance(v, str) and v[:1] in "=+-@" else v for v in row])
    return response


# ── Authentication ──────────────────────────────────────────────────────────
@ensure_csrf_cookie
def login_view(request):
    if request.session.get("admin_authenticated"):
        return redirect("dashboard")
    error = ""
    if request.method == "POST":
        username = request.POST.get("username", "").strip()
        password = request.POST.get("password", "")
        ip = _client_ip(request)
        expected_user = os.getenv("ADMIN_USERNAME", "admin")
        expected_email = os.getenv("ADMIN_EMAIL", "")
        password_hash = os.getenv("ADMIN_PASSWORD_HASH", "")
        if LoginGuard.locked(ip, username):
            error = "Too many failed attempts. Please wait 15 minutes and try again."
        elif (username.lower() in {expected_user.lower(), expected_email.lower()} - {""}
              and password_hash and check_password(password, password_hash)):
            LoginGuard.clear(ip, username)
            request.session.cycle_key()
            request.session["admin_authenticated"] = True
            request.session["admin_username"] = expected_user
            # "Keep me signed in" → 14 days; otherwise 8 hours.
            request.session.set_expiry(60 * 60 * 24 * 14 if request.POST.get("remember") else 60 * 60 * 8)
            Activity.log("login", "auth", expected_user, f"{expected_user} signed in", user=expected_user)
            next_url = request.GET.get("next", "")
            return redirect(next_url if next_url.startswith("/") and not next_url.startswith("//") else "dashboard")
        else:
            LoginGuard.fail(ip, username)
            error = "Invalid username/email or password."
    return render(request, "login.html", {"error": error})


@require_POST
def logout_view(request):
    request.session.flush()
    messages.success(request, "You have safely signed out.")
    return redirect("login")


# ── Dashboard & reports ─────────────────────────────────────────────────────
@admin_required
def dashboard(request):
    stats = Analytics.overview()
    courses = Course.with_stats()
    hour = datetime.now().hour
    greeting = "Good morning" if hour < 12 else "Good afternoon" if hour < 17 else "Good evening"
    chart = {
        "courseLabels": [c["course_name"] for c in courses],
        "courseCounts": [c["enrolled_count"] for c in courses],
        "collected": stats["fees_collected"], "pending": stats["pending_total"],
        "monthly": Analytics.monthly_collections(),
        "methods": Analytics.by_method(),
    }
    return render(request, "dashboard.html", {
        **stats, "greeting": greeting, "chart": chart,
        "recent_students": Student.search({}, page=1, page_size=6)["rows"],
        "top_pending": Analytics.top_pending(),
        "activity": Activity.recent(8),
    })


@admin_required
def reports(request):
    courses = Course.with_stats()
    totals = {k: sum(c[k] for c in courses) for k in ("enrolled_count", "active_count", "expected", "collected", "pending")}
    totals["collection_rate"] = round(100 * totals["collected"] / totals["expected"]) if totals["expected"] else 0
    chart = {"monthly": Analytics.monthly_collections(12), "methods": Analytics.by_method(),
             "gender": Analytics.gender_split(), "cities": Analytics.city_split(),
             "courseLabels": [c["course_name"] for c in courses],
             "courseCollected": [c["collected"] for c in courses],
             "coursePending": [c["pending"] for c in courses]}
    return render(request, "reports.html", {"courses": courses, "totals": totals, "chart": chart,
                                            "methods": chart["methods"], "admission_counts": Admission.counts()})


@admin_required
def activity(request):
    entity = request.GET.get("entity", "")
    return render(request, "activity.html", {"activity": Activity.recent(200, entity or None), "entity": entity})


# ── Students ────────────────────────────────────────────────────────────────
def _student_filters(request):
    g = request.GET
    return {k: g.get(k, "").strip() for k in ("q", "course", "status", "fee", "from", "to")}


@admin_required
def students(request):
    f = _student_filters(request)
    filt = Student.build_filter(f["q"], f["course"], f["status"], f["from"], f["to"])
    result = Student.search(filt, fee_status=f["fee"], page=_int(request.GET.get("page")))
    query = urlencode({k: v for k, v in f.items() if v})
    return render(request, "students.html", {**result, "students": result["rows"], "courses": Course.all(),
                                             "filters": f, "query": query})


@admin_required
def students_export(request):
    f = _student_filters(request)
    filt = Student.build_filter(f["q"], f["course"], f["status"], f["from"], f["to"])
    rows = Student.search(filt, fee_status=f["fee"], page=1, page_size=100000)["rows"]
    return _csv_response(f"students-{date.today()}.csv",
                         ["Student ID", "Name", "Email", "Phone", "City", "Guardian", "Course", "Admission date",
                          "Course fee", "Paid", "Pending", "Fee status", "Status"],
                         [[s["student_id"], s["full_name"], s["email"], s.get("phone", ""), s.get("city", ""),
                           s.get("guardian_name", ""), s["course_name"], s.get("admission_date", ""), s["course_fee"],
                           s["total_paid"], s["pending_balance"], s["fee_status"], s["status"]] for s in rows])


@admin_required
def student_add(request):
    initial = {"course_id": request.GET.get("course", "")}
    course = Course.get(initial["course_id"]) if initial["course_id"] else None
    if course:
        initial["course_fee"] = course["course_fee"]
    form = StudentForm(request.POST or None, initial=initial)
    if request.method == "POST" and form.is_valid():
        data = dict(form.cleaned_data)
        course = Course.get(data["course_id"])
        if Student.email_taken(data["email"]):
            form.add_error("email", "A student with this email already exists.")
        elif course.get("capacity") and Course.with_stats(course["course_id"])[0]["enrolled_count"] >= course["capacity"]:
            form.add_error("course_id", f"{course['course_name']} is full ({int(course['capacity'])} seats).")
        else:
            student_id = Student.create(data)
            messages.success(request, f"Student {student_id} added and admitted to {course['course_name']}.")
            return redirect("student_detail", student_id=student_id)
    return render(request, "form_page.html", {"form": form, "page_title": "Add student", "back_url": "students",
                                              "eyebrow": "NEW ENROLMENT",
                                              "intro": "An admission record is created automatically. "
                                                       "Add an initial payment if the student paid today."})


@admin_required
def student_detail(request, student_id):
    s = Student.get(student_id)
    if not s:
        messages.error(request, "Student not found.")
        return redirect("students")
    return render(request, "student_detail.html", {
        "student": s, "course": Course.get(s.get("course_id", "")),
        "payments": Payment.list({"student_id": student_id}),
        "admissions": Admission.list(student_id=student_id),
        "timeline": Student.timeline(student_id),
    })


@admin_required
def student_card(request, student_id):
    s = Student.get(student_id)
    if not s:
        messages.error(request, "Student not found.")
        return redirect("students")
    return render(request, "student_card.html", {"student": s, "course": Course.get(s.get("course_id", ""))})


@admin_required
def student_edit(request, student_id):
    old = Student.raw(student_id)
    if not old:
        messages.error(request, "Student not found.")
        return redirect("students")
    initial = {k: old.get(k) for k in Student.EDITABLE}
    form = StudentForm(request.POST or None, initial=initial, editing=True)
    if request.method == "POST" and form.is_valid():
        data = form.cleaned_data
        if Student.email_taken(data["email"], exclude_id=student_id):
            form.add_error("email", "Email already belongs to another student.")
        else:
            Student.update(student_id, data)
            messages.success(request, "Student details updated.")
            return redirect("student_detail", student_id=student_id)
    return render(request, "form_page.html", {"form": form, "page_title": f"Edit {old.get('full_name')}",
                                              "back_url": "students", "eyebrow": student_id,
                                              "intro": "Changing the course records a transfer admission. "
                                                       "Payments are managed from the payment ledger."})


@admin_required
@require_POST
def student_delete(request, student_id):
    if Student.raw(student_id):
        Student.delete(student_id)
        messages.success(request, "Student deleted. Their payment records were kept for your accounts.")
    return redirect("students")


# ── Courses ─────────────────────────────────────────────────────────────────
@admin_required
def courses(request):
    return render(request, "courses.html", {"courses": Course.with_stats()})


@admin_required
def course_detail(request, course_id):
    rows = Course.with_stats(course_id)
    if not rows:
        messages.error(request, "Course not found.")
        return redirect("courses")
    roster = Student.search({"course_id": course_id}, page=1, page_size=1000, sort={"full_name": 1})["rows"]
    return render(request, "course_detail.html", {"course": rows[0], "roster": roster})


def _course_form_view(request, course_id=None):
    old = Course.get(course_id) if course_id else None
    if course_id and not old:
        messages.error(request, "Course not found.")
        return redirect("courses")
    form = CourseForm(request.POST or None, initial=old)
    if request.method == "POST" and form.is_valid():
        d = form.cleaned_data
        if Course.name_taken(d["course_name"], exclude_id=course_id):
            form.add_error("course_name", "A course with this name already exists.")
        elif course_id:
            Course.update(course_id, d)
            messages.success(request, "Course updated. Existing students keep the fee they joined with.")
            return redirect("course_detail", course_id=course_id)
        else:
            new_id = Course.create(d)
            messages.success(request, f"Course {new_id} created.")
            return redirect("course_detail", course_id=new_id)
    return render(request, "form_page.html", {"form": form, "back_url": "courses", "eyebrow": "LEARNING PROGRAMMES",
                                              "page_title": f"Edit {old['course_name']}" if old else "Add course"})


@admin_required
def course_add(request):
    return _course_form_view(request)


@admin_required
def course_edit(request, course_id):
    return _course_form_view(request, course_id)


@admin_required
@require_POST
def course_delete(request, course_id):
    if Course.delete(course_id):
        messages.success(request, "Course deleted.")
        return redirect("courses")
    messages.error(request, "This course has students or admissions linked to it. "
                            "Mark it Inactive instead, or move the students first.")
    return redirect("course_detail", course_id=course_id)


# ── Admissions ──────────────────────────────────────────────────────────────
@admin_required
def admissions(request):
    status = request.GET.get("status", "")
    return render(request, "admissions.html", {"admissions": Admission.list(status=status), "status": status,
                                               "counts": Admission.counts(), "statuses": Admission.STATUSES})


@admin_required
def admission_add(request):
    initial = {"student_id": request.GET.get("student", "")}
    form = AdmissionForm(request.POST or None, initial=initial)
    if request.method == "POST" and form.is_valid():
        number = Admission.create(form.cleaned_data)
        messages.success(request, f"Admission {number} recorded.")
        return redirect("admissions")
    return render(request, "form_page.html", {"form": form, "page_title": "Record admission",
                                              "back_url": "admissions", "eyebrow": "ENROLMENT PIPELINE"})


@admin_required
@require_POST
def admission_status(request, number):
    if Admission.set_status(number, request.POST.get("status", "")):
        messages.success(request, f"Admission {number} updated.")
    else:
        messages.error(request, "Could not update that admission.")
    return redirect(request.POST.get("next") if str(request.POST.get("next", "")).startswith("/") else "admissions")


# ── Payments ────────────────────────────────────────────────────────────────
def _payment_filters(request):
    return {k: request.GET.get(k, "").strip() for k in ("student", "method", "from", "to")}


@admin_required
def payments(request):
    f = _payment_filters(request)
    rows = Payment.list(Payment.build_filter(f["student"], f["method"], f["from"], f["to"]))
    return render(request, "payments.html", {
        "payments": rows, "filters": f, "methods": Payment.METHODS,
        "students": Student.choices(), "total": sum(p["amount"] for p in rows),
        "query": urlencode({k: v for k, v in f.items() if v}),
    })


@admin_required
def payments_export(request):
    f = _payment_filters(request)
    rows = Payment.list(Payment.build_filter(f["student"], f["method"], f["from"], f["to"]), limit=100000)
    return _csv_response(f"payments-{date.today()}.csv",
                         ["Receipt", "Date", "Student ID", "Student", "Method", "Reference", "Amount", "Notes"],
                         [[p["payment_id"], p["payment_date"], p["student_id"], p["student_name"], p["method"],
                           p.get("reference", ""), p["amount"], p.get("notes", "")] for p in rows])


@admin_required
def payment_add(request):
    student_id = request.GET.get("student", "")
    initial = {"student_id": student_id}
    if student_id and (s := Student.get(student_id)):
        initial["amount"] = s["pending_balance"] or None
    form = PaymentForm(request.POST or None, initial=initial)
    if request.method == "POST" and form.is_valid():
        d = form.cleaned_data
        s = Student.get(d["student_id"])
        if money(d["amount"]) > s["pending_balance"]:
            form.add_error("amount", f"Payment exceeds the remaining balance of ₹{s['pending_balance']:,.2f}.")
        else:
            pid = Payment.create(d)
            messages.success(request, f"Payment {pid} recorded.")
            return redirect("receipt", payment_id=pid)
    return render(request, "form_page.html", {"form": form, "page_title": "Record payment", "back_url": "payments",
                                              "eyebrow": "FEE COLLECTION",
                                              "intro": "Each student's outstanding balance is shown in the list."})


@admin_required
def receipt(request, payment_id):
    p = Payment.list({"payment_id": payment_id}, limit=1)
    if not p:
        messages.error(request, "Payment receipt not found.")
        return redirect("payments")
    p = p[0]
    s = Student.get(p["student_id"])
    course = Course.get(s["course_id"]) if s else None
    return render(request, "receipt.html", {"payment": p, "student": s, "course": course})
