"""Regression coverage for idempotent ticket check-in behavior."""
import os
import uuid
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from pathlib import Path

import pytest
import requests
from dotenv import load_dotenv
from pymongo import MongoClient


ROOT = Path(__file__).resolve().parents[1]
load_dotenv(ROOT / ".env")
load_dotenv(ROOT.parent / "frontend" / ".env")

BASE_URL = os.environ["REACT_APP_BACKEND_URL"].rstrip("/")
API = f"{BASE_URL}/api"
DB = MongoClient(os.environ["MONGO_URL"])[os.environ["DB_NAME"]]
SUFFIX = uuid.uuid4().hex[:10]


def login(email, password):
    response = requests.post(
        f"{API}/auth/login",
        json={"email": email, "password": password},
        timeout=30,
    )
    assert response.status_code == 200, response.text
    return response.json()


def scan(headers, event_id, checkpoint_id, code):
    return requests.post(
        f"{API}/checkin/scan",
        headers=headers,
        json={
            "code": code,
            "event_id": event_id,
            "checkpoint_id": checkpoint_id,
        },
        timeout=30,
    )


@pytest.fixture(scope="module")
def checkin_context():
    organizer = login("organizer@eventra.example", "Organizer@123")
    organizer_id = organizer["user"]["id"]
    event_id = f"evt_checkin_idempotent_{SUFFIX}"
    occurrence_id = f"occ_checkin_idempotent_{SUFFIX}"
    checkpoint_id = f"cp_checkin_idempotent_{SUFFIX}"
    ticket_id = f"tkt_checkin_idempotent_{SUFFIX}"
    ticket_code = f"CHECKIN{SUFFIX.upper()}"
    event = {
        "id": event_id,
        "organizer_id": organizer_id,
        "title": f"Idempotent Check-in {SUFFIX}",
        "status": "published",
        "checkin_code": f"CI{SUFFIX[:6].upper()}",
        "checkin_pin": "9900",
        "checkpoints": [{"id": checkpoint_id, "name": "Main Gate"}],
        "occurrences": [{
            "id": occurrence_id,
            "label": "QA Show",
            "date": "2030-01-01",
            "time": "18:00",
            "venue": "QA Venue",
            "city": "Ahmedabad",
            "status": "scheduled",
            "mode": "public",
        }],
        "created_at": datetime.now(timezone.utc).isoformat(),
    }
    ticket = {
        "id": ticket_id,
        "code": ticket_code,
        "event_id": event_id,
        "event_title": event["title"],
        "occurrence_id": occurrence_id,
        "occurrence_label": "QA Show",
        "category": "General",
        "holder_name": "QA Attendee",
        "status": "valid",
        "checked_in": False,
        "scans": [],
        "checkpoint_ids": [checkpoint_id],
        "created_at": datetime.now(timezone.utc).isoformat(),
    }
    DB.events.insert_one(dict(event))
    DB.tickets.insert_one(dict(ticket))
    login_response = requests.post(
        f"{API}/checkin/login",
        json={"mode": "event", "event_code": event["checkin_code"], "pin": "9900"},
        timeout=30,
    )
    assert login_response.status_code == 200, login_response.text
    headers = {"Authorization": f"Bearer {login_response.json()['token']}"}
    yield {
        "event": event,
        "ticket": ticket,
        "headers": headers,
        "organizer_headers": {"Authorization": f"Bearer {organizer['token']}"},
    }
    DB.tickets.delete_many({"id": ticket_id})
    DB.events.delete_many({"id": event_id})


def reset_ticket(context, **updates):
    ticket = context["ticket"]
    DB.tickets.update_one(
        {"id": ticket["id"]},
        {
            "$set": {
                "status": "valid",
                "checked_in": False,
                "scans": [],
                "occurrence_id": context["event"]["occurrences"][0]["id"],
                **updates,
            },
            "$unset": {"checkin_time": ""},
        },
    )


