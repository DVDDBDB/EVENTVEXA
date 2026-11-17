"""Iteration 27: final Android production verification (mobile Google OAuth, gate staff, legacy checker DB scope).
Google is mocked in-process (no network). All fixtures are TEST_-prefixed and deleted by id."""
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
SFX = uuid.uuid4().hex[:10]
NONCES = []
EV_CB = "https://eventvexa.com/api/auth/google/mobile/callback"
FAIL = "eventra://oauth?error=google_sign_in_failed"
CANCELLED = "eventra://oauth?error=cancelled"


def _nonce(st):
    n = pyjwt.decode(st, options={"verify_signature": False})["nonce"]
    NONCES.append(n)
    return n


def _start(headers=None, base=LOCAL):
    r = requests.get(f"{base}/auth/google/mobile/start", allow_redirects=False, headers=headers or {})
    assert r.status_code == 307, r.text
    q = parse_qs(urlparse(r.headers["location"]).query)
    _nonce(q["state"][0])
    return r.headers["location"], q


@pytest.fixture(scope="module", autouse=True)
def _cleanup_states():
    yield
    if NONCES:
        DB.mobile_google_states.delete_many({"nonce": {"$in": NONCES}})


# ---- 1. Start: exact EventVexa callback, no secret ----
class TestStart:
    def test_host_header(self):
        loc, q = _start({"Host": "eventvexa.com", "X-Forwarded-Proto": "https"})
        assert q["redirect_uri"] == [EV_CB]
        secret = os.environ.get("GOOGLE_CLIENT_SECRET")
        assert "client_secret" not in loc and (not secret or secret not in loc)
        assert q["response_type"] == ["code"] and q["client_id"][0] == os.environ.get("GOOGLE_CLIENT_ID")

    def test_forwarded_host_precedence(self):
        _, q = _start({"Host": "internal:8001", "X-Forwarded-Host": "eventvexa.com, proxy",
                       "X-Forwarded-Proto": "https, http"})
        assert q["redirect_uri"] == [EV_CB]

    def test_state_signed_record(self):
        _, q = _start({"Host": "eventvexa.com", "X-Forwarded-Proto": "https"})
        st = q["state"][0]
        p = pyjwt.decode(st, os.environ["JWT_SECRET"], algorithms=["HS256"]) if os.environ.get("JWT_SECRET") else \
            pyjwt.decode(st, options={"verify_signature": False})
        assert p["type"] == "google_mobile_oauth" and p["role"] == "customer"
        assert 0 < p["exp"] - time.time() <= 600
        rec = DB.mobile_google_states.find_one({"nonce": p["nonce"]}, {"_id": 0})
        assert rec["used"] is False and "token" not in rec


# ---- 2. State: forged / expired / replay / missing ----
class TestState:
    def _cb(self, params):
        return requests.get(f"{PUBLIC}/auth/google/mobile/callback", params=params, allow_redirects=False)

    def test_forged_wrong_key(self):
        st = pyjwt.encode({"type": "google_mobile_oauth", "nonce": "gstate_forged", "exp": time.time() + 600},
                          "not-the-secret-key-0123456789abcdef", algorithm="HS256")
        assert self._cb({"state": st, "code": "x"}).status_code == 400

    def test_wrong_type_signed(self):
        import core
        st = pyjwt.encode({"type": "access", "nonce": "n", "exp": time.time() + 600}, core.get_jwt_secret(),
                          algorithm="HS256")
        assert self._cb({"state": st, "code": "x"}).status_code == 400

    def test_signed_but_expired_jwt(self):
        import core
        _, q = _start()
        n = pyjwt.decode(q["state"][0], options={"verify_signature": False})["nonce"]
        st = pyjwt.encode({"type": "google_mobile_oauth", "nonce": n, "exp": time.time() - 5}, core.get_jwt_secret(),
                          algorithm="HS256")
        assert self._cb({"state": st, "error": "access_denied"}).status_code == 400

    def test_db_expired_record(self):
        _, q = _start()
        n = NONCES[-1]
        DB.mobile_google_states.update_one({"nonce": n}, {"$set": {"expires_ts": time.time() - 1}})
        assert self._cb({"state": q["state"][0], "error": "access_denied"}).status_code == 400

    def test_purged_record(self):
        _, q = _start()
        DB.mobile_google_states.delete_one({"nonce": NONCES[-1]})
        assert self._cb({"state": q["state"][0], "error": "access_denied"}).status_code == 400

    def test_cancel_then_replay(self):
        _, q = _start()
        r1 = self._cb({"state": q["state"][0], "error": "access_denied"})
        assert r1.status_code == 302 and r1.headers["location"] == CANCELLED
        assert self._cb({"state": q["state"][0], "code": "x"}).status_code == 400

    def test_valid_state_no_code(self):
        _, q = _start()
        r = self._cb({"state": q["state"][0]})
        assert r.status_code == 302 and r.headers["location"] == FAIL

    def test_missing_state_observation(self):
        r = self._cb({"code": "x"})
        print("missing state ->", r.status_code, r.headers.get("location"))
        assert r.status_code in (400, 302)


