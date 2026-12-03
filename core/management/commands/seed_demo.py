"""Fill MongoDB with realistic demo data, or remove it again.

    python manage.py seed_demo           # add demo courses, students, payments
    python manage.py seed_demo --clear   # remove only the demo records

Every demo document is tagged {"demo": true}, so --clear never touches real data.
"""
import random
from datetime import date, timedelta

from django.core.management.base import BaseCommand

from core.db import get_db
from core.models import Admission, Course, Payment, Student

COURSES = [
    ("Python Full Stack (Demo)", "6 months", 35000, 30, "Mrs. Priya Raman", "Mon–Fri, 9–11 AM",
     "Python, Django, REST APIs, MongoDB and deployment."),
    ("Data Science & AI (Demo)", "8 months", 48000, 25, "Mr. Arjun Kumar", "Mon–Fri, 2–4 PM",
     "Statistics, pandas, machine learning and model deployment."),
    ("Tally Prime with GST (Demo)", "3 months", 12000, 40, "Mr. Senthil Nathan", "Mon–Sat, 6–7:30 PM",
     "Accounting, inventory, GST returns and payroll in Tally."),
    ("Spoken English (Demo)", "2 months", 6000, 35, "Ms. Divya S", "Sat–Sun, 10 AM–1 PM",
     "Confidence-building conversation and interview practice."),
    ("Web Design (Demo)", "4 months", 18000, 30, "Mr. Karthik V", "Mon–Fri, 4–6 PM",
     "HTML, CSS, JavaScript, Figma and responsive design."),
]
FIRST = ["Aarav", "Diya", "Karthik", "Meena", "Rahul", "Sneha", "Vignesh", "Priya", "Arjun", "Kavya",
         "Harish", "Lakshmi", "Naveen", "Divya", "Surya", "Anitha", "Rohit", "Keerthana", "Manoj", "Swathi",
         "Gokul", "Nithya", "Pranav", "Revathi", "Sanjay", "Janani", "Ajay", "Pooja"]
LAST = ["Kumar", "Raman", "Subramanian", "Natarajan", "Iyer", "Krishnan", "Rajan", "Murugan", "Selvam", "Pillai"]
CITIES = ["Chennai", "Coimbatore", "Madurai", "Tiruchirappalli", "Salem", "Erode", "Vellore", "Tirunelveli"]


class Command(BaseCommand):
    help = "Add (or --clear) demo data tagged demo=true."

    def add_arguments(self, parser):
        parser.add_argument("--clear", action="store_true", help="Remove demo records only")
        parser.add_argument("--students", type=int, default=28)

    def handle(self, *args, **opts):
        db = get_db()
        if opts["clear"]:
            ids = [s["student_id"] for s in db.students.find({"demo": True}, {"student_id": 1})]
            cids = [c["course_id"] for c in db.courses.find({"demo": True}, {"course_id": 1})]
            pids = [p["payment_id"] for p in db.payments.find({"student_id": {"$in": ids}}, {"payment_id": 1})]
            aids = [a["admission_number"] for a in db.admissions.find({"student_id": {"$in": ids}}, {"admission_number": 1})]
            r = [db.payments.delete_many({"student_id": {"$in": ids}}).deleted_count,
                 db.admissions.delete_many({"student_id": {"$in": ids}}).deleted_count,
                 db.students.delete_many({"demo": True}).deleted_count,
                 db.courses.delete_many({"demo": True, "course_id": {"$in": cids}}).deleted_count]
            db.activity.delete_many({"entity_id": {"$in": ids + cids + pids + aids}})
            self.stdout.write(self.style.SUCCESS(
                f"Removed {r[2]} students, {r[3]} courses, {r[1]} admissions, {r[0]} payments (demo only)."))
            return

        if db.courses.find_one({"demo": True}):
            self.stdout.write(self.style.WARNING("Demo data already exists. Run with --clear first to recreate it."))
            return

        rng = random.Random(42)
        course_ids = []
        for name, duration, fee, cap, teacher, schedule, desc in COURSES:
            cid = Course.create({"course_name": name, "duration": duration, "course_fee": fee, "capacity": cap,
                                 "instructor": teacher, "schedule": schedule, "description": desc, "status": "Active"})
            db.courses.update_one({"course_id": cid}, {"$set": {"demo": True}})
            course_ids.append((cid, fee))

        today = date.today()
        used = set()
        for i in range(opts["students"]):
            first, last = rng.choice(FIRST), rng.choice(LAST)
            while (first, last) in used:
                first, last = rng.choice(FIRST), rng.choice(LAST)
            used.add((first, last))
            cid, fee = rng.choice(course_ids)
            joined = today - timedelta(days=rng.randint(5, 330))
            discount = rng.choice([0, 0, 0, 0.1])
            sid = Student.create({
                "full_name": f"{first} {last}", "email": f"{first}.{last}.{i}@example.com".lower(),
                "phone": f"+91 9{rng.randint(100000000, 999999999)}",
                "date_of_birth": date(rng.randint(1996, 2007), rng.randint(1, 12), rng.randint(1, 28)),
                "gender": "Female" if first in {"Diya", "Meena", "Sneha", "Priya", "Kavya", "Lakshmi", "Divya",
                                                 "Anitha", "Keerthana", "Swathi", "Nithya", "Revathi", "Janani",
                                                 "Pooja"} else "Male",
                "guardian_name": f"{rng.choice(FIRST)} {last}", "guardian_phone": f"+91 9{rng.randint(100000000, 999999999)}",
                "city": rng.choice(CITIES), "address": "", "course_id": cid, "admission_date": joined,
                "course_fee": round(fee * (1 - discount)), "status": rng.choice(["Active"] * 8 + ["Completed", "Inactive"]),
                "initial_payment": 0, "initial_method": "Cash",
            })
            db.students.update_one({"student_id": sid}, {"$set": {"demo": True}})
            # Instalments: some fully paid, some partial, a few unpaid.
            total = round(fee * (1 - discount))
            plan = rng.choice([1.0, 1.0, 0.75, 0.5, 0.5, 0.25, 0])
            remaining = round(total * plan)
            pay_day = joined
            while remaining > 0:
                amount = min(remaining, rng.choice([total // 4, total // 2, total]) or remaining)
                pay_day = min(today, pay_day + timedelta(days=rng.randint(0, 40)))
                Payment.create({"student_id": sid, "amount": amount, "payment_date": pay_day,
                                "method": rng.choice(["UPI", "UPI", "Cash", "Bank Transfer", "Card"]),
                                "reference": f"TXN{rng.randint(10**8, 10**9)}", "notes": "Demo instalment"})
                remaining -= amount

        pending = db.admissions.find({"student_id": {"$in": [s["student_id"] for s in db.students.find({"demo": True})]}}).limit(3)
        for a in pending:
            Admission.set_status(a["admission_number"], "Pending")
        self.stdout.write(self.style.SUCCESS(
            f"Added {len(COURSES)} demo courses and {opts['students']} demo students with payments."))
