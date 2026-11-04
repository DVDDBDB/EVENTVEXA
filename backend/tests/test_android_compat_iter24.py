"""Iteration 24: Android mobile Google OAuth compatibility + GET /api/gate/staff/events.
No Google network calls: HTTP tests only use the cancel/error branch; full success path is
exercised in-process with httpx mocked. All fixtures are TEST_-prefixed and removed by id."""
import asyncio
import base64
import json
import os
import sys
import time
import uuid
from pathlib import Path
from urllib.parse import parse_qs, urlparse

import jwt as pyjwt
import pytest
import requests
from dotenv import load_dotenv
from pymongo import MongoClient

ROOT = Path(__file__).resolve().parents[1]
load_dotenv(ROOT / ".env")
load_dotenv(ROOT.parent / "frontend" / ".env")
sys.path.insert(0, str(ROOT))
PUBLIC = os.environ["REACT_APP_BACKEND_URL"].rstrip("/") + "/api"
LOCAL = "http://localhost:8001/api"
DB = MongoClient(os.environ["MONGO_URL"])[os.environ["DB_NAME"]]
SUFFIX = uuid.uuid4().hex[:10]
NONCES = []


def _nonce_from_location(loc):
    q = parse_qs(urlparse(loc).query)
    state = q["state"][0]
    nonce = pyjwt.decode(state, options={"verify_signature": False})["nonce"]
    NONCES.append(nonce)
    return q, state, nonce


@pytest.fixture(scope="module", autouse=True)
def cleanup_states():
    yield
    if NONCES:
        DB.mobile_google_states.delete_many({"nonce": {"$in": NONCES}})


# ---------------- Mobile Google start ----------------
class TestMobileStart:
    def test_start_public_url_307(self):
        r = requests.get(f"{PUBLIC}/auth/google/mobile/start", allow_redirects=False, timeout=20)
        assert r.status_code == 307
        loc = r.headers["location"]
        assert urlparse(loc).netloc == "accounts.google.com"
        q, _, nonce = _nonce_from_location(loc)
        assert q["redirect_uri"] == [PUBLIC + "/auth/google/mobile/callback"]
        assert q["response_type"] == ["code"]
        assert "client_secret" not in loc
        rec = DB.mobile_google_states.find_one({"nonce": nonce}, {"_id": 0})
        assert rec and rec["used"] is False and rec["expires_ts"] > time.time()

    def test_start_production_host_headers(self):
        r = requests.get(f"{LOCAL}/auth/google/mobile/start", allow_redirects=False, timeout=20,
                         headers={"Host": "eventvexa.com", "X-Forwarded-Proto": "https"})
        assert r.status_code == 307
        q, _, _ = _nonce_from_location(r.headers["location"])
        assert q["redirect_uri"] == ["https://eventvexa.com/api/auth/google/mobile/callback"]

    def test_start_role_in_state(self):
        r = requests.get(f"{LOCAL}/auth/google/mobile/start", params={"role": "admin"}, allow_redirects=False)
        _, state, _ = _nonce_from_location(r.headers["location"])
        assert pyjwt.decode(state, options={"verify_signature": False})["role"] == "customer"