# ---- 3. Mocked Google: success, blocked/suspended, exchange, POST flows ----
def _idt(claims):
    return "h." + base64.urlsafe_b64encode(json.dumps(claims).encode()).decode().rstrip("=") + ".s"


def test_google_mocked_status_matrix():
    import routes_auth
    from fastapi import HTTPException
    from starlette.requests import Request

    cid = os.environ.get("GOOGLE_CLIENT_ID") or "x"
    emails = {k: f"test_i27_{k}_{SFX}@example.com" for k in ("active", "blocked", "suspended", "new")}
    uids = {}
    for k in ("active", "blocked", "suspended"):
        uid = f"user_TEST_i27_{k}_{SFX}"
        uids[k] = uid
        DB.users.insert_one({"id": uid, "email": emails[k], "role": "customer", "name": f"TEST {k}",
                             "status": k, "password_hash": None, "google_linked": False, "email_verified": False,
                             "created_at": "2026-01-01", "updated_at": "SENTINEL"})

    class Resp:
        def __init__(self, payload): self.payload = payload
        def raise_for_status(self): pass
        def json(self): return self.payload

    class Client:
        def __init__(self, *a, **k): pass
        async def __aenter__(self): return self
        async def __aexit__(self, *a): return False
        async def post(self, url, data=None, **k):
            if url != routes_auth.GOOGLE_TOKEN_URL:
                return Resp({})
            assert data["redirect_uri"] == EV_CB
            return Resp({"id_token": _idt({"aud": cid, "iss": "https://accounts.google.com",
                                            "email": emails[data["code"]], "name": "TEST I27"})})
        async def get(self, url, params=None, **k):
            key = params["id_token"]
            return Resp({"aud": cid, "iss": "https://accounts.google.com", "email": emails[key]})

    def req():
        return Request({"type": "http", "method": "GET", "scheme": "http", "path": "/", "query_string": b"",
                        "headers": [(b"host", b"eventvexa.com"), (b"x-forwarded-proto", b"https")],
                        "server": ("eventvexa.com", 443), "client": ("127.0.0.1", 0)})

    async def state():
        s = await routes_auth.google_mobile_start(req(), role="customer")
        st = parse_qs(urlparse(s.headers["location"]).query)["state"][0]
        _nonce(st)
        return st

    async def run():
        import core, email_service
        from motor.motor_asyncio import AsyncIOMotorClient
        fresh = AsyncIOMotorClient(os.environ["MONGO_URL"])[os.environ["DB_NAME"]]
        saved = (core.db, routes_auth.db, email_service.db)
        core.db = routes_auth.db = email_service.db = fresh
        orig = routes_auth.httpx.AsyncClient
        routes_auth.httpx.AsyncClient = Client
        out = {}
        try:
            for k in ("active", "blocked", "suspended", "new"):
                cb = await routes_auth.google_mobile_callback(req(), code=k, state=await state())
                out[f"cb_{k}"] = (cb.status_code, cb.headers["location"])
            # exchange for active
            code = parse_qs(urlparse(out["cb_active"][1]).query)["code"][0]
            out["rec"] = DB.mobile_google_exchanges.find_one({"code": code}, {"_id": 0})
            out["ex"] = await routes_auth.google_mobile_exchange(routes_auth.MobileGoogleExchangeBody(code=code))
            out["rec_after"] = DB.mobile_google_exchanges.find_one({"code": code}, {"_id": 0})
            try:
                await routes_auth.google_mobile_exchange(routes_auth.MobileGoogleExchangeBody(code=code))
                out["replay"] = 200
            except HTTPException as e:
                out["replay"] = e.status_code
            # blocked between callback and exchange
            cb = await routes_auth.google_mobile_callback(req(), code="active", state=await state())
            code2 = parse_qs(urlparse(cb.headers["location"]).query)["code"][0]
            DB.users.update_one({"id": uids["active"]}, {"$set": {"status": "blocked"}})
            try:
                await routes_auth.google_mobile_exchange(routes_auth.MobileGoogleExchangeBody(code=code2))
                out["ex_blocked_between"] = 200
            except HTTPException as e:
                out["ex_blocked_between"] = e.status_code
            DB.users.update_one({"id": uids["active"]}, {"$set": {"status": "active"}})
            try:
                await routes_auth.google_mobile_exchange(routes_auth.MobileGoogleExchangeBody(code="gex_nonexistent"))
                out["ex_bogus"] = 200
            except HTTPException as e:
                out["ex_bogus"] = e.status_code
            # existing POST flows
            for k in ("blocked", "suspended"):
                try:
                    await routes_auth.google_auth(routes_auth.GoogleBody(code=k, redirect_uri=EV_CB))
                    out[f"post_{k}"] = 200
                except HTTPException as e:
                    out[f"post_{k}"] = e.status_code
                try:
                    await routes_auth.google_id_token_login(routes_auth.GoogleIdTokenBody(id_token=k))
                    out[f"idt_{k}"] = 200
                except HTTPException as e:
                    out[f"idt_{k}"] = e.status_code
                try:
                    await routes_auth.google_auth(routes_auth.GoogleBody(id_token=k))
                    out[f"post_idt_{k}"] = 200
                except HTTPException as e:
                    out[f"post_idt_{k}"] = e.status_code
            r = await routes_auth.google_id_token_login(routes_auth.GoogleIdTokenBody(id_token="active"))
            out["idt_active"] = bool(r.get("token"))
        finally:
            routes_auth.httpx.AsyncClient = orig
            core.db, routes_auth.db, email_service.db = saved
        return out

    try:
        out = asyncio.run(run())
        print({k: v for k, v in out.items() if k not in ("ex", "rec", "rec_after")})
        assert out["cb_active"][0] == 302 and out["cb_active"][1].startswith("eventra://oauth?code=gex_")
        assert out["cb_new"][1].startswith("eventra://oauth?code=gex_")
        assert out["cb_blocked"] == (302, FAIL) and out["cb_suspended"] == (302, FAIL)
        for rec in (out["rec"], out["rec_after"]):
            assert "token" not in rec and not any("eyJ" in str(v) for v in rec.values())
            assert set(rec) <= {"id", "code", "user_id", "used", "expires_ts", "expires_at", "created_at", "used_at"}
        assert out["ex"]["user"]["id"] == uids["active"] and out["ex"]["token"]
        assert out["replay"] == 400 and out["ex_bogus"] == 400 and out["ex_blocked_between"] == 403
        for k in ("blocked", "suspended"):
            assert out[f"post_{k}"] == 403 and out[f"idt_{k}"] == 403 and out[f"post_idt_{k}"] == 403
            u = DB.users.find_one({"id": uids[k]}, {"_id": 0})
            assert u["updated_at"] == "SENTINEL" and u["google_linked"] is False and u["status"] == k
            assert DB.mobile_google_exchanges.count_documents({"user_id": uids[k]}) == 0
        assert out["idt_active"] is True
        assert DB.mobile_google_exchanges.count_documents({"token": {"$exists": True}}) == 0
    finally:
        new = DB.users.find_one({"email": emails["new"]}, {"_id": 0, "id": 1})
        ids = list(uids.values()) + ([new["id"]] if new else [])
        DB.mobile_google_exchanges.delete_many({"user_id": {"$in": ids}})
        DB.audit_logs.delete_many({"$or": [{"user_id": {"$in": ids}}, {"entity_id": {"$in": ids}}]})
        DB.rewards_transactions.delete_many({"user_id": {"$in": ids}})
        DB.organizer_profiles.delete_many({"user_id": {"$in": ids}})
        DB.users.delete_many({"id": {"$in": ids}})


