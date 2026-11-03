"""Pytest regression for /api/gate router (local API only, self-cleaning fixtures)."""
import os
import uuid
from datetime import datetime, timezone
from pathlib import Path

import pytest
import requests
from dotenv import load_dotenv
from pymongo import MongoClient

ROOT = Path(__file__).resolve().parents[1]
load_dotenv(ROOT / ".env")
API = "http://localhost:8001/api"  # local only: production must not be touched
DB = MongoClient(os.environ["MONGO_URL"])[os.environ["DB_NAME"]]
SUFFIX = uuid.uuid4().hex[:10]
EVENT_ID = f"evt_TEST_gate_{SUFFIX}"
FOREIGN_EVENT_ID = f"evt_TEST_gate_foreign_{SUFFIX}"
OCC_ID = f"occ_TEST_gate_{SUFFIX}"
CP_ID = f"cp_TEST_gate_{SUFFIX}"
CP2_ID = f"cp_TEST_gate2_{SUFFIX}"
TICKET_ID = f"tkt_TEST_gate_{SUFFIX}"
TICKET_CODE = f"GATE{SUFFIX.upper()}"
TICKET2_ID = f"tkt_TEST_gate2_{SUFFIX}"
TICKET2_CODE = f"GATEB{SUFFIX.upper()}"
STAFF_EMAIL = f"test-gate-{SUFFIX}@example.com"
KIOSK_CODE = f"TG{SUFFIX[:6].upper()}"


def _login(email, pw):
    r = requests.post(f"{API}/auth/login", json={"email": email, "password": pw}, timeout=30)
    if r.status_code != 200:
        pytest.skip(f"login failed for {email}: {r.text}")
    return r.json()


def _ticket(tid, code):
    return {"id": tid, "code": code, "event_id": EVENT_ID, "event_title": "TEST Gate",
            "occurrence_id": OCC_ID, "occurrence_label": "QA Show", "category": "General",
            "holder_name": "Gate QA", "status": "valid", "checked_in": False, "scans": [],
            "checkpoint_ids": [CP_ID, CP2_ID], "created_at": datetime.now(timezone.utc).isoformat()}


@pytest.fixture(scope="module")
def ctx():
    org = _login("organizer@eventra.example", "Organizer@123")
    cust = _login("customer@eventra.example", "Customer@123")
    occ = {"id": OCC_ID, "label": "QA Show", "date": "2030-01-01", "time": "18:00",
           "venue": "QA", "city": "Ahmedabad", "status": "scheduled", "mode": "public"}
    base = {"status": "published", "occurrences": [occ],
            "created_at": datetime.now(timezone.utc).isoformat()}
    DB.events.insert_one({**base, "id": EVENT_ID, "organizer_id": org["user"]["id"],
                          "title": "TEST Gate", "checkin_code": KIOSK_CODE, "checkin_pin": "9876",
                          "checkpoints": [{"id": CP_ID, "name": "QA Main"}, {"id": CP2_ID, "name": "QA VIP"}]})
    DB.events.insert_one({**base, "id": FOREIGN_EVENT_ID, "organizer_id": "usr_TEST_someone_else",
                          "title": "TEST Foreign", "checkpoints": [{"id": "cp_x", "name": "X"}]})
    DB.tickets.insert_many([_ticket(TICKET_ID, TICKET_CODE), _ticket(TICKET2_ID, TICKET2_CODE)])
    data = {"org": {"Authorization": f"Bearer {org['token']}"},
            "cust": {"Authorization": f"Bearer {cust['token']}"}}
    yield data
    DB.checkers.delete_many({"email": {"$regex": f"^test-gate-.*{SUFFIX}"}})
    DB.checkers.delete_many({"email": STAFF_EMAIL})
    DB.tickets.delete_many({"id": {"$in": [TICKET_ID, TICKET2_ID]}})
    DB.events.delete_many({"id": {"$in": [EVENT_ID, FOREIGN_EVENT_ID]}})
    if data.get("staff_id"):
        DB.audit_logs.delete_many({"entity_id": data["staff_id"], "action": "gate.staff_assigned"})


def staff_body(**kw):
    b = {"name": "TEST Gate Staff", "email": STAFF_EMAIL, "pin": "4567",
         "event_ids": [EVENT_ID], "checkpoint_ids": [CP_ID], "category_names": ["General"]}
    b.update(kw)
    return b