# ---------------- Mobile Google callback (no Google call) ----------------
class TestMobileCallback:
    def _new_state(self):
        r = requests.get(f"{LOCAL}/auth/google/mobile/start", allow_redirects=False)
        return _nonce_from_location(r.headers["location"])[1]

    def test_missing_state(self):
        r = requests.get(f"{PUBLIC}/auth/google/mobile/callback", params={"code": "x"}, allow_redirects=False)
        assert r.status_code == 400

    def test_forged_state(self):
        forged = pyjwt.encode({"type": "google_mobile_oauth", "nonce": "gstate_x", "exp": time.time() + 600},
                              "wrong-secret", algorithm="HS256")
        r = requests.get(f"{PUBLIC}/auth/google/mobile/callback", params={"code": "x", "state": forged},
                         allow_redirects=False)
        assert r.status_code == 400

    def test_expired_state(self):
        from core import get_jwt_secret
        expired = pyjwt.encode({"type": "google_mobile_oauth", "nonce": "gstate_x", "exp": time.time() - 5},
                               get_jwt_secret(), algorithm="HS256")
        r = requests.get(f"{LOCAL}/auth/google/mobile/callback", params={"code": "x", "state": expired},
                         allow_redirects=False)
        assert r.status_code == 400

    def test_valid_signature_unknown_nonce(self):
        from core import get_jwt_secret
        st = pyjwt.encode({"type": "google_mobile_oauth", "nonce": f"gstate_TEST_{SUFFIX}",
                           "exp": time.time() + 600}, get_jwt_secret(), algorithm="HS256")
        r = requests.get(f"{LOCAL}/auth/google/mobile/callback", params={"code": "x", "state": st},
                         allow_redirects=False)
        assert r.status_code == 400

    def test_wrong_type_token_rejected(self):
        from core import get_jwt_secret
        st = pyjwt.encode({"type": "access", "nonce": "n", "exp": time.time() + 600},
                          get_jwt_secret(), algorithm="HS256")
        r = requests.get(f"{LOCAL}/auth/google/mobile/callback", params={"code": "x", "state": st},
                         allow_redirects=False)
        assert r.status_code == 400

    def test_cancel_then_replay(self):
        state = self._new_state()
        r = requests.get(f"{PUBLIC}/auth/google/mobile/callback",
                         params={"error": "access_denied", "state": state}, allow_redirects=False)
        assert r.status_code == 302
        loc = urlparse(r.headers["location"])
        assert loc.scheme == "eventra" and loc.netloc == "oauth"
        assert parse_qs(loc.query)["error"] == ["google_sign_in_cancelled"]
        replay = requests.get(f"{PUBLIC}/auth/google/mobile/callback",
                              params={"error": "access_denied", "state": state}, allow_redirects=False)
        assert replay.status_code == 400

    def test_expired_db_state_rejected(self):
        state = self._new_state()
        nonce = pyjwt.decode(state, options={"verify_signature": False})["nonce"]
        DB.mobile_google_states.update_one({"nonce": nonce}, {"$set": {"expires_ts": time.time() - 1}})
        r = requests.get(f"{LOCAL}/auth/google/mobile/callback", params={"error": "x", "state": state},
                         allow_redirects=False)
        assert r.status_code == 400


# ---------------- Mobile exchange ----------------
class TestMobileExchange:
    def test_invalid_code(self):
        r = requests.post(f"{PUBLIC}/auth/google/mobile/exchange", json={"code": "gex_bogus"})
        assert r.status_code == 400

    def test_expired_code(self):
        code = f"gex_TEST_{SUFFIX}"
        DB.mobile_google_exchanges.insert_one({"id": code, "code": code, "token": "t", "user_id": "u",
                                               "used": False, "expires_ts": time.time() - 1})
        try:
            r = requests.post(f"{PUBLIC}/auth/google/mobile/exchange", json={"code": code})
            assert r.status_code == 400
        finally:
            DB.mobile_google_exchanges.delete_one({"id": code})

    def test_regex_injection_rejected(self):
        r = requests.post(f"{PUBLIC}/auth/google/mobile/exchange", json={"code": {"$ne": ""}})
        assert r.status_code == 422


# ---------------- Full success path in-process (httpx mocked, no Google) ----------------
def test_full_mobile_flow_mocked_google():
    import routes_auth
    from starlette.requests import Request
    from fastapi import HTTPException

    email = f"test_android_{SUFFIX}@example.com"
    client_id = os.environ.get("GOOGLE_CLIENT_ID") or "x"
    claims = {"aud": client_id, "iss": "https://accounts.google.com", "email": email, "name": "TEST Android"}
    idt = "h." + base64.urlsafe_b64encode(json.dumps(claims).encode()).decode().rstrip("=") + ".s"
    seen = {}

    class FakeResp:
        def __init__(self, ok=True):
            self.ok = ok
        def raise_for_status(self):
            if not self.ok:
                raise Exception("bad")
        def json(self):
            return {"id_token": idt}

    class FakeClient:
        def __init__(self, *a, **k): pass
        async def __aenter__(self): return self
        async def __aexit__(self, *a): return False
        async def post(self, url, data=None, **k):
            seen["url"], seen["data"] = url, data
            return FakeResp(data.get("code") == "good-code")
        async def get(self, *a, **k): raise AssertionError("no tokeninfo call expected")

    def req():
        return Request({"type": "http", "method": "GET", "scheme": "http", "path": "/", "query_string": b"",
                        "headers": [(b"host", b"eventvexa.com"), (b"x-forwarded-proto", b"https")],
                        "server": ("eventvexa.com", 443), "client": ("127.0.0.1", 0)})

    async def run():
        orig = routes_auth.httpx.AsyncClient
        routes_auth.httpx.AsyncClient = FakeClient
        out = {}
        try:
            start = await routes_auth.google_mobile_start(req(), role="customer")
            q, state, _ = _nonce_from_location(start.headers["location"])
            cb = await routes_auth.google_mobile_callback(req(), code="good-code", state=state)
            out["cb_status"] = cb.status_code
            loc = urlparse(cb.headers["location"])
            out["scheme"] = (loc.scheme, loc.netloc)
            code = parse_qs(loc.query)["code"][0]
            ex = await routes_auth.google_mobile_exchange(routes_auth.MobileGoogleExchangeBody(code=code))
            out["exchange"] = ex
            try:
                await routes_auth.google_mobile_exchange(routes_auth.MobileGoogleExchangeBody(code=code))
                out["reuse"] = "allowed"
            except HTTPException as e:
                out["reuse"] = e.status_code
            try:
                await routes_auth.google_mobile_callback(req(), code="good-code", state=state)
                out["replay"] = "allowed"
            except HTTPException as e:
                out["replay"] = e.status_code
            # Google token failure in callback
            s2 = await routes_auth.google_mobile_start(req(), role="customer")
            _, state2, _ = _nonce_from_location(s2.headers["location"])
            try:
                r = await routes_auth.google_mobile_callback(req(), code="bad-code", state=state2)
                out["google_fail"] = (r.status_code, r.headers.get("location"))
            except HTTPException as e:
                out["google_fail"] = e.status_code
        finally:
            routes_auth.httpx.AsyncClient = orig
        return out

    try:
        out = asyncio.run(run())
        print("FLOW:", {k: v for k, v in out.items() if k != "exchange"})
        assert seen["data"]["redirect_uri"] == "https://eventvexa.com/api/auth/google/mobile/callback"
        assert out["cb_status"] == 302 and out["scheme"] == ("eventra", "oauth")
        assert out["exchange"]["user"]["email"] == email and out["exchange"]["token"]
        assert "password_hash" not in out["exchange"]["user"]
        me = requests.get(f"{LOCAL}/auth/me", headers={"Authorization": f"Bearer {out['exchange']['token']}"})
        assert me.status_code == 200 and me.json().get("email", me.json().get("user", {}).get("email")) == email
        assert out["reuse"] == 400
        assert out["replay"] == 400
        assert out["google_fail"] == (
            302,
            "eventra://oauth?error=google_sign_in_failed",
        )
    finally:
        u = DB.users.find_one({"email": email}, {"_id": 0, "id": 1})
        if u:
            DB.mobile_google_exchanges.delete_many({"user_id": u["id"]})
            DB.audit_logs.delete_many({"entity_id": u["id"]})
            DB.audit_logs.delete_many({"user_id": u["id"]})
            DB.rewards_transactions.delete_many({"user_id": u["id"]})
            DB.users.delete_one({"id": u["id"]})


# ---------------- GET /api/gate/staff/events ----------------
EVT_A, EVT_B, EVT_C = (f"evt_TEST_se_{x}_{SUFFIX}" for x in "abc")
CP1, CP2 = f"cp_TEST_se1_{SUFFIX}", f"cp_TEST_se2_{SUFFIX}"
STAFF_EMAIL = f"test-se-{SUFFIX}@example.com"
STAFF2_EMAIL = f"test-se2-{SUFFIX}@example.com"
KIOSK = f"SE{SUFFIX[:6].upper()}"
FORBIDDEN = {"organizer_id", "checkin_pin", "checkin_code", "categories", "ticket_categories", "revenue",
             "payout", "bank_details", "commission", "price", "pin", "organizer", "tickets_sold"}


def _login(email, pw):
    r = requests.post(f"{LOCAL}/auth/login", json={"email": email, "password": pw}, timeout=30)
    if r.status_code != 200:
        pytest.skip(f"login failed {email}")
    return r.json()


@pytest.fixture(scope="module")
def gate():
    org = _login("organizer@eventra.example", "Organizer@123")
    oh = {"Authorization": f"Bearer {org['token']}"}
    occ = {"id": f"occ_TEST_{SUFFIX}", "label": "QA", "date": "2030-01-01", "time": "18:00",
           "venue": "QA", "city": "Ahmedabad", "status": "scheduled", "price_override": 999}
    fin = {"categories": [{"name": "General", "price": 500, "capacity": 100}], "revenue": 123456,
           "payout": {"account": "TEST"}, "commission": 10}
    for eid, cps in ((EVT_A, [{"id": CP1, "name": "Main"}, {"id": CP2, "name": "VIP"}]),
                     (EVT_B, [{"id": "cp_b", "name": "B"}]),
                     (EVT_C, [{"id": "cp_c", "name": "C"}])):
        DB.events.insert_one({"id": eid, "organizer_id": org["user"]["id"], "title": f"TEST {eid}",
                              "status": "published", "occurrences": [occ], "checkpoints": cps,
                              "checkin_code": KIOSK if eid == EVT_A else None, "checkin_pin": "9876", **fin})
    ids = []
    r = requests.post(f"{LOCAL}/gate/staff", headers=oh, json={"name": "TEST SE", "email": STAFF_EMAIL, "pin": "4567",
                      "event_ids": [EVT_A], "checkpoint_ids": [CP1], "category_names": []})
    assert r.status_code == 200, r.text
    ids.append(r.json()["staff"]["id"])
    r2 = requests.post(f"{LOCAL}/gate/staff", headers=oh, json={"name": "TEST SE2", "email": STAFF2_EMAIL, "pin": "4567",
                       "event_ids": [EVT_A, EVT_C], "checkpoint_ids": []})
    assert r2.status_code == 200, r2.text
    ids.append(r2.json()["staff"]["id"])
    yield {"org": oh, "ids": ids}
    DB.checkers.delete_many({"id": {"$in": ids}})
    DB.audit_logs.delete_many({"entity_id": {"$in": ids}})
    DB.events.delete_many({"id": {"$in": [EVT_A, EVT_B, EVT_C]}})