def test_first_scan_checks_in_once(checkin_context):
    reset_ticket(checkin_context)
    response = scan(
        checkin_context["headers"],
        checkin_context["event"]["id"],
        checkin_context["event"]["checkpoints"][0]["id"],
        checkin_context["ticket"]["code"],
    )
    assert response.status_code == 200, response.text
    assert response.json()["success"] is True
    assert response.json()["status"] == "checked_in"
    assert response.json()["message"] == "Ticket checked in successfully."
    saved = DB.tickets.find_one({"id": checkin_context["ticket"]["id"]}, {"_id": 0})
    assert saved["checked_in"] is True
    assert len(saved["scans"]) == 1
    assert saved.get("checkin_time") == saved["scans"][0]["at"]


def test_repeat_scans_are_informational_and_unchanged(checkin_context):
    reset_ticket(checkin_context)
    first = scan(
        checkin_context["headers"],
        checkin_context["event"]["id"],
        checkin_context["event"]["checkpoints"][0]["id"],
        checkin_context["ticket"]["code"],
    )
    assert first.status_code == 200
    before = DB.tickets.find_one({"id": checkin_context["ticket"]["id"]}, {"_id": 0})
    for _ in range(5):
        repeated = scan(
            checkin_context["headers"],
            checkin_context["event"]["id"],
            checkin_context["event"]["checkpoints"][0]["id"],
            checkin_context["ticket"]["code"],
        )
        assert repeated.status_code == 200, repeated.text
        assert repeated.json()["success"] is True
        assert repeated.json()["status"] == "already_checked_in"
        assert repeated.json()["message"] == "This ticket has already been checked in."
    after = DB.tickets.find_one({"id": checkin_context["ticket"]["id"]}, {"_id": 0})
    assert after["status"] == "valid"
    assert after["checked_in"] is True
    assert after["scans"] == before["scans"]
    assert after["checkin_time"] == before["checkin_time"]


def test_concurrent_scans_create_one_checkin(checkin_context):
    reset_ticket(checkin_context)
    args = (
        checkin_context["headers"],
        checkin_context["event"]["id"],
        checkin_context["event"]["checkpoints"][0]["id"],
        checkin_context["ticket"]["code"],
    )
    with ThreadPoolExecutor(max_workers=2) as pool:
        responses = list(pool.map(lambda _: scan(*args), range(2)))
    payloads = [response.json() for response in responses]
    assert all(response.status_code == 200 for response in responses)
    assert sorted(payload["status"] for payload in payloads) == [
        "already_checked_in",
        "checked_in",
    ]
    saved = DB.tickets.find_one({"id": checkin_context["ticket"]["id"]}, {"_id": 0})
    assert saved["status"] == "valid"
    assert saved["checked_in"] is True
    assert len(saved["scans"]) == 1
    stats = requests.get(
        f"{API}/checkin/stats",
        params={"event_id": checkin_context["event"]["id"]},
        headers=checkin_context["headers"],
        timeout=30,
    )
    assert stats.status_code == 200, stats.text
    assert stats.json()["checked_in"] == 1


def test_invalid_and_wrong_scope_tickets_remain_rejected(checkin_context):
    reset_ticket(checkin_context, status="cancelled")
    cancelled = scan(
        checkin_context["headers"],
        checkin_context["event"]["id"],
        checkin_context["event"]["checkpoints"][0]["id"],
        checkin_context["ticket"]["code"],
    )
    assert cancelled.status_code == 400
    assert "cancelled" in cancelled.json()["detail"].lower()

    reset_ticket(checkin_context, occurrence_id="unknown_occurrence")
    wrong_show = scan(
        checkin_context["headers"],
        checkin_context["event"]["id"],
        checkin_context["event"]["checkpoints"][0]["id"],
        checkin_context["ticket"]["code"],
    )
    assert wrong_show.status_code == 400
    assert "different show" in wrong_show.json()["detail"].lower()

    reset_ticket(checkin_context)
    wrong_event = scan(
        checkin_context["headers"],
        "evt_not_assigned",
        checkin_context["event"]["checkpoints"][0]["id"],
        checkin_context["ticket"]["code"],
    )
    assert wrong_event.status_code == 403
    malformed = scan(
        checkin_context["headers"],
        checkin_context["event"]["id"],
        checkin_context["event"]["checkpoints"][0]["id"],
        "not-a-ticket",
    )
    assert malformed.status_code == 404