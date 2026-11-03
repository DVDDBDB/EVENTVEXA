"""Extended regression: idempotent check-in across checker + organizer endpoints, validation, stats."""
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
S = uuid.uuid4().hex[:8]
NOW = datetime.now(timezone.utc).isoformat()

EV = f"TEST_evt_ext_{S}"
EV2 = f"TEST_evt_ext2_{S}"
OCC = f"TEST_occ_ext_{S}"
OCC2 = f"TEST_occ_ext2_{S}"
CP_MAIN = f"TEST_cp_main_{S}"
CP_VIP = f"TEST_cp_vip_{S}"
CHK_EMAIL = f"test_checker_{S}@eventra.example"


def _ticket(tid, code, event_id=EV, occ=OCC, category="General", cps=None, status="valid"):
    return {"id": tid, "code": code, "event_id": event_id, "event_title": "Ext QA",
            "occurrence_id": occ, "occurrence_label": "QA Show", "category": category,
            "holder_name": "QA Holder", "status": status, "checked_in": False, "scans": [],
            "checkpoint_ids": cps if cps is not None else [CP_MAIN], "created_at": NOW}


def scan(headers, code, event_id=EV, cp=CP_MAIN, path="/checkin/scan"):
    return requests.post(f"{API}{path}", headers=headers,
                         json={"code": code, "event_id": event_id, "checkpoint_id": cp}, timeout=30)


def tdoc(tid):
    return DB.tickets.find_one({"id": tid}, {"_id": 0})


@pytest.fixture(scope="module")
def ctx():
    r = requests.post(f"{API}/auth/login", json={"email": "organizer@eventra.example", "password": "Organizer@123"}, timeout=30)
    assert r.status_code == 200, r.text
    org = r.json()
    org_id = org["user"]["id"]
    oh = {"Authorization": f"Bearer {org['token']}"}
    occ = lambda oid: {"id": oid, "label": "QA Show", "date": "2030-01-01", "time": "18:00", "venue": "V",
                       "city": "Ahmedabad", "status": "scheduled", "mode": "public",
                       "ticket_categories": [{"id": "c1", "name": "General", "price": 0, "quantity": 100}]}
    ev = {"id": EV, "organizer_id": org_id, "title": f"TEST Ext Checkin {S}", "status": "published",
          "checkin_code": f"X{S[:5].upper()}", "checkin_pin": "8811",
          "checkpoints": [{"id": CP_MAIN, "name": "Main Gate"}, {"id": CP_VIP, "name": "VIP Lounge"}],
          "occurrences": [occ(OCC)], "created_at": NOW}
    ev2 = {"id": EV2, "organizer_id": org_id, "title": f"TEST Ext Other {S}", "status": "published",
           "checkin_code": f"Y{S[:5].upper()}", "checkin_pin": "8812",
           "checkpoints": [{"id": CP_MAIN, "name": "Main Gate"}], "occurrences": [occ(OCC2)], "created_at": NOW}
    DB.events.insert_many([dict(ev), dict(ev2)])
    tickets = {
        "first": _ticket(f"TEST_t1_{S}", f"TESTA{S.upper()}"),
        "repeat": _ticket(f"TEST_t2_{S}", f"TESTB{S.upper()}"),
        "conc": _ticket(f"TEST_t3_{S}", f"TESTC{S.upper()}"),
        "org": _ticket(f"TEST_t4_{S}", f"TESTD{S.upper()}"),
        "cancelled": _ticket(f"TEST_t5_{S}", f"TESTE{S.upper()}", status="cancelled"),
        "refunded": _ticket(f"TEST_t6_{S}", f"TESTF{S.upper()}", status="refunded"),
        "blocked": _ticket(f"TEST_t7_{S}", f"TESTG{S.upper()}", status="blocked"),
        "other_event": _ticket(f"TEST_t8_{S}", f"TESTH{S.upper()}", event_id=EV2, occ=OCC2),
        "wrong_show": _ticket(f"TEST_t9_{S}", f"TESTI{S.upper()}", occ=OCC2),
        "vip_only": _ticket(f"TEST_t10_{S}", f"TESTJ{S.upper()}", category="VIP", cps=[CP_VIP]),
        "mixed": _ticket(f"TEST_t11_{S}", f"TESTK{S.upper()}", category="VIP", cps=[CP_MAIN, CP_VIP]),
        "later_cancel": _ticket(f"TEST_t12_{S}", f"TESTL{S.upper()}"),
        "conc_org": _ticket(f"TEST_t13_{S}", f"TESTM{S.upper()}"),
    }
    DB.tickets.insert_many([dict(t) for t in tickets.values()])
    kr = requests.post(f"{API}/checkin/login", json={"mode": "event", "event_code": ev["checkin_code"], "pin": "8811"}, timeout=30)
    assert kr.status_code == 200, kr.text
    kh = {"Authorization": f"Bearer {kr.json()['token']}"}
    # staff checker limited to General category
    cr = requests.post(f"{API}/organizer/checkers", headers=oh, json={
        "name": "TEST Gen Checker", "email": CHK_EMAIL, "pin": "4455", "event_ids": [EV],
        "checkpoint_ids": [], "category_names": ["General"]}, timeout=30)
    assert cr.status_code == 200, cr.text
    sr = requests.post(f"{API}/checkin/login", json={"mode": "staff", "email": CHK_EMAIL, "pin": "4455"}, timeout=30)
    assert sr.status_code == 200, sr.text
    sh = {"Authorization": f"Bearer {sr.json()['token']}"}
    yield {"oh": oh, "kh": kh, "sh": sh, "t": tickets, "ev": ev}
    DB.tickets.delete_many({"id": {"$in": [t["id"] for t in tickets.values()]}})
    DB.events.delete_many({"id": {"$in": [EV, EV2]}})
    DB.checkers.delete_many({"email": CHK_EMAIL})


# A: first scan
def test_a_first_scan(ctx):
    t = ctx["t"]["first"]
    r = scan(ctx["kh"], t["code"])
    assert r.status_code == 200, r.text
    d = r.json()
    assert (d["success"], d["status"], d["message"]) == (True, "checked_in", "Ticket checked in successfully.")
    assert d["ticket"]["checked_in"] is True and len(d["ticket"]["scans"]) == 1
    s = tdoc(t["id"])
    assert s["checked_in"] is True and len(s["scans"]) == 1 and s["status"] == "valid"
    assert s["checkin_time"] == s["scans"][0]["at"]


# B + C: repeat scans (QR pipe format, lowercase) at both checkpoints & via organizer endpoint
def test_bc_many_repeats(ctx):
    t = ctx["t"]["repeat"]
    assert scan(ctx["kh"], t["code"]).json()["status"] == "checked_in"
    before = tdoc(t["id"])
    variants = [t["code"], t["code"].lower(), f"EVENTRA|{EV}|{t['code']}", f"  {t['code']}  "]
    for i in range(20):
        r = scan(ctx["kh"], variants[i % len(variants)])
        assert r.status_code == 200, r.text
        d = r.json()
        assert (d["success"], d["status"], d["message"]) == (True, "already_checked_in", "This ticket has already been checked in.")
    r = scan(ctx["oh"], t["code"], path="/organizer/checkin")
    assert r.status_code == 200 and r.json()["status"] == "already_checked_in"
    after = tdoc(t["id"])
    assert after["status"] == "valid" and after["checked_in"] is True
    assert after["scans"] == before["scans"] and after["checkin_time"] == before["checkin_time"]


# Organizer endpoint first scan + repeat
def test_organizer_endpoint(ctx):
    t = ctx["t"]["org"]
    r1 = scan(ctx["oh"], t["code"], path="/organizer/checkin")
    assert r1.status_code == 200, r1.text
    assert r1.json()["status"] == "checked_in" and r1.json()["message"] == "Ticket checked in successfully."
    r2 = scan(ctx["oh"], t["code"], path="/organizer/checkin")
    assert r2.status_code == 200 and r2.json()["status"] == "already_checked_in"
    r3 = scan(ctx["kh"], t["code"])
    assert r3.status_code == 200 and r3.json()["status"] == "already_checked_in"
    assert len(tdoc(t["id"])["scans"]) == 1


# D: concurrency (10 parallel on checker endpoint, mixed parallel organizer+checker)
def test_d_concurrent_ten(ctx):
    t = ctx["t"]["conc"]
    with ThreadPoolExecutor(max_workers=10) as p:
        rs = list(p.map(lambda _: scan(ctx["kh"], t["code"]), range(10)))
    assert all(r.status_code == 200 for r in rs), [r.text for r in rs]
    st = sorted(r.json()["status"] for r in rs)
    assert st.count("checked_in") == 1 and st.count("already_checked_in") == 9
    assert len(tdoc(t["id"])["scans"]) == 1


def test_d_concurrent_mixed_endpoints(ctx):
    t = ctx["t"]["conc_org"]
    calls = [lambda: scan(ctx["kh"], t["code"]), lambda: scan(ctx["oh"], t["code"], path="/organizer/checkin")] * 3
    with ThreadPoolExecutor(max_workers=6) as p:
        rs = list(p.map(lambda f: f(), calls))
    assert all(r.status_code == 200 for r in rs), [r.text for r in rs]
    assert [r.json()["status"] for r in rs].count("checked_in") == 1
    assert len(tdoc(t["id"])["scans"]) == 1


