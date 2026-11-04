"""Iteration 25: strict verification of Android release fixes (mobile Google OAuth + gate staff).
No Google network calls (httpx mocked in-process). All fixtures are TEST_-prefixed and deleted by id."""
import asyncio
import base64
import json
import os
import sys
import time
import uuid
from datetime import datetime, timezone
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
SFX = uuid.uuid4().hex[:10]
NONCES = []


def _state_from(loc):
    q = parse_qs(urlparse(loc).query)
    st = q["state"][0]
    NONCES.append(pyjwt.decode(st, options={"verify_signature": False})["nonce"])
    return q, st


@pytest.fixture(scope="module", autouse=True)
def _cleanup_states():
    yield
    if NONCES:
        DB.mobile_google_states.delete_many({"nonce": {"$in": NONCES}})


# ---- Feature 1: start endpoint under EventVexa headers ----
class TestStart:
    def test_eventvexa_redirect_uri_exact(self):
        r = requests.get(f"{LOCAL}/auth/google/mobile/start", allow_redirects=False,
                         headers={"Host": "eventvexa.com", "X-Forwarded-Proto": "https"})
        assert r.status_code == 307
        loc = r.headers["location"]
        assert loc.startswith("https://accounts.google.com/o/oauth2/v2/auth?")
        q, st = _state_from(loc)
        assert q["redirect_uri"] == ["https://eventvexa.com/api/auth/google/mobile/callback"]
        assert q["scope"] == ["openid email profile"] and "client_secret" not in loc
        rec = DB.mobile_google_states.find_one({"nonce": NONCES[-1]}, {"_id": 0})
        assert isinstance(rec["expires_at"], datetime) and rec["used"] is False
        assert "token" not in rec

    def test_public_preview_start(self):
        r = requests.get(f"{PUBLIC}/auth/google/mobile/start?role=organizer", allow_redirects=False)
        assert r.status_code == 307
        q, st = _state_from(r.headers["location"])
        assert q["redirect_uri"] == [PUBLIC + "/auth/google/mobile/callback"]
        assert pyjwt.decode(st, options={"verify_signature": False})["role"] == "organizer"


# ---- Feature 2: state signed / one-time / expiry ----
class TestState:
    def _state(self):
        r = requests.get(f"{LOCAL}/auth/google/mobile/start", allow_redirects=False)
        return _state_from(r.headers["location"])[1]

    def test_tampered_payload_rejected(self):
        st = self._state()
        h, p, s = st.split(".")
        payload = json.loads(base64.urlsafe_b64decode(p + "=" * (-len(p) % 4)))
        payload["role"] = "admin"
        p2 = base64.urlsafe_b64encode(json.dumps(payload).encode()).decode().rstrip("=")
        r = requests.get(f"{PUBLIC}/auth/google/mobile/callback", params={"state": f"{h}.{p2}.{s}", "error": "x"},
                         allow_redirects=False)
        assert r.status_code == 400

    def test_alg_none_rejected(self):
        st = pyjwt.encode({"type": "google_mobile_oauth", "nonce": NONCES[-1] if NONCES else "n",
                           "exp": time.time() + 600}, None, algorithm="none")
        r = requests.get(f"{PUBLIC}/auth/google/mobile/callback", params={"state": st, "error": "x"},
                         allow_redirects=False)
        assert r.status_code == 400

    def test_replay_after_cancel(self):
        st = self._state()
        r1 = requests.get(f"{PUBLIC}/auth/google/mobile/callback", params={"state": st, "error": "access_denied"},
                          allow_redirects=False)
        assert r1.status_code == 302 and r1.headers["location"].startswith("eventra://oauth?error=")
        print("cancel deep link:", r1.headers["location"])
        r2 = requests.get(f"{PUBLIC}/auth/google/mobile/callback", params={"state": st, "error": "access_denied"},
                          allow_redirects=False)
        assert r2.status_code == 400


# ---- Feature 3: callback/exchange with mocked Google ----
def test_callback_exchange_mocked_google():
    import routes_auth
    from starlette.requests import Request
    from fastapi import HTTPException

    email = f"test_iter25_{SFX}@example.com"
    cid = os.environ.get("GOOGLE_CLIENT_ID") or "x"
    claims = {"aud": cid, "iss": "https://accounts.google.com", "email": email, "name": "TEST Iter25"}
    idt = "h." + base64.urlsafe_b64encode(json.dumps(claims).encode()).decode().rstrip("=") + ".s"
    bad_claims = dict(claims, aud="someone-else")
    bad_idt = "h." + base64.urlsafe_b64encode(json.dumps(bad_claims).encode()).decode().rstrip("=") + ".s"
    seen = []

    class Resp:
        def __init__(self, code): self.code = code
        def raise_for_status(self):
            if self.code == "http-fail":
                raise Exception("400")
        def json(self):
            if self.code == "boom":
                raise RuntimeError("unexpected")
            return {"id_token": bad_idt if self.code == "bad-aud" else idt}

    class Client:
        def __init__(self, *a, **k): pass
        async def __aenter__(self): return self
        async def __aexit__(self, *a): return False
        async def post(self, url, data=None, **k):
            if url != routes_auth.GOOGLE_TOKEN_URL:  # e.g. welcome email: swallow, never hit network
                return Resp("other")
            seen.append(data)
            return Resp(data["code"])
        async def get(self, *a, **k): raise AssertionError("unexpected")

    def req():
        return Request({"type": "http", "method": "GET", "scheme": "http", "path": "/", "query_string": b"",
                        "headers": [(b"host", b"eventvexa.com"), (b"x-forwarded-proto", b"https")],
                        "server": ("eventvexa.com", 443), "client": ("127.0.0.1", 0)})

    async def new_state():
        s = await routes_auth.google_mobile_start(req(), role="customer")
        return _state_from(s.headers["location"])[1]

    async def run():
        import core, email_service
        from motor.motor_asyncio import AsyncIOMotorClient
        fresh_db = AsyncIOMotorClient(os.environ["MONGO_URL"])[os.environ["DB_NAME"]]  # bind to this loop
        saved_db = (core.db, routes_auth.db, email_service.db)
        core.db = routes_auth.db = email_service.db = fresh_db
        out = {}
        orig = routes_auth.httpx.AsyncClient
        routes_auth.httpx.AsyncClient = Client
        try:
            st = await new_state()
            cb = await routes_auth.google_mobile_callback(req(), code="good", state=st)
            out["ok"] = (cb.status_code, cb.headers["location"])
            code = parse_qs(urlparse(cb.headers["location"]).query)["code"][0]
            out["record"] = DB.mobile_google_exchanges.find_one({"code": code}, {"_id": 0})
            out["ex"] = await routes_auth.google_mobile_exchange(routes_auth.MobileGoogleExchangeBody(code=code))
            out["ex_used_record"] = DB.mobile_google_exchanges.find_one({"code": code}, {"_id": 0})
            try:
                await routes_auth.google_mobile_exchange(routes_auth.MobileGoogleExchangeBody(code=code))
                out["reuse"] = "allowed"
            except HTTPException as e:
                out["reuse"] = e.status_code
            for kind in ("http-fail", "bad-aud", "boom"):
                st2 = await new_state()
                r = await routes_auth.google_mobile_callback(req(), code=kind, state=st2)
                out[kind] = (r.status_code, r.headers["location"])
            st3 = await new_state()
            r = await routes_auth.google_mobile_callback(req(), code=None, state=st3, error="access_denied")
            out["cancel"] = (r.status_code, r.headers["location"])
            # expired exchange code (fresh, valid-looking record)
            st4 = await new_state()
            cb4 = await routes_auth.google_mobile_callback(req(), code="good", state=st4)
            code4 = parse_qs(urlparse(cb4.headers["location"]).query)["code"][0]
            DB.mobile_google_exchanges.update_one({"code": code4}, {"$set": {"expires_ts": time.time() - 1}})
            try:
                await routes_auth.google_mobile_exchange(routes_auth.MobileGoogleExchangeBody(code=code4))
                out["expired"] = "allowed"
            except HTTPException as e:
                out["expired"] = e.status_code
        finally:
            routes_auth.httpx.AsyncClient = orig
            core.db, routes_auth.db, email_service.db = saved_db
        return out

    try:
        out = asyncio.run(run())
        print("FLOW:", {k: v for k, v in out.items() if k not in ("ex", "record", "ex_used_record")})
        assert all(d["redirect_uri"] == "https://eventvexa.com/api/auth/google/mobile/callback" for d in seen)
        assert out["ok"][0] == 302 and out["ok"][1].startswith("eventra://oauth?code=gex_")
        rec = out["record"]
        assert rec and "token" not in rec and not any("eyJ" in str(v) for v in rec.values())
        assert isinstance(rec["expires_at"], datetime)
        ttl = rec["expires_ts"] - time.time()
        assert 0 < ttl <= 120
        assert out["ex"]["token"] and out["ex"]["user"]["email"] == email and "password_hash" not in out["ex"]["user"]
        assert out["ex_used_record"]["used"] is True and "token" not in out["ex_used_record"]
        me = requests.get(f"{PUBLIC}/auth/me", headers={"Authorization": f"Bearer {out['ex']['token']}"})
        assert me.status_code == 200 and me.json()["email"] == email
        assert out["reuse"] == 400 and out["expired"] == 400
        for kind in ("http-fail", "bad-aud", "boom"):
            assert out[kind] == (302, "eventra://oauth?error=google_sign_in_failed"), (kind, out[kind])
        assert out["cancel"] == (302, "eventra://oauth?error=google_sign_in_failed")
    finally:
        u = DB.users.find_one({"email": email}, {"_id": 0, "id": 1})
        if u:
            DB.mobile_google_exchanges.delete_many({"user_id": u["id"]})
            DB.audit_logs.delete_many({"user_id": u["id"]})
            DB.audit_logs.delete_many({"entity_id": u["id"]})
            DB.rewards_transactions.delete_many({"user_id": u["id"]})
            DB.users.delete_one({"id": u["id"]})


# ---- Feature 4: existing POST Google flows ----
def test_existing_google_post_routes():
    r = requests.post(f"{PUBLIC}/auth/google", json={})
    assert r.status_code == 400 and "Missing Google authorization code" in r.text
    r2 = requests.post(f"{PUBLIC}/auth/google/id-token", json={})
    assert r2.status_code == 422


# ---- Feature 7: TTL indexes ----
def test_ttl_and_unique_indexes():
    s = DB.mobile_google_states.index_information()
    e = DB.mobile_google_exchanges.index_information()
    assert any(v["key"] == [("expires_at", 1)] and v.get("expireAfterSeconds") == 0 for v in s.values())
    assert any(v["key"] == [("expires_at", 1)] and v.get("expireAfterSeconds") == 0 for v in e.values())
    assert any(v["key"] == [("nonce", 1)] and v.get("unique") for v in s.values())
    assert any(v["key"] == [("code", 1)] and v.get("unique") for v in e.values())
    for c in (DB.mobile_google_states, DB.mobile_google_exchanges):
        assert c.count_documents({"expires_at": {"$not": {"$type": "date"}}}) == 0
        assert c.count_documents({"token": {"$exists": True}}) == 0


# ---- Features 5/6: gate staff events + scans + assignment ----
EA, EB, ED, EO = (f"evt_TEST_i25_{x}_{SFX}" for x in ("a", "b", "draft", "other"))
CP1, CP2 = f"cp_TEST_i25_1_{SFX}", f"cp_TEST_i25_2_{SFX}"
S1 = f"test-i25-s1-{SFX}@example.com"
TCODE = f"TEST-I25-{SFX.upper()}"
FORBIDDEN = {"organizer_id", "checkin_pin", "checkin_code", "categories", "revenue", "payout", "commission",
             "price", "price_override", "pin", "organizer", "tickets_sold", "bank_details"}


def _login(email, pw):
    r = requests.post(f"{PUBLIC}/auth/login", json={"email": email, "password": pw}, timeout=30)
    if r.status_code != 200:
        pytest.skip(f"login failed {email}: {r.status_code}")
    return r.json()


def _ck(email, pin="4567"):
    r = requests.post(f"{PUBLIC}/checkin/login", json={"mode": "staff", "email": email, "pin": pin})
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


@pytest.fixture(scope="module")
def g():
    org = _login("organizer@eventra.example", "Organizer@123")
    oh = {"Authorization": f"Bearer {org['token']}"}
    occ = {"id": f"occ_TEST_{SFX}", "label": "QA", "date": "2030-01-01", "time": "18:00", "venue": "QA",
           "city": "Ahmedabad", "status": "scheduled", "price_override": 999}
    fin = {"categories": [{"name": "General", "price": 500}], "revenue": 777111, "commission": 10,
           "payout": {"acct": "x"}}
    evs = [(EA, "published", org["user"]["id"], [{"id": CP1, "name": "Main"}, {"id": CP2, "name": "VIP"}]),
           (EB, "published", org["user"]["id"], [{"id": "cp_b", "name": "B"}]),
           (ED, "draft", org["user"]["id"], [{"id": "cp_d", "name": "D"}]),
           (EO, "published", "user_TEST_other_org", [{"id": "cp_o", "name": "O"}])]
    for eid, status, oid, cps in evs:
        DB.events.insert_one({"id": eid, "organizer_id": oid, "title": f"TEST {eid}", "status": status,
                              "occurrences": [occ], "checkpoints": cps, "checkin_pin": "1111", **fin})
    DB.tickets.insert_one({"id": f"tkt_TEST_{SFX}", "code": TCODE, "event_id": EA, "occurrence_id": occ["id"],
                           "status": "valid", "category": "General", "holder_name": "TEST Holder",
                           "checked_in": False, "scans": []})
    ids = []
    r = requests.post(f"{PUBLIC}/gate/staff", headers=oh, json={"name": "TEST I25", "email": S1, "pin": "4567",
                      "event_ids": [EA, ED], "checkpoint_ids": [CP1]})
    assert r.status_code == 200, r.text
    ids.append(r.json()["staff"]["id"])
    yield {"oh": oh, "ids": ids, "org_id": org["user"]["id"]}
    ids += [d["id"] for d in DB.checkers.find({"email": {"$regex": f"^test-i25-.*{SFX}"}}, {"id": 1})]
    DB.checkers.delete_many({"id": {"$in": ids}})
    DB.audit_logs.delete_many({"entity_id": {"$in": ids}})
    DB.tickets.delete_one({"id": f"tkt_TEST_{SFX}"})
    DB.events.delete_many({"id": {"$in": [EA, EB, ED, EO]}})


class TestGate:
    def test_staff_events_published_only_safe(self, g):
        r = requests.get(f"{PUBLIC}/gate/staff/events", headers=_ck(S1))
        assert r.status_code == 200, r.text
        ev = r.json()["events"]
        assert [e["id"] for e in ev] == [EA]  # draft ED excluded
        assert [c["id"] for c in ev[0]["checkpoints"]] == [CP1]
        assert ev[0]["assigned_checkpoint_ids"] == [CP1]
        assert not (_keys(r.json(), set()) & FORBIDDEN)
        assert "777111" not in r.text and "1111" not in r.text and "999" not in r.text

    def test_assign_validations(self, g):
        base = {"name": "TEST X", "pin": "4567", "checkpoint_ids": []}
        r = requests.post(f"{PUBLIC}/gate/staff", headers=g["oh"], json={**base, "email": S1.upper(), "event_ids": [EA]})
        assert r.status_code == 400  # duplicate (case-insensitive)
        r = requests.post(f"{PUBLIC}/gate/staff", headers=g["oh"],
                          json={**base, "email": f"test-i25-o-{SFX}@example.com", "event_ids": [EO]})
        assert r.status_code == 404  # not owner
        r = requests.post(f"{PUBLIC}/gate/staff", headers=g["oh"],
                          json={**base, "email": f"test-i25-c-{SFX}@example.com", "event_ids": [EA],
                                "checkpoint_ids": ["cp_b"]})
        assert r.status_code == 400  # checkpoint of a different event
        r = requests.post(f"{PUBLIC}/gate/staff", headers=g["oh"],
                          json={**base, "email": f"test-i25-p-{SFX}@example.com", "event_ids": [EA], "pin": "12"})
        assert r.status_code == 400
        r = requests.post(f"{PUBLIC}/gate/staff", headers=g["oh"],
                          json={**base, "email": f"test-i25-e-{SFX}@example.com", "event_ids": []})
        assert r.status_code == 422
        cust = _login("customer@eventra.example", "Customer@123")
        r = requests.post(f"{PUBLIC}/gate/staff", headers={"Authorization": f"Bearer {cust['token']}"},
                          json={**base, "email": f"test-i25-u-{SFX}@example.com", "event_ids": [EA]})
        assert r.status_code == 403
        lst = requests.get(f"{PUBLIC}/gate/staff", params={"event_id": EA}, headers=g["oh"])
        assert lst.status_code == 200 and all("pin" not in s for s in lst.json()["staff"])

    def test_camera_activity_qr_manual(self, g):
        h = _ck(S1)
        cam = requests.post(f"{PUBLIC}/gate/camera/test", headers=h, json={"event_id": EA, "checkpoint_id": CP1})
        assert cam.status_code == 200 and cam.json()["status"] == "camera_ready"
        cam2 = requests.post(f"{PUBLIC}/gate/camera/test", headers=h, json={"event_id": EA, "checkpoint_id": CP2})
        assert cam2.status_code == 403
        bad_cp = requests.post(f"{PUBLIC}/gate/scan/qr", headers=h,
                               json={"event_id": EA, "checkpoint_id": CP2, "qr_payload": TCODE})
        assert bad_cp.status_code == 403
        q = requests.post(f"{PUBLIC}/gate/scan/qr", headers=h, json={"event_id": EA, "checkpoint_id": CP1,
                                                                  "qr_payload": TCODE})
        assert q.status_code == 200 and q.json().get("status") == "checked_in", q.text
        m = requests.post(f"{PUBLIC}/gate/scan/manual", headers=h, json={"event_id": EA, "checkpoint_id": CP1,
                                                                      "code": TCODE})
        assert m.status_code == 200 and m.json().get("status") == "already_checked_in"
        empty = requests.post(f"{PUBLIC}/gate/scan/manual", headers=h, json={"event_id": EA, "checkpoint_id": CP1})
        assert empty.status_code == 400
        act = requests.get(f"{PUBLIC}/gate/activity", params={"event_id": EA}, headers=h)
        assert act.status_code == 200 and act.json()["activity"][0]["ticket_code"] == TCODE
        other = requests.post(f"{PUBLIC}/gate/scan/qr", headers=h, json={"event_id": EB, "checkpoint_id": "cp_b",
                                                                      "qr_payload": TCODE})
        assert other.status_code == 403

    def test_unassigned_after_token_issue_denied(self, g):
        h = _ck(S1)
        DB.checkers.update_one({"id": g["ids"][0]}, {"$set": {"event_ids": [ED]}})
        try:
            for path, body in (("scan/qr", {"qr_payload": TCODE}), ("scan/manual", {"code": TCODE}),
                               ("camera/test", {})):
                r = requests.post(f"{PUBLIC}/gate/{path}", headers=h, json={"event_id": EA, "checkpoint_id": CP1, **body})
                assert r.status_code == 403, (path, r.status_code)
            assert requests.get(f"{PUBLIC}/gate/activity", params={"event_id": EA}, headers=h).status_code == 403
        finally:
            DB.checkers.update_one({"id": g["ids"][0]}, {"$set": {"event_ids": [EA, ED]}})

    def test_deactivated_staff_denied_everywhere(self, g):
        h = _ck(S1)
        DB.checkers.update_one({"id": g["ids"][0]}, {"$set": {"active": False}})
        try:
            for path, body in (("scan/qr", {"qr_payload": TCODE}), ("scan/manual", {"code": TCODE}),
                               ("camera/test", {})):
                r = requests.post(f"{PUBLIC}/gate/{path}", headers=h, json={"event_id": EA, "checkpoint_id": CP1, **body})
                assert r.status_code == 403, (path, r.status_code)
            assert requests.get(f"{PUBLIC}/gate/activity", params={"event_id": EA}, headers=h).status_code == 403
            assert requests.get(f"{PUBLIC}/gate/staff/events", headers=h).status_code == 403
            legacy = requests.post(f"{PUBLIC}/checkin/scan", headers=h,
                                   json={"event_id": EA, "checkpoint_id": CP1, "code": TCODE})
            print("legacy /checkin/scan with deactivated staff token ->", legacy.status_code)
            ctx = requests.get(f"{PUBLIC}/checkin/context", headers=h)
            print("legacy /checkin/context with deactivated staff token ->", ctx.status_code)
            relog = requests.post(f"{PUBLIC}/checkin/login", json={"mode": "staff", "email": S1, "pin": "4567"})
            assert relog.status_code == 401
        finally:
            DB.checkers.update_one({"id": g["ids"][0]}, {"$set": {"active": True}})

    def test_checkpoint_narrowed_after_token_issue(self, g):
        """Observation: checkpoint restriction source (JWT vs DB)."""
        DB.checkers.update_one({"id": g["ids"][0]}, {"$set": {"checkpoint_ids": []}})
        h = _ck(S1)  # token issued with unrestricted checkpoints
        DB.checkers.update_one({"id": g["ids"][0]}, {"$set": {"checkpoint_ids": [CP1]}})
        try:
            r = requests.post(f"{PUBLIC}/gate/camera/test", headers=h, json={"event_id": EA, "checkpoint_id": CP2})
            print("narrowed checkpoint, old token camera/test CP2 ->", r.status_code)
        finally:
            DB.checkers.update_one({"id": g["ids"][0]}, {"$set": {"checkpoint_ids": [CP1]}})