# --- gate root health
def test_gate_root():
    r = requests.get(f"{API}/gate/", timeout=15)
    assert r.status_code == 200
    d = r.json()
    assert d["status"] == "ok"
    assert set(d["routes"]) == {"staff", "scan/qr", "scan/manual", "activity", "camera/test"}


def test_gate_root_no_trailing_slash():
    r = requests.get(f"{API}/gate", timeout=15, allow_redirects=False)
    print("GET /api/gate ->", r.status_code, r.headers.get("location"))
    assert r.status_code == 200
    assert r.json()["status"] == "ok"
    assert set(r.json()["routes"]) == {"staff", "scan/qr", "scan/manual", "activity", "camera/test"}


# --- staff assignment authorization
def test_customer_cannot_assign(ctx):
    r = requests.post(f"{API}/gate/staff", headers=ctx["cust"], json=staff_body(email="denied@example.com"))
    assert r.status_code == 403


def test_unauth_cannot_assign():
    r = requests.post(f"{API}/gate/staff", json=staff_body())
    assert r.status_code == 401


def test_organizer_cannot_assign_foreign_event(ctx):
    r = requests.post(f"{API}/gate/staff", headers=ctx["org"],
                      json=staff_body(email=f"test-gate-x-{SUFFIX}@example.com", event_ids=[FOREIGN_EVENT_ID], checkpoint_ids=[]))
    assert r.status_code == 404


def test_organizer_cannot_assign_unknown_checkpoint(ctx):
    r = requests.post(f"{API}/gate/staff", headers=ctx["org"],
                      json=staff_body(email=f"test-gate-y-{SUFFIX}@example.com", checkpoint_ids=["cp_x"]))
    assert r.status_code == 400


def test_short_pin_rejected(ctx):
    r = requests.post(f"{API}/gate/staff", headers=ctx["org"], json=staff_body(pin="12"))
    assert r.status_code == 400


def test_empty_event_ids_rejected(ctx):
    r = requests.post(f"{API}/gate/staff", headers=ctx["org"], json=staff_body(event_ids=[]))
    assert r.status_code == 422


def test_assign_and_list_staff(ctx):
    r = requests.post(f"{API}/gate/staff", headers=ctx["org"], json=staff_body())
    assert r.status_code == 200, r.text
    s = r.json()["staff"]
    assert "pin" not in s and s["email"] == STAFF_EMAIL and s["event_ids"] == [EVENT_ID]
    ctx["staff_id"] = s["id"]
    lr = requests.get(f"{API}/gate/staff", headers=ctx["org"], params={"event_id": EVENT_ID})
    assert lr.status_code == 200
    staff = lr.json()["staff"]
    assert [x["id"] for x in staff] == [s["id"]]
    assert all("pin" not in x for x in staff)
    # customer cannot list, organizer cannot list foreign event
    assert requests.get(f"{API}/gate/staff", headers=ctx["cust"], params={"event_id": EVENT_ID}).status_code == 403
    assert requests.get(f"{API}/gate/staff", headers=ctx["org"], params={"event_id": FOREIGN_EVENT_ID}).status_code == 404


# --- duplicate staff email (global uniqueness, case/space-insensitive)
def test_duplicate_staff_email_rejected(ctx):
    if "staff_id" not in ctx:
        pytest.skip("staff not assigned")
    for em in (STAFF_EMAIL, f"  {STAFF_EMAIL.upper()} "):
        r = requests.post(f"{API}/gate/staff", headers=ctx["org"], json=staff_body(email=em))
        assert r.status_code == 400, r.text
        assert "email" in r.json()["detail"].lower()
    assert DB.checkers.count_documents({"email": STAFF_EMAIL}) == 1
    assert DB.audit_logs.count_documents({"action": "gate.staff_assigned", "entity_id": ctx["staff_id"]}) == 1


@pytest.fixture(scope="module")
def checker(ctx):
    if "staff_id" not in ctx:
        pytest.skip("staff not assigned")
    r = requests.post(f"{API}/checkin/login", json={"mode": "staff", "email": STAFF_EMAIL, "pin": "4567"})
    assert r.status_code == 200, r.text
    return {"Authorization": f"Bearer {r.json()['token']}"}


