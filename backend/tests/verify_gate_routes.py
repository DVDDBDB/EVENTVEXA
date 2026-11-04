"""Exercise the gate router using isolated, self-cleaning check-in fixtures."""
import os
import uuid
from datetime import datetime, timezone
from pathlib import Path

import requests
from dotenv import load_dotenv
from pymongo import MongoClient


ROOT = Path(__file__).resolve().parents[1]
load_dotenv(ROOT / ".env")
API = "http://localhost:8001/api"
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


def request(method, path, headers=None, **kwargs):
    response = requests.request(
        method,
        f"{API}{path}",
        headers=headers,
        timeout=30,
        **kwargs,
    )
    return response


def main():
    organizer = login("organizer@eventra.example", "Organizer@123")
    customer = login("customer@eventra.example", "Customer@123")
    organizer_headers = {"Authorization": f"Bearer {organizer['token']}"}
    customer_headers = {"Authorization": f"Bearer {customer['token']}"}
    event_id = f"evt_gate_routes_{SUFFIX}"
    occurrence_id = f"occ_gate_routes_{SUFFIX}"
    checkpoint_id = f"cp_gate_routes_{SUFFIX}"
    ticket_id = f"tkt_gate_routes_{SUFFIX}"
    ticket_code = f"GATE{SUFFIX.upper()}"
    staff_email = f"gate-{SUFFIX}@example.com"
    staff_id = None

    event = {
        "id": event_id,
        "organizer_id": organizer["user"]["id"],
        "title": f"Gate Route QA {SUFFIX}",
        "status": "published",
        "checkin_code": f"GT{SUFFIX[:6].upper()}",
        "checkin_pin": "4567",
        "checkpoints": [{"id": checkpoint_id, "name": "QA Main Gate"}],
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
        "holder_name": "Gate QA",
        "status": "valid",
        "checked_in": False,
        "scans": [],
        "checkpoint_ids": [checkpoint_id],
        "created_at": datetime.now(timezone.utc).isoformat(),
    }

    try:
        DB.events.insert_one(dict(event))
        DB.tickets.insert_one(dict(ticket))

        root = request("GET", "/gate/")
        assert root.status_code == 200, root.text
        assert root.json()["status"] == "ok"

        denied = request(
            "POST",
            "/gate/staff",
            headers=customer_headers,
            json={
                "name": "Denied",
                "email": "denied@example.com",
                "pin": "4567",
                "event_ids": [event_id],
            },
        )
        assert denied.status_code == 403, denied.text

        assigned = request(
            "POST",
            "/gate/staff",
            headers=organizer_headers,
            json={
                "name": "Gate QA Staff",
                "email": staff_email,
                "pin": "4567",
                "event_ids": [event_id],
                "checkpoint_ids": [checkpoint_id],
                "category_names": ["General"],
            },
        )
        assert assigned.status_code == 200, assigned.text
        staff_id = assigned.json()["staff"]["id"]
        assert "pin" not in assigned.json()["staff"]

        listed = request("GET", f"/gate/staff?event_id={event_id}", headers=organizer_headers)
        assert listed.status_code == 200, listed.text
        assert {staff["id"] for staff in listed.json()["staff"]} == {staff_id}

        checker_login = request(
            "POST",
            "/checkin/login",
            json={"mode": "staff", "email": staff_email, "pin": "4567"},
        )
        assert checker_login.status_code == 200, checker_login.text
        checker_headers = {"Authorization": f"Bearer {checker_login.json()['token']}"}

        staff_events = request("GET", "/gate/staff/events", headers=checker_headers)
        assert staff_events.status_code == 200, staff_events.text
        returned_events = staff_events.json()["events"]
        assert [item["id"] for item in returned_events] == [event_id]
        assert returned_events[0]["assigned_checkpoint_ids"] == [checkpoint_id]
        assert "organizer_id" not in returned_events[0]

        qr_scan = request(
            "POST",
            "/gate/scan/qr",
            headers=checker_headers,
            json={
                "event_id": event_id,
                "checkpoint_id": checkpoint_id,
                "qr_payload": f"EVENTVEXA|{ticket_code}",
            },
        )
        assert qr_scan.status_code == 200, qr_scan.text
        assert qr_scan.json()["status"] == "checked_in"

        manual_scan = request(
            "POST",
            "/gate/scan/manual",
            headers=checker_headers,
            json={
                "event_id": event_id,
                "checkpoint_id": checkpoint_id,
                "code": ticket_code,
            },
        )
        assert manual_scan.status_code == 200, manual_scan.text
        assert manual_scan.json()["status"] == "already_checked_in"

        activity = request(
            "GET",
            f"/gate/activity?event_id={event_id}",
            headers=checker_headers,
        )
        assert activity.status_code == 200, activity.text
        assert len(activity.json()["activity"]) == 1
        assert activity.json()["activity"][0]["ticket_code"] == ticket_code

        camera = request(
            "POST",
            "/gate/camera/test",
            headers=checker_headers,
            json={"event_id": event_id, "checkpoint_id": checkpoint_id},
        )
        assert camera.status_code == 200, camera.text
        assert camera.json()["status"] == "camera_ready"

        wrong_event = request(
            "POST",
            "/gate/scan/manual",
            headers=checker_headers,
            json={"event_id": "evt_not_assigned", "checkpoint_id": checkpoint_id, "code": ticket_code},
        )
        assert wrong_event.status_code == 403, wrong_event.text
        print("PASS: gate router root, staff, scan, activity, camera, and scope checks")
    finally:
        DB.checkers.delete_many({"id": {"$exists": True}, "email": staff_email})
        if staff_id:
            DB.audit_logs.delete_many({"action": "gate.staff_assigned", "entity_id": staff_id})
        DB.tickets.delete_many({"id": ticket_id})
        DB.events.delete_many({"id": event_id})


if __name__ == "__main__":
    main()