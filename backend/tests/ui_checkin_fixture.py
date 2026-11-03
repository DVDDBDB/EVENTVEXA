"""Seed/cleanup disposable fixtures for UI check-in testing. Usage: python ui_checkin_fixture.py seed|clean"""
import os, sys
from datetime import datetime, timezone
from pathlib import Path
from dotenv import load_dotenv
from pymongo import MongoClient
load_dotenv(Path(__file__).resolve().parents[1] / ".env")
DB = MongoClient(os.environ["MONGO_URL"])[os.environ["DB_NAME"]]
EV = "TEST_ui_checkin_evt"
NOW = datetime.now(timezone.utc).isoformat()
def clean():
    DB.tickets.delete_many({"event_id": EV}); DB.events.delete_many({"id": EV})
def seed():
    clean()
    org = DB.users.find_one({"email": "organizer@eventra.example"})
    DB.events.insert_one({"id": EV, "organizer_id": org["id"], "title": "AAA TEST UI Checkin", "status": "published",
        "checkin_code": "UITST1", "checkin_pin": "7777",
        "checkpoints": [{"id": "TEST_ui_cp", "name": "Main Gate"}],
        "occurrences": [{"id": "TEST_ui_occ", "label": "QA Show", "date": "2030-01-01", "time": "18:00", "venue": "V",
            "city": "Ahmedabad", "status": "scheduled", "mode": "public",
            "ticket_categories": [{"id": "c1", "name": "General", "price": 0, "quantity": 10, "sold": 3}]}],
        "created_at": NOW})
    for code, st in (("UIORG0001", "valid"), ("UICHK0001", "valid"), ("UICANC001", "cancelled")):
        DB.tickets.insert_one({"id": f"TEST_{code}", "code": code, "event_id": EV, "event_title": "AAA TEST UI Checkin",
            "occurrence_id": "TEST_ui_occ", "occurrence_label": "QA Show", "category": "General",
            "holder_name": "UI Holder", "status": st, "checked_in": False, "scans": [],
            "checkpoint_ids": ["TEST_ui_cp"], "created_at": NOW})
    print("seeded")
{"seed": seed, "clean": clean}[sys.argv[1]]()
