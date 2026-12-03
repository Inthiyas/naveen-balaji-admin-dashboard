"""MongoDB model layer.

Each model class wraps one collection and owns its queries, so views never
build raw Mongo filters themselves. The relationships ("mapping") are:

    Course 1 ── * Student          (student.course_id → course.course_id)
    Student 1 ── * Admission       (admission.student_id, admission.course_id)
    Student 1 ── * Payment         (payment.student_id)

A student's fee is a snapshot (student.course_fee) taken from the course when
they join, so later course-fee changes don't rewrite what existing students owe.
Balances are always computed from the payment ledger, never stored.
"""
import re
from datetime import date, datetime, timedelta, timezone

from bson import ObjectId
from pymongo import ReturnDocument

from .db import get_db

COLLATION_CI = {"locale": "en", "strength": 2}
PAGE_SIZE = 25


def now():
    return datetime.now(timezone.utc)


def money(value):
    try:
        return round(float(value or 0), 2)
    except (TypeError, ValueError):
        return 0.0


def serial(doc):
    """Make a Mongo document template-friendly."""
    if not doc:
        return doc
    result = dict(doc)
    result["id"] = str(result.pop("_id", ""))
    for key, value in list(result.items()):
        if isinstance(value, ObjectId):
            result[key] = str(value)
        elif isinstance(value, datetime):
            result[key + "_dt"] = value
            result[key] = value.astimezone().strftime("%Y-%m-%d %H:%M") if key.endswith("_at") else value.strftime("%Y-%m-%d")
        elif isinstance(value, date):
            result[key] = value.isoformat()
    return result


def iso(value):
    return value.isoformat() if isinstance(value, date) else value


def next_sequence(name):
    """Atomic counter → readable sequential IDs (e.g. NBI-2026-0001)."""
    doc = get_db().counters.find_one_and_update(
        {"_id": name}, {"$inc": {"seq": 1}}, upsert=True, return_document=ReturnDocument.AFTER)
    return doc["seq"]


def safe_regex(text):
    return {"$regex": re.escape(text), "$options": "i"}


class Activity:
    @staticmethod
    def log(action, entity, entity_id, summary, user="admin"):
        get_db().activity.insert_one({"action": action, "entity": entity, "entity_id": entity_id,
                                      "summary": summary, "user": user, "created_at": now()})

    @staticmethod
    def recent(limit=50, entity=None):
        filt = {"entity": entity} if entity else {}
        return [serial(a) for a in get_db().activity.find(filt).sort("created_at", -1).limit(limit)]


class Course:
    col = staticmethod(lambda: get_db().courses)

    @classmethod
    def get(cls, course_id):
        return serial(cls.col().find_one({"course_id": course_id}))

    @classmethod
    def all(cls, active_only=False):
        filt = {"status": "Active"} if active_only else {}
        return [serial(c) for c in cls.col().find(filt).sort("course_name", 1)]

    @classmethod
    def name_taken(cls, name, exclude_id=None):
        filt = {"course_name": name.strip()}
        if exclude_id:
            filt["course_id"] = {"$ne": exclude_id}
        return cls.col().find_one(filt, collation=COLLATION_CI) is not None

    @classmethod
    def create(cls, data):
        course_id = f"CRS-{next_sequence('course'):03d}"
        doc = {**data, "course_id": course_id, "course_name": data["course_name"].strip(),
               "course_fee": money(data["course_fee"]), "created_at": now()}
        cls.col().insert_one(doc)
        Activity.log("created", "course", course_id, f"Course “{doc['course_name']}” created")
        return course_id

    @classmethod
    def update(cls, course_id, data):
        data = {**data, "course_name": data["course_name"].strip(), "course_fee": money(data["course_fee"]),
                "updated_at": now()}
        cls.col().update_one({"course_id": course_id}, {"$set": data})
        Activity.log("updated", "course", course_id, f"Course “{data['course_name']}” updated")

    @classmethod
    def delete(cls, course_id):
        """Only allowed when no student or admission references the course."""
        db = get_db()
        if db.students.count_documents({"course_id": course_id}) or db.admissions.count_documents({"course_id": course_id}):
            return False
        course = cls.get(course_id)
        cls.col().delete_one({"course_id": course_id})
        Activity.log("deleted", "course", course_id, f"Course “{course['course_name']}” deleted")
        return True

    @classmethod
    def with_stats(cls, course_id=None):
        """Course → students → payments mapping with revenue figures per course."""
        match = {"course_id": course_id} if course_id else {}
        pipeline = [
            {"$match": match},
            {"$lookup": {"from": "students", "localField": "course_id", "foreignField": "course_id", "as": "students"}},
            {"$lookup": {"from": "payments", "localField": "students.student_id", "foreignField": "student_id", "as": "payments"}},
            {"$addFields": {
                "enrolled_count": {"$size": "$students"},
                "active_count": {"$size": {"$filter": {"input": "$students", "cond": {"$eq": ["$$this.status", "Active"]}}}},
                "expected": {"$sum": "$students.course_fee"},
                "collected": {"$sum": "$payments.amount"},
            }},
            {"$addFields": {"pending": {"$max": [0, {"$subtract": ["$expected", "$collected"]}]}}},
            {"$project": {"students": 0, "payments": 0}},
            {"$sort": {"course_name": 1}},
        ]
        rows = []
        for c in cls.col().aggregate(pipeline):
            c = serial(c)
            c["collection_rate"] = round(100 * c["collected"] / c["expected"]) if c["expected"] else 0
            cap = c.get("capacity")
            c["seats_left"] = max(0, int(cap) - c["enrolled_count"]) if cap else None
            c["fill_rate"] = min(100, round(100 * c["enrolled_count"] / cap)) if cap else None
            rows.append(c)
        return rows


class Student:
    col = staticmethod(lambda: get_db().students)
    EDITABLE = ["full_name", "email", "phone", "date_of_birth", "gender", "guardian_name", "guardian_phone",
                "address", "city", "course_id", "admission_date", "course_fee", "status"]

    @classmethod
    def get(cls, student_id):
        rows = cls.search({"student_id": student_id}, page=1)["rows"]
        return rows[0] if rows else None

    @classmethod
    def raw(cls, student_id):
        return cls.col().find_one({"student_id": student_id})

    @classmethod
    def email_taken(cls, email, exclude_id=None):
        filt = {"email": email.lower()}
        if exclude_id:
            filt["student_id"] = {"$ne": exclude_id}
        return cls.col().find_one(filt) is not None

    @staticmethod
    def build_filter(q="", course="", status="", date_from="", date_to=""):
        filt = {}
        if q:
            filt["$or"] = [{f: safe_regex(q)} for f in ("full_name", "student_id", "email", "phone", "city")]
        if course:
            filt["course_id"] = course
        if status:
            filt["status"] = status
        if date_from or date_to:
            filt["admission_date"] = {}
            if date_from:
                filt["admission_date"]["$gte"] = date_from
            if date_to:
                filt["admission_date"]["$lte"] = date_to
        return filt

    @classmethod
    def search(cls, filt, fee_status="", page=1, page_size=PAGE_SIZE, sort=None):
        """Students joined with their course and payment totals in one query."""
        pipeline = [
            {"$match": filt},
            {"$lookup": {"from": "courses", "localField": "course_id", "foreignField": "course_id", "as": "course"}},
            {"$lookup": {"from": "payments", "localField": "student_id", "foreignField": "student_id",
                         "pipeline": [{"$project": {"amount": 1}}], "as": "pays"}},
            {"$addFields": {
                "course_name": {"$ifNull": [{"$first": "$course.course_name"}, "Unknown course"]},
                "total_paid": {"$sum": "$pays.amount"},
                "payment_count": {"$size": "$pays"},
            }},
            {"$addFields": {"pending_balance": {"$max": [0, {"$subtract": ["$course_fee", "$total_paid"]}]}}},
            {"$addFields": {"fee_status": {"$switch": {"branches": [
                {"case": {"$lte": ["$pending_balance", 0]}, "then": "Paid"},
                {"case": {"$gt": ["$total_paid", 0]}, "then": "Partial"}], "default": "Unpaid"}}}},
            {"$project": {"course": 0, "pays": 0}},
        ]
        if fee_status:
            pipeline.append({"$match": {"fee_status": fee_status}})
        pipeline.append({"$sort": sort or {"created_at": -1}})
        skip = (max(1, page) - 1) * page_size
        pipeline.append({"$facet": {"rows": [{"$skip": skip}, {"$limit": page_size}], "total": [{"$count": "n"}]}})
        result = next(cls.col().aggregate(pipeline))
        total = result["total"][0]["n"] if result["total"] else 0
        rows = []
        for s in result["rows"]:
            s = serial(s)
            fee = money(s.get("course_fee"))
            s["paid_percent"] = 100 if fee == 0 else min(100, round(100 * s["total_paid"] / fee))
            rows.append(s)
        pages = max(1, -(-total // page_size))
        return {"rows": rows, "total": total, "page": min(page, pages), "pages": pages}

    @classmethod
    def create(cls, data):
        year = date.today().year
        student_id = f"NBI-{year}-{next_sequence(f'student-{year}'):04d}"
        initial = money(data.pop("initial_payment", 0))
        method = data.pop("initial_method", "Cash")
        doc = {k: iso(v) for k, v in data.items()}
        doc.update({"student_id": student_id, "email": data["email"].lower(),
                    "course_fee": money(data["course_fee"]), "created_at": now()})
        cls.col().insert_one(doc)
        # Mapping: every new student gets an approved admission for their course.
        Admission.create({"student_id": student_id, "course_id": doc["course_id"],
                          "admission_date": data["admission_date"], "course_fee": doc["course_fee"],
                          "status": "Approved", "notes": "Created with student record"}, log=False)
        if initial > 0:
            Payment.create({"student_id": student_id, "amount": initial, "payment_date": data["admission_date"],
                            "method": method, "reference": "Initial payment", "notes": "Recorded at admission"})
        Activity.log("created", "student", student_id, f"Student {doc['full_name']} enrolled")
        return student_id

    @classmethod
    def update(cls, student_id, data):
        old = cls.raw(student_id)
        update = {k: iso(v) for k, v in data.items()}
        update.update({"email": data["email"].lower(), "course_fee": money(data["course_fee"]), "updated_at": now()})
        cls.col().update_one({"student_id": student_id}, {"$set": update, "$unset": {"amount_paid": ""}})
        if old and old.get("course_id") != update["course_id"]:
            Admission.create({"student_id": student_id, "course_id": update["course_id"],
                              "admission_date": date.today(), "course_fee": update["course_fee"],
                              "status": "Approved", "notes": f"Transferred from {old.get('course_id')}"}, log=False)
            Activity.log("transferred", "student", student_id,
                         f"{update['full_name']} moved from {old.get('course_id')} to {update['course_id']}")
        else:
            Activity.log("updated", "student", student_id, f"Student {update['full_name']} updated")

    @classmethod
    def delete(cls, student_id):
        doc = cls.raw(student_id)
        cls.col().delete_one({"student_id": student_id})
        get_db().admissions.delete_many({"student_id": student_id})
        # Payment ledger is kept for auditing; name snapshot stays on each payment.
        Activity.log("deleted", "student", student_id, f"Student {doc.get('full_name', student_id)} deleted")

    @classmethod
    def choices(cls):
        """(id, label) list for dropdowns, with outstanding balance in the label."""
        rows = cls.search({}, page=1, page_size=5000, sort={"full_name": 1})["rows"]
        return [(s["student_id"], f"{s['full_name']} · {s['student_id']} · ₹{s['pending_balance']:,.0f} due") for s in rows]

    @staticmethod
    def timeline(student_id):
        db = get_db()
        events = []
        for a in db.admissions.find({"student_id": student_id}):
            events.append({"when": a.get("admission_date", ""), "kind": "admission",
                           "title": f"Admission {a['admission_number']} · {a.get('status')}",
                           "detail": a.get("course_id", "")})
        for p in db.payments.find({"student_id": student_id}):
            events.append({"when": p.get("payment_date", ""), "kind": "payment",
                           "title": f"Paid ₹{money(p.get('amount')):,.2f} via {p.get('method')}",
                           "detail": p.get("payment_id")})
        return sorted(events, key=lambda e: str(e["when"]), reverse=True)


class Admission:
    col = staticmethod(lambda: get_db().admissions)
    STATUSES = ["Approved", "Pending", "Cancelled"]

    @classmethod
    def create(cls, data, log=True):
        number = f"ADM-{date.today().year}-{next_sequence('admission'):04d}"
        doc = {"admission_number": number, "student_id": data["student_id"], "course_id": data["course_id"],
               "admission_date": iso(data["admission_date"]), "course_fee": money(data["course_fee"]),
               "status": data["status"], "notes": data.get("notes", ""), "created_at": now()}
        cls.col().insert_one(doc)
        if log:
            Activity.log("created", "admission", number, f"Admission {number} for {data['student_id']} ({data['status']})")
        return number

    @classmethod
    def set_status(cls, number, status):
        if status not in cls.STATUSES:
            return False
        res = cls.col().update_one({"admission_number": number}, {"$set": {"status": status, "updated_at": now()}})
        if res.matched_count:
            Activity.log("status", "admission", number, f"Admission {number} marked {status}")
        return bool(res.matched_count)

    @classmethod
    def list(cls, status="", student_id=""):
        filt = {}
        if status:
            filt["status"] = status
        if student_id:
            filt["student_id"] = student_id
        pipeline = [
            {"$match": filt}, {"$sort": {"created_at": -1}}, {"$limit": 500},
            {"$lookup": {"from": "students", "localField": "student_id", "foreignField": "student_id", "as": "s"}},
            {"$lookup": {"from": "courses", "localField": "course_id", "foreignField": "course_id", "as": "c"}},
            {"$addFields": {"student_name": {"$ifNull": [{"$first": "$s.full_name"}, "Deleted student"]},
                            "course_name": {"$ifNull": [{"$first": "$c.course_name"}, "Deleted course"]}}},
            {"$project": {"s": 0, "c": 0}},
        ]
        return [serial(a) for a in cls.col().aggregate(pipeline)]

    @classmethod
    def counts(cls):
        return {r["_id"]: r["n"] for r in cls.col().aggregate([{"$group": {"_id": "$status", "n": {"$sum": 1}}}])}


class Payment:
    col = staticmethod(lambda: get_db().payments)
    METHODS = ["Cash", "UPI", "Bank Transfer", "Card", "Cheque", "Other"]

    @classmethod
    def get(cls, payment_id):
        return serial(cls.col().find_one({"payment_id": payment_id}))

    @classmethod
    def total_for(cls, student_id):
        res = list(cls.col().aggregate([{"$match": {"student_id": student_id}},
                                        {"$group": {"_id": None, "t": {"$sum": "$amount"}}}]))
        return money(res[0]["t"]) if res else 0.0

    @classmethod
    def create(cls, data):
        year = date.today().year
        payment_id = f"RCPT-{year}-{next_sequence(f'payment-{year}'):05d}"
        student = Student.raw(data["student_id"]) or {}
        doc = {"payment_id": payment_id, "student_id": data["student_id"],
               "student_name": student.get("full_name", ""),  # snapshot survives student deletion
               "course_id": student.get("course_id", ""),
               "amount": money(data["amount"]), "payment_date": iso(data["payment_date"]),
               "method": data["method"], "reference": data.get("reference", ""), "notes": data.get("notes", ""),
               "created_at": now()}
        cls.col().insert_one(doc)
        Activity.log("received", "payment", payment_id,
                     f"₹{doc['amount']:,.2f} received from {doc['student_name'] or data['student_id']} ({doc['method']})")
        return payment_id

    @staticmethod
    def build_filter(student="", method="", date_from="", date_to=""):
        filt = {}
        if student:
            filt["student_id"] = student
        if method:
            filt["method"] = method
        if date_from or date_to:
            filt["payment_date"] = {}
            if date_from:
                filt["payment_date"]["$gte"] = date_from
            if date_to:
                filt["payment_date"]["$lte"] = date_to
        return filt

    @classmethod
    def list(cls, filt, limit=1000):
        pipeline = [
            {"$match": filt}, {"$sort": {"payment_date": -1, "created_at": -1}}, {"$limit": limit},
            {"$lookup": {"from": "students", "localField": "student_id", "foreignField": "student_id", "as": "s"}},
            {"$addFields": {"student_name": {"$ifNull": [{"$first": "$s.full_name"},
                                                         {"$ifNull": ["$student_name", "Deleted student"]}]},
                            "student_exists": {"$gt": [{"$size": "$s"}, 0]}}},
            {"$project": {"s": 0}},
        ]
        return [serial(p) for p in cls.col().aggregate(pipeline)]


class Analytics:
    """Dashboard and report aggregations."""

    @staticmethod
    def overview():
        db = get_db()
        # Pending = per-student max(0, fee - paid), only for students that still exist.
        bal = list(db.students.aggregate([
            {"$lookup": {"from": "payments", "localField": "student_id", "foreignField": "student_id",
                         "pipeline": [{"$project": {"amount": 1}}], "as": "p"}},
            {"$project": {"fee": "$course_fee", "paid": {"$sum": "$p.amount"}, "status": 1}},
            {"$group": {"_id": None, "fees": {"$sum": "$fee"}, "paid": {"$sum": "$paid"},
                        "pending": {"$sum": {"$max": [0, {"$subtract": ["$fee", "$paid"]}]}},
                        "students": {"$sum": 1},
                        "active": {"$sum": {"$cond": [{"$eq": ["$status", "Active"]}, 1, 0]}},
                        "fully_paid": {"$sum": {"$cond": [{"$gte": ["$paid", "$fee"]}, 1, 0]}}}},
        ]))
        b = bal[0] if bal else {"fees": 0, "paid": 0, "pending": 0, "students": 0, "active": 0, "fully_paid": 0}
        all_paid = list(db.payments.aggregate([{"$group": {"_id": None, "t": {"$sum": "$amount"}}}]))
        month_start = date.today().replace(day=1).isoformat()
        month = list(db.payments.aggregate([{"$match": {"payment_date": {"$gte": month_start}}},
                                            {"$group": {"_id": None, "t": {"$sum": "$amount"}, "n": {"$sum": 1}}}]))
        new_students = db.students.count_documents({"admission_date": {"$gte": month_start}})
        return {
            "student_count": b["students"], "active_students": b["active"], "fully_paid": b["fully_paid"],
            "course_count": db.courses.count_documents({}),
            "active_courses": db.courses.count_documents({"status": "Active"}),
            "fees_expected": money(b["fees"]), "fees_collected": money(all_paid[0]["t"]) if all_paid else 0.0,
            "pending_total": money(b["pending"]),
            "collection_rate": round(100 * b["paid"] / b["fees"]) if b["fees"] else 0,
            "month_collected": money(month[0]["t"]) if month else 0.0,
            "month_payments": month[0]["n"] if month else 0,
            "month_new_students": new_students,
        }

    @staticmethod
    def monthly_collections(months=12):
        today = date.today().replace(day=1)
        keys = []
        y, m = today.year, today.month
        for _ in range(months):
            keys.append(f"{y:04d}-{m:02d}")
            m -= 1
            if m == 0:
                y, m = y - 1, 12
        keys.reverse()
        rows = get_db().payments.aggregate([
            {"$match": {"payment_date": {"$gte": keys[0] + "-01"}}},
            {"$group": {"_id": {"$substrCP": ["$payment_date", 0, 7]}, "t": {"$sum": "$amount"}}}])
        totals = {r["_id"]: money(r["t"]) for r in rows}
        labels = [datetime.strptime(k, "%Y-%m").strftime("%b %y") for k in keys]
        return {"labels": labels, "values": [totals.get(k, 0) for k in keys]}

    @staticmethod
    def by_method():
        rows = get_db().payments.aggregate([{"$group": {"_id": "$method", "t": {"$sum": "$amount"}, "n": {"$sum": 1}}},
                                            {"$sort": {"t": -1}}])
        return [{"method": r["_id"] or "Other", "total": money(r["t"]), "count": r["n"]} for r in rows]

    @staticmethod
    def top_pending(limit=6):
        res = Student.search({"status": "Active"}, page=1, page_size=limit, sort={"pending_balance": -1})
        return [s for s in res["rows"] if s["pending_balance"] > 0]

    @staticmethod
    def gender_split():
        return {r["_id"] or "Unspecified": r["n"] for r in
                get_db().students.aggregate([{"$group": {"_id": "$gender", "n": {"$sum": 1}}}])}

    @staticmethod
    def city_split(limit=8):
        rows = get_db().students.aggregate([
            {"$match": {"city": {"$nin": [None, ""]}}},
            {"$group": {"_id": {"$toLower": "$city"}, "label": {"$first": "$city"}, "n": {"$sum": 1}}},
            {"$sort": {"n": -1}}, {"$limit": limit}])
        return [{"city": r["label"], "count": r["n"]} for r in rows]


class LoginGuard:
    """Simple brute-force protection: 5 failures per IP+username in 15 minutes."""
    LIMIT = 5

    @staticmethod
    def key(ip, username):
        return f"{ip}|{username.lower()}"

    @classmethod
    def locked(cls, ip, username):
        since = now() - timedelta(minutes=15)
        return get_db().login_attempts.count_documents({"key": cls.key(ip, username), "created_at": {"$gte": since}}) >= cls.LIMIT

    @classmethod
    def fail(cls, ip, username):
        get_db().login_attempts.insert_one({"key": cls.key(ip, username), "created_at": now()})

    @classmethod
    def clear(cls, ip, username):
        get_db().login_attempts.delete_many({"key": cls.key(ip, username)})