# E: invalid states / malformed remain rejected and unchanged
@pytest.mark.parametrize("key,word", [("cancelled", "cancelled"), ("refunded", "refunded"), ("blocked", "blocked")])
def test_e_invalid_status_rejected(ctx, key, word):
    t = ctx["t"][key]
    for path, h in (("/checkin/scan", ctx["kh"]), ("/organizer/checkin", ctx["oh"])):
        r = scan(h, t["code"], path=path)
        assert r.status_code == 400, r.text
        assert word in r.json()["detail"].lower()
    s = tdoc(t["id"])
    assert s["checked_in"] is False and s["scans"] == [] and s["status"] == key


@pytest.mark.parametrize("code", ["not-a-ticket", "", "EVENTRA|x|", "ZZZZZZZZZZZZ"])
def test_e_malformed(ctx, code):
    r = scan(ctx["kh"], code)
    assert r.status_code in (404, 422), r.text


def test_e_checked_in_then_cancelled_is_rejected(ctx):
    t = ctx["t"]["later_cancel"]
    assert scan(ctx["kh"], t["code"]).json()["status"] == "checked_in"
    DB.tickets.update_one({"id": t["id"]}, {"$set": {"status": "cancelled"}})
    r = scan(ctx["kh"], t["code"])
    assert r.status_code == 400 and "cancelled" in r.json()["detail"].lower()
    assert len(tdoc(t["id"])["scans"]) == 1


# F: wrong event / show / checkpoint / category
def test_f_wrong_event(ctx):
    r = scan(ctx["kh"], ctx["t"]["other_event"]["code"])
    assert r.status_code == 400 and "different event" in r.json()["detail"].lower()
    r = scan(ctx["oh"], ctx["t"]["other_event"]["code"], path="/organizer/checkin")
    assert r.status_code == 400
    r = scan(ctx["kh"], ctx["t"]["first"]["code"], event_id=EV2)  # kiosk not assigned
    assert r.status_code == 403
    assert tdoc(ctx["t"]["other_event"]["id"])["checked_in"] is False


def test_f_wrong_show(ctx):
    r = scan(ctx["kh"], ctx["t"]["wrong_show"]["code"])
    assert r.status_code == 400 and "different show" in r.json()["detail"].lower()
    assert tdoc(ctx["t"]["wrong_show"]["id"])["checked_in"] is False


def test_f_unknown_checkpoint(ctx):
    r = scan(ctx["kh"], ctx["t"]["first"]["code"], cp="cp_nope")
    assert r.status_code == 400 and "unknown checkpoint" in r.json()["detail"].lower()


def test_f_checkpoint_restriction(ctx):
    t = ctx["t"]["vip_only"]
    r = scan(ctx["kh"], t["code"], cp=CP_MAIN)
    assert r.status_code == 403, r.text
    assert tdoc(t["id"])["checked_in"] is False
    r = scan(ctx["kh"], t["code"], cp=CP_VIP)
    assert r.status_code == 200 and r.json()["status"] == "checked_in"
    # repeat at disallowed checkpoint still rejected even after check-in
    r = scan(ctx["kh"], t["code"], cp=CP_MAIN)
    assert r.status_code == 403


def test_f_category_restriction_staff_checker(ctx):
    r = scan(ctx["sh"], ctx["t"]["mixed"]["code"])
    assert r.status_code == 403, r.text
    assert r.json()["detail"]["code"] == "CATEGORY_NOT_AUTHORIZED"
    assert tdoc(ctx["t"]["mixed"]["id"])["checked_in"] is False
    # General ticket already checked in -> staff checker gets informational
    r = scan(ctx["sh"], ctx["t"]["first"]["code"])
    assert r.status_code == 200 and r.json()["status"] == "already_checked_in"


# G: stats/analytics count each first check-in once
def test_g_stats(ctx):
    expected = DB.tickets.count_documents(
        {"event_id": EV, "status": "valid", "checked_in": True}
    )
    st = requests.get(f"{API}/checkin/stats", params={"event_id": EV, "checkpoint_id": CP_MAIN}, headers=ctx["kh"], timeout=30)
    assert st.status_code == 200
    assert st.json()["checked_in"] == expected
    # Each valid ticket contributes at most one canonical first check-in.
    assert expected == 6
    live = requests.get(f"{API}/organizer/events/{EV}/live", headers=ctx["oh"], timeout=30)
    assert live.status_code == 200 and live.json()["checked_in"] == expected
    an = requests.get(f"{API}/organizer/analytics", params={"event_id": EV}, headers=ctx["oh"], timeout=30)
    assert an.status_code == 200, an.text
    assert an.json()["checkins"] == expected
    print("stats:", st.json(), "live:", {k: live.json()[k] for k in ("tickets_sold", "checked_in", "remaining")})
