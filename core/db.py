"""MongoDB connection, indexes and collection schema validation."""
import logging
import os
import threading
from functools import lru_cache

from pymongo import ASCENDING, DESCENDING, MongoClient
from pymongo.errors import OperationFailure, PyMongoError

log = logging.getLogger(__name__)
_setup_lock = threading.Lock()
_setup_done = False

NUMBER = ["double", "int", "long", "decimal"]

# JSON-schema validators. validationLevel "moderate" means existing documents
# that predate the schema are not rejected on unrelated updates.
SCHEMAS = {
    "courses": {
        "bsonType": "object",
        "required": ["course_id", "course_name", "course_fee", "status"],
        "properties": {
            "course_id": {"bsonType": "string"},
            "course_name": {"bsonType": "string", "minLength": 1},
            "course_fee": {"bsonType": NUMBER, "minimum": 0},
            "capacity": {"bsonType": NUMBER + ["null"], "minimum": 0},
            "status": {"enum": ["Active", "Inactive"]},
        },
    },
    "students": {
        "bsonType": "object",
        "required": ["student_id", "full_name", "email", "course_id", "course_fee", "status"],
        "properties": {
            "student_id": {"bsonType": "string"},
            "full_name": {"bsonType": "string", "minLength": 1},
            "email": {"bsonType": "string"},
            "course_id": {"bsonType": "string"},
            "course_fee": {"bsonType": NUMBER, "minimum": 0},
            "status": {"enum": ["Active", "Inactive", "Completed", "Dropped"]},
        },
    },
    "admissions": {
        "bsonType": "object",
        "required": ["admission_number", "student_id", "course_id", "status"],
        "properties": {
            "status": {"enum": ["Approved", "Pending", "Cancelled"]},
            "course_fee": {"bsonType": NUMBER, "minimum": 0},
        },
    },
    "payments": {
        "bsonType": "object",
        "required": ["payment_id", "student_id", "amount", "payment_date", "method"],
        "properties": {
            "amount": {"bsonType": NUMBER, "minimum": 0},
            "payment_date": {"bsonType": "string"},
        },
    },
}

INDEXES = {
    "courses": [
        ([("course_id", ASCENDING)], {"unique": True}),
        # Case-insensitive unique course names.
        ([("course_name", ASCENDING)], {"unique": True, "collation": {"locale": "en", "strength": 2}, "name": "course_name_ci"}),
    ],
    "students": [
        ([("student_id", ASCENDING)], {"unique": True}),
        ([("email", ASCENDING)], {"unique": True}),
        ([("course_id", ASCENDING)], {}),
        ([("created_at", DESCENDING)], {}),
        ([("full_name", "text"), ("email", "text"), ("student_id", "text")], {"name": "student_text"}),
    ],
    "admissions": [
        ([("admission_number", ASCENDING)], {"unique": True}),
        ([("student_id", ASCENDING)], {}),
        ([("course_id", ASCENDING)], {}),
    ],
    "payments": [
        ([("payment_id", ASCENDING)], {"unique": True}),
        ([("student_id", ASCENDING), ("payment_date", DESCENDING)], {}),
        ([("payment_date", DESCENDING)], {}),
    ],
    "activity": [([("created_at", DESCENDING)], {})],
    # Failed-login records expire automatically after 15 minutes.
    "login_attempts": [([("created_at", ASCENDING)], {"expireAfterSeconds": 900})],
}


@lru_cache(maxsize=1)
def get_client():
    uri = os.getenv("MONGODB_URI", "mongodb://127.0.0.1:27017/")
    return MongoClient(uri, serverSelectionTimeoutMS=3000, tz_aware=True)


def get_db():
    db = get_client()[os.getenv("MONGODB_DATABASE", "institution_management")]
    ensure_setup(db)
    return db


def ensure_setup(db):
    """Create collections, validators and indexes once per process."""
    global _setup_done
    if _setup_done:
        return
    with _setup_lock:
        if _setup_done:
            return
        db.client.admin.command("ping")
        existing = set(db.list_collection_names())
        for name in set(SCHEMAS) | set(INDEXES):
            try:
                if name not in existing:
                    db.create_collection(name)
                if name in SCHEMAS:
                    db.command("collMod", name, validator={"$jsonSchema": SCHEMAS[name]},
                               validationLevel="moderate", validationAction="error")
            except OperationFailure as exc:
                log.warning("Could not apply schema to %s: %s", name, exc)
            for keys, opts in INDEXES.get(name, []):
                try:
                    db[name].create_index(keys, **opts)
                except PyMongoError as exc:
                    log.warning("Could not create index on %s %s: %s", name, keys, exc)
        _setup_done = True