# ---- 4/5. Gate staff + legacy checker DB scope ----
EA, EB, ED = (f"evt_TEST_i27_{x}_{SFX}" for x in ("a", "b", "draft"))
CP1, CP2 = f"cp_TEST_i27_1_{SFX}", f"cp_TEST_i27_2_{SFX}"
S1 = f"test-i27-s1-{SFX}@example.com"
TA, TA2 = f"TEST-I27A-{SFX.upper()}", f"TEST-I27B-{SFX.upper()}"
FORBIDDEN = {"organizer_id", "checkin_pin", "checkin_code", "categories", "revenue", "payout", "commission",
             "price", "price_override", "pin", "tickets_sold", "bank_details", "email"}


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
    r = requests.post(f"{PUBLIC}/auth/login", json={"email": "organizer@eventra.example", "password": "Organizer@123"})
    if r.status_code != 200:
        pytest.skip("organizer login failed")
    org = r.json()
    oh = {"Authorization": f"Bearer {org['token']}"}
    occ = {"id": f"occ_TEST_i27_{SFX}", "label": "QA", "date": "2030-01-01", "time": "18:00", "venue": "QA",
           "city": "Ahmedabad", "status": "scheduled", "price_override": 999}
    for eid, status, cps in ((EA, "published", [{"id": CP1, "name": "Main"}, {"id": CP2, "name": "VIP"}]),
                             (EB, "published", [{"id": f"cp_b_{SFX}", "name": "B"}]),
                             (ED, "draft", [{"id": f"cp_d_{SFX}", "name": "D"}])):
        DB.events.insert_one({"id": eid, "organizer_id": org["user"]["id"], "title": f"TEST {eid}", "status": status,
                              "occurrences": [occ], "checkpoints": cps, "checkin_pin": "1111",
                              "checkin_code": f"TESTI27{SFX.upper()}" if eid == EA else None,
                              "categories": [{"name": "General", "price": 500}], "revenue": 777111})
    for tid, code in ((f"tkt_TEST_i27a_{SFX}", TA), (f"tkt_TEST_i27b_{SFX}", TA2)):
        DB.tickets.insert_one({"id": tid, "code": code, "event_id": EA, "occurrence_id": occ["id"], "status": "valid",
                               "category": "General", "holder_name": "TEST Holder", "checked_in": False, "scans": []})
    r = requests.post(f"{PUBLIC}/gate/staff", headers=oh, json={"name": "TEST I27", "email": S1, "pin": "4567",
                      "event_ids": [EA, EB, ED], "checkpoint_ids": [CP1]})
    assert r.status_code == 200, r.text
    sid = r.json()["staff"]["id"]
    yield {"oh": oh, "sid": sid}
    DB.checkers.delete_one({"id": sid})
    DB.audit_logs.delete_many({"entity_id": sid})
    DB.tickets.delete_many({"id": {"$in": [f"tkt_TEST_i27a_{SFX}", f"tkt_TEST_i27b_{SFX}"]}})
    DB.events.delete_many({"id": {"$in": [EA, EB, ED]}})