# --- scans
def test_qr_then_manual_idempotent(checker):
    r = requests.post(f"{API}/gate/scan/qr", headers=checker,
                      json={"event_id": EVENT_ID, "checkpoint_id": CP_ID, "qr_payload": f"EVENTVEXA|{TICKET_CODE}"})
    assert r.status_code == 200, r.text
    assert r.json()["status"] == "checked_in"
    m = requests.post(f"{API}/gate/scan/manual", headers=checker,
                      json={"event_id": EVENT_ID, "checkpoint_id": CP_ID, "code": TICKET_CODE.lower()})
    assert m.status_code == 200, m.text
    assert m.json()["status"] == "already_checked_in"
    assert len(m.json()["ticket"]["scans"]) == 1
    doc = DB.tickets.find_one({"id": TICKET_ID})
    assert doc["checked_in"] is True and len(doc["scans"]) == 1


def test_activity_single_scan(checker):
    r = requests.get(f"{API}/gate/activity", headers=checker, params={"event_id": EVENT_ID})
    assert r.status_code == 200
    a = r.json()["activity"]
    assert len(a) == 1 and a[0]["ticket_code"] == TICKET_CODE and a[0]["checkpoint_id"] == CP_ID


def test_camera_test(checker):
    r = requests.post(f"{API}/gate/camera/test", headers=checker, json={"event_id": EVENT_ID, "checkpoint_id": CP_ID})
    assert r.status_code == 200 and r.json()["status"] == "camera_ready"
    # unassigned checkpoint
    r2 = requests.post(f"{API}/gate/camera/test", headers=checker, json={"event_id": EVENT_ID, "checkpoint_id": CP2_ID})
    assert r2.status_code == 403
    r3 = requests.post(f"{API}/gate/camera/test", headers=checker, json={"event_id": EVENT_ID, "checkpoint_id": "bogus"})
    assert r3.status_code == 400


def test_scan_scope_and_errors(checker, ctx):
    p = {"checkpoint_id": CP_ID, "code": TICKET2_CODE}
    assert requests.post(f"{API}/gate/scan/manual", headers=checker, json={**p, "event_id": FOREIGN_EVENT_ID}).status_code == 403
    assert requests.post(f"{API}/gate/scan/manual", headers=checker, json={**p, "event_id": EVENT_ID, "checkpoint_id": CP2_ID}).status_code == 403
    assert requests.post(f"{API}/gate/scan/qr", headers=checker, json={"event_id": EVENT_ID, "checkpoint_id": CP_ID}).status_code == 400
    assert requests.post(f"{API}/gate/scan/manual", headers=checker, json={**p, "event_id": EVENT_ID, "code": "NOPE123"}).status_code == 404
    # non-checker tokens rejected
    assert requests.post(f"{API}/gate/scan/manual", headers=ctx["org"], json={**p, "event_id": EVENT_ID}).status_code == 403
    assert requests.post(f"{API}/gate/scan/manual", json={**p, "event_id": EVENT_ID}).status_code == 401
    assert requests.get(f"{API}/gate/activity", headers=checker, params={"event_id": FOREIGN_EVENT_ID}).status_code == 403
    assert DB.tickets.find_one({"id": TICKET2_ID})["checked_in"] is False


# --- existing /api/checkin routes still work
def test_existing_checkin_routes(checker):
    c = requests.get(f"{API}/checkin/context", headers=checker)
    assert c.status_code == 200 and EVENT_ID in [e["id"] for e in c.json()["events"]]
    s = requests.post(f"{API}/checkin/scan", headers=checker, json={"event_id": EVENT_ID, "checkpoint_id": CP_ID, "code": TICKET2_CODE})
    assert s.status_code == 200 and s.json()["status"] == "checked_in"
    s2 = requests.post(f"{API}/checkin/scan", headers=checker, json={"event_id": EVENT_ID, "checkpoint_id": CP_ID, "code": TICKET2_CODE})
    assert s2.json()["status"] == "already_checked_in"
    st = requests.get(f"{API}/checkin/stats", headers=checker, params={"event_id": EVENT_ID, "checkpoint_id": CP_ID})
    assert st.status_code == 200 and st.json()["checked_in"] == 2 and st.json()["tickets_sold"] == 2
    k = requests.post(f"{API}/checkin/login", json={"mode": "event", "event_code": KIOSK_CODE, "pin": "9876"})
    assert k.status_code == 200
    bad = requests.post(f"{API}/checkin/login", json={"mode": "staff", "email": STAFF_EMAIL, "pin": "0000"})
    assert bad.status_code == 401