def _ck(email):
    r = requests.post(f"{LOCAL}/checkin/login", json={"mode": "staff", "email": email, "pin": "4567"})
    assert r.status_code == 200, r.text
    return {"Authorization": f"Bearer {r.json()['token']}"}


def _keys(o, acc):
    if isinstance(o, dict):
        for k, v in o.items():
            acc.add(k); _keys(v, acc)
    elif isinstance(o, list):
        for v in o:
            _keys(v, acc)
    return acc


class TestStaffEvents:
    def test_assigned_only_and_safe(self, gate):
        r = requests.get(f"{PUBLIC}/gate/staff/events", headers=_ck(STAFF_EMAIL))
        assert r.status_code == 200, r.text
        ev = r.json()["events"]
        assert [e["id"] for e in ev] == [EVT_A]
        assert [c["id"] for c in ev[0]["checkpoints"]] == [CP1]
        assert ev[0]["assigned_checkpoint_ids"] == [CP1]
        leaked = _keys(r.json(), set()) & FORBIDDEN
        assert not leaked, leaked
        assert "123456" not in r.text and "9876" not in r.text

    def test_unrestricted_staff_gets_all_checkpoints(self, gate):
        r = requests.get(f"{LOCAL}/gate/staff/events", headers=_ck(STAFF2_EMAIL))
        assert r.status_code == 200
        ev = {e["id"]: e for e in r.json()["events"]}
        assert set(ev) == {EVT_A, EVT_C}
        assert {c["id"] for c in ev[EVT_A]["checkpoints"]} == {CP1, CP2}

    def test_non_checker_and_shared_denied(self, gate):
        assert requests.get(f"{LOCAL}/gate/staff/events").status_code == 401
        assert requests.get(f"{LOCAL}/gate/staff/events", headers=gate["org"]).status_code == 403
        k = requests.post(f"{LOCAL}/checkin/login", json={"mode": "event", "event_code": KIOSK, "pin": "9876"})
        assert k.status_code == 200
        r = requests.get(f"{LOCAL}/gate/staff/events", headers={"Authorization": f"Bearer {k.json()['token']}"})
        assert r.status_code == 403

    def test_unassigned_and_inactive(self, gate):
        h = _ck(STAFF_EMAIL)
        DB.checkers.update_one({"id": gate["ids"][0]}, {"$set": {"event_ids": []}})
        r = requests.get(f"{LOCAL}/gate/staff/events", headers=h)
        assert r.status_code == 200 and r.json()["events"] == []
        DB.checkers.update_one({"id": gate["ids"][0]}, {"$set": {"event_ids": [EVT_A], "active": False}})
        r2 = requests.get(f"{LOCAL}/gate/staff/events", headers=h)
        assert r2.status_code == 403
        DB.checkers.update_one({"id": gate["ids"][0]}, {"$set": {"active": True}})

    def test_inactive_staff_old_token_on_scan_routes(self, gate):
        """Observation: scan routes trust JWT claims; deactivated staff token still accepted?"""
        h = _ck(STAFF_EMAIL)
        DB.checkers.update_one({"id": gate["ids"][0]}, {"$set": {"active": False}})
        try:
            r = requests.post(f"{LOCAL}/gate/camera/test", headers=h, json={"event_id": EVT_A, "checkpoint_id": CP1})
            print("deactivated staff camera/test ->", r.status_code)
        finally:
            DB.checkers.update_one({"id": gate["ids"][0]}, {"$set": {"active": True}})

    def test_cancelled_event_still_listed(self, gate):
        """Observation: is event status (cancelled/draft) filtered?"""
        DB.events.update_one({"id": EVT_C}, {"$set": {"status": "cancelled"}})
        r = requests.get(f"{LOCAL}/gate/staff/events", headers=_ck(STAFF2_EMAIL))
        print("cancelled event listed:", EVT_C in [e["id"] for e in r.json()["events"]])
        DB.events.update_one({"id": EVT_C}, {"$set": {"status": "published"}})