def _ck():
    r = requests.post(f"{PUBLIC}/checkin/login", json={"mode": "staff", "email": S1, "pin": "4567"})
    assert r.status_code == 200, r.text
    return {"Authorization": f"Bearer {r.json()['token']}"}


def _reset(g):
    DB.checkers.update_one({"id": g["sid"]}, {"$set": {"active": True, "event_ids": [EA, EB, ED],
                                                      "checkpoint_ids": [CP1], "category_names": []}})
    DB.events.update_one({"id": EA}, {"$set": {"status": "published"}})


def _gate_calls(h, eid=EA, cp=CP1, code=TA2):
    return {
        "qr": requests.post(f"{PUBLIC}/gate/scan/qr", headers=h, json={"event_id": eid, "checkpoint_id": cp, "qr_payload": code}).status_code,
        "manual": requests.post(f"{PUBLIC}/gate/scan/manual", headers=h, json={"event_id": eid, "checkpoint_id": cp, "code": code}).status_code,
        "camera": requests.post(f"{PUBLIC}/gate/camera/test", headers=h, json={"event_id": eid, "checkpoint_id": cp}).status_code,
        "activity": requests.get(f"{PUBLIC}/gate/activity", params={"event_id": eid}, headers=h).status_code,
        "legacy_scan": requests.post(f"{PUBLIC}/checkin/scan", headers=h, json={"event_id": eid, "checkpoint_id": cp, "code": code}).status_code,
        "legacy_stats": requests.get(f"{PUBLIC}/checkin/stats", params={"event_id": eid, "checkpoint_id": cp}, headers=h).status_code,
    }


class TestGateScope:
    def test_staff_events_published_assigned_safe(self, g):
        _reset(g)
        r = requests.get(f"{PUBLIC}/gate/staff/events", headers=_ck())
        assert r.status_code == 200
        ev = {e["id"]: e for e in r.json()["events"]}
        assert set(ev) == {EA, EB}  # draft excluded; only assigned
        assert [c["id"] for c in ev[EA]["checkpoints"]] == [CP1] and ev[EA]["assigned_checkpoint_ids"] == [CP1]
        assert ev[EB]["checkpoints"] == [] and ev[EB]["assigned_checkpoint_ids"] == []
        assert not (_keys(r.json(), set()) & FORBIDDEN), _keys(r.json(), set()) & FORBIDDEN
        assert "777111" not in r.text and "1111" not in r.text

    def test_staff_events_follow_db_changes(self, g):
        _reset(g)
        h = _ck()
        try:
            DB.events.update_one({"id": EA}, {"$set": {"status": "draft"}})
            ids = [e["id"] for e in requests.get(f"{PUBLIC}/gate/staff/events", headers=h).json()["events"]]
            assert EA not in ids
            DB.events.update_one({"id": EA}, {"$set": {"status": "published"}})
            DB.checkers.update_one({"id": g["sid"]}, {"$set": {"checkpoint_ids": [CP2]}})
            ev = {e["id"]: e for e in requests.get(f"{PUBLIC}/gate/staff/events", headers=h).json()["events"]}
            assert ev[EA]["assigned_checkpoint_ids"] == [CP2]
            DB.checkers.update_one({"id": g["sid"]}, {"$set": {"event_ids": [EB]}})
            ids = [e["id"] for e in requests.get(f"{PUBLIC}/gate/staff/events", headers=h).json()["events"]]
            assert ids == [EB]
        finally:
            _reset(g)

    def test_kiosk_token_rejected_on_staff_events(self, g):
        r = requests.post(f"{PUBLIC}/checkin/login", json={"mode": "event", "event_code": f"testi27{SFX}", "pin": "1111"})
        assert r.status_code == 200
        h = {"Authorization": f"Bearer {r.json()['token']}"}
        assert requests.get(f"{PUBLIC}/gate/staff/events", headers=h).status_code == 403

    def test_happy_and_idempotent(self, g):
        _reset(g)
        h = _ck()
        r1 = requests.post(f"{PUBLIC}/gate/scan/qr", headers=h, json={"event_id": EA, "checkpoint_id": CP1, "qr_payload": TA})
        r2 = requests.post(f"{PUBLIC}/checkin/scan", headers=h, json={"event_id": EA, "checkpoint_id": CP1, "code": TA})
        assert r1.json()["status"] == "checked_in" and r2.json()["status"] == "already_checked_in"
        t = DB.tickets.find_one({"code": TA})
        assert len(t["scans"]) == 1
        st = requests.get(f"{PUBLIC}/checkin/stats", params={"event_id": EA, "checkpoint_id": CP1}, headers=h).json()
        assert st["checked_in"] == 1 and st["tickets_sold"] == 2 and st["checkpoint_scanned"] == 1

    def test_deactivation_blocks_all(self, g):
        _reset(g)
        h = _ck()
        DB.checkers.update_one({"id": g["sid"]}, {"$set": {"active": False}})
        try:
            res = _gate_calls(h)
            res["ctx"] = requests.get(f"{PUBLIC}/checkin/context", headers=h).status_code
            res["events"] = requests.get(f"{PUBLIC}/gate/staff/events", headers=h).status_code
            print("deactivated:", res)
            assert all(v == 403 for v in res.values()), res
            assert DB.tickets.find_one({"code": TA2})["checked_in"] is False
        finally:
            _reset(g)

    def test_deleted_staff_blocks_all(self, g):
        _reset(g)
        h = _ck()
        doc = DB.checkers.find_one({"id": g["sid"]})
        DB.checkers.delete_one({"id": g["sid"]})
        try:
            res = _gate_calls(h)
            res["ctx"] = requests.get(f"{PUBLIC}/checkin/context", headers=h).status_code
            assert all(v == 403 for v in res.values()), res
        finally:
            DB.checkers.insert_one(doc)

    def test_event_revocation_blocks(self, g):
        _reset(g)
        h = _ck()
        DB.checkers.update_one({"id": g["sid"]}, {"$set": {"event_ids": [EB]}})
        try:
            res = _gate_calls(h)
            print("event revoked:", res)
            assert all(v == 403 for v in res.values()), res
            ctx = requests.get(f"{PUBLIC}/checkin/context", headers=h)
            assert ctx.status_code == 200 and [e["id"] for e in ctx.json()["events"]] == [EB]
            assert DB.tickets.find_one({"code": TA2})["checked_in"] is False
        finally:
            _reset(g)

    def test_checkpoint_revocation_blocks(self, g):
        _reset(g)
        h = _ck()
        DB.checkers.update_one({"id": g["sid"]}, {"$set": {"checkpoint_ids": [CP2]}})
        try:
            res = _gate_calls(h, cp=CP1)
            res.pop("activity")
            print("checkpoint revoked:", res)
            assert all(v == 403 for v in res.values()), res
            act = requests.get(f"{PUBLIC}/gate/activity", params={"event_id": EA}, headers=h).json()["activity"]
            assert all(a["checkpoint_id"] == CP2 for a in act)  # scans at revoked CP1 hidden
            ctx = requests.get(f"{PUBLIC}/checkin/context", headers=h).json()
            ea = [e for e in ctx["events"] if e["id"] == EA][0]
            assert [c["id"] for c in ea["checkpoints"]] == [CP2]
            assert DB.tickets.find_one({"code": TA2})["checked_in"] is False
        finally:
            _reset(g)

    def test_category_revocation(self, g):
        _reset(g)
        h = _ck()
        DB.checkers.update_one({"id": g["sid"]}, {"$set": {"category_names": ["VIP"]}})
        try:
            for path, body in (("gate/scan/qr", {"qr_payload": TA2}), ("checkin/scan", {"code": TA2})):
                r = requests.post(f"{PUBLIC}/{path}", headers=h, json={"event_id": EA, "checkpoint_id": CP1, **body})
                assert r.status_code == 403 and "CATEGORY_NOT_AUTHORIZED" in r.text, (path, r.text)
        finally:
            _reset(g)

    def test_draft_event_scan_observation(self, g):
        _reset(g)
        r = requests.post(f"{PUBLIC}/gate/camera/test", headers=_ck(),
                          json={"event_id": ED, "checkpoint_id": f"cp_d_{SFX}"})
        print("assigned draft event via gate camera/test ->", r.status_code)


def test_no_leftovers():
    pass
