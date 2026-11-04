"""Iteration 26: tests for the fixes made after iteration 25.
- Legacy /checkin/{context,scan,stats}: DB-backed staff scope (active flag, event_ids, checkpoint_ids, categories)
- Gate routes: DB checkpoint_ids are used instead of the JWT checkpoint_ids
- Shared event kiosk still works on the legacy routes
- Google login paths deny blocked/suspended users (google_auth, id-token, mobile exchange); cancel -> failed
No Google network calls (httpx mocked in-process). TEST_ fixtures are deleted by id."""
import asyncio
import base64
import json
import os
import sys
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
DB = MongoClient(os.environ["MONGO_URL"])[os.environ["DB_NAME"]]
SFX = uuid.uuid4().hex[:10]

EA, EB = f"evt_TEST_i26_a_{SFX}", f"evt_TEST_i26_b_{SFX}"
CP1, CP2 = f"cp_TEST_i26_1_{SFX}", f"cp_TEST_i26_2_{SFX}"
OCC = f"occ_TEST_i26_{SFX}"
S1 = f"test-i26-s1-{SFX}@example.com"
T_GEN, T_VIP, T_GEN2 = (f"TEST-I26-{x}-{SFX.upper()}" for x in ("GEN", "VIP", "GEN2"))
KCODE, KPIN = f"TESTK{SFX.upper()}", "9876"


def _login(email, pw):
    r = requests.post(f"{PUBLIC}/auth/login", json={"email": email, "password": pw}, timeout=30)
    if r.status_code != 200:
        pytest.skip(f"login failed {email}: {r.status_code}")
    return r.json()


def _ck(email=S1, pin="4567"):
    r = requests.post(f"{PUBLIC}/checkin/login", json={"mode": "staff", "email": email, "pin": pin})
    assert r.status_code == 200, r.text
    return {"Authorization": f"Bearer {r.json()['token']}"}


def _set(sid, **kw):
    DB.checkers.update_one({"id": sid}, {"$set": kw})


@pytest.fixture(scope="module")
def g():
    org = _login("organizer@eventra.example", "Organizer@123")
    oh = {"Authorization": f"Bearer {org['token']}"}
    occ = {"id": OCC, "label": "QA", "date": "2030-01-01", "time": "18:00", "venue": "QA", "city": "Ahmedabad",
           "status": "scheduled"}
    for eid, cps in ((EA, [{"id": CP1, "name": "Main"}, {"id": CP2, "name": "VIP"}]),
                     (EB, [{"id": f"cp_b_{SFX}", "name": "B"}])):
        DB.events.insert_one({"id": eid, "organizer_id": org["user"]["id"], "title": f"TEST {eid}",
                              "status": "published", "occurrences": [occ], "checkpoints": cps,
                              "checkin_code": KCODE if eid == EA else None, "checkin_pin": KPIN})
    tks = []
    for code, cat in ((T_GEN, "General"), (T_VIP, "VIP"), (T_GEN2, "General")):
        tid = f"tkt_TEST_{code}"
        tks.append(tid)
        DB.tickets.insert_one({"id": tid, "code": code, "event_id": EA, "occurrence_id": OCC, "status": "valid",
                               "category": cat, "holder_name": "TEST Holder", "checked_in": False, "scans": []})
    r = requests.post(f"{PUBLIC}/gate/staff", headers=oh, json={"name": "TEST I26", "email": S1, "pin": "4567",
                      "event_ids": [EA, EB], "checkpoint_ids": []})
    assert r.status_code == 200, r.text
    sid = r.json()["staff"]["id"]
    yield {"oh": oh, "sid": sid}
    DB.checkers.delete_one({"id": sid})
    DB.audit_logs.delete_many({"entity_id": sid})
    DB.tickets.delete_many({"id": {"$in": tks}})
    DB.events.delete_many({"id": {"$in": [EA, EB]}})


# ---- Legacy /checkin routes: DB-backed staff scope ----
class TestLegacyCheckinScope:
    def test_context_uses_db_checkpoints(self, g):
        h = _ck()  # token issued with unrestricted checkpoints
        _set(g["sid"], checkpoint_ids=[CP1])
        try:
            r = requests.get(f"{PUBLIC}/checkin/context", headers=h)
            assert r.status_code == 200, r.text
            d = r.json()
            assert d["checkpoint_ids"] == [CP1]
            ea = next(e for e in d["events"] if e["id"] == EA)
            assert [c["id"] for c in ea["checkpoints"]] == [CP1]
            # narrowed checkpoint -> legacy scan at CP2 denied, stats at CP2 denied
            s = requests.post(f"{PUBLIC}/checkin/scan", headers=h, json={"event_id": EA, "checkpoint_id": CP2,
                                                                       "code": T_GEN2})
            assert s.status_code == 403, s.text
            st = requests.get(f"{PUBLIC}/checkin/stats", params={"event_id": EA, "checkpoint_id": CP2}, headers=h)
            assert st.status_code == 403
            st_ok = requests.get(f"{PUBLIC}/checkin/stats", params={"event_id": EA, "checkpoint_id": CP1}, headers=h)
            assert st_ok.status_code == 200 and "checkpoint_scanned" in st_ok.json()
        finally:
            _set(g["sid"], checkpoint_ids=[])

    def test_scan_happy_and_idempotent(self, g):
        h = _ck()
        r1 = requests.post(f"{PUBLIC}/checkin/scan", headers=h, json={"event_id": EA, "checkpoint_id": CP1,
                                                                    "code": T_GEN})
        assert r1.status_code == 200 and r1.json()["status"] == "checked_in", r1.text
        r2 = requests.post(f"{PUBLIC}/checkin/scan", headers=h, json={"event_id": EA, "checkpoint_id": CP1,
                                                                    "code": T_GEN})
        assert r2.status_code == 200 and r2.json()["status"] == "already_checked_in"
        st = requests.get(f"{PUBLIC}/checkin/stats", params={"event_id": EA, "checkpoint_id": CP1}, headers=h)
        assert st.status_code == 200
        d = st.json()
        assert d["tickets_sold"] == 3 and d["checked_in"] == 1 and d["remaining"] == 2 and d["checkpoint_scanned"] == 1

    def test_category_restriction_from_db(self, g):
        h = _ck()
        _set(g["sid"], category_names=["General"])
        try:
            r = requests.post(f"{PUBLIC}/checkin/scan", headers=h, json={"event_id": EA, "checkpoint_id": CP1,
                                                                       "code": T_VIP})
            assert r.status_code == 403
            assert r.json()["detail"]["code"] == "CATEGORY_NOT_AUTHORIZED"
        finally:
            DB.checkers.update_one({"id": g["sid"]}, {"$unset": {"category_names": ""}})

    def test_unassigned_after_token_issue(self, g):
        h = _ck()
        _set(g["sid"], event_ids=[EB])
        try:
            s = requests.post(f"{PUBLIC}/checkin/scan", headers=h, json={"event_id": EA, "checkpoint_id": CP1,
                                                                       "code": T_GEN2})
            assert s.status_code == 403
            assert requests.get(f"{PUBLIC}/checkin/stats", params={"event_id": EA}, headers=h).status_code == 403
            ctx = requests.get(f"{PUBLIC}/checkin/context", headers=h)
            assert ctx.status_code == 200 and [e["id"] for e in ctx.json()["events"]] == [EB]
        finally:
            _set(g["sid"], event_ids=[EA, EB])

    def test_deactivated_staff_denied_on_legacy(self, g):
        h = _ck()
        _set(g["sid"], active=False)
        try:
            s = requests.post(f"{PUBLIC}/checkin/scan", headers=h, json={"event_id": EA, "checkpoint_id": CP1,
                                                                       "code": T_GEN2})
            assert s.status_code == 403, s.status_code
            assert requests.get(f"{PUBLIC}/checkin/context", headers=h).status_code == 403
            assert requests.get(f"{PUBLIC}/checkin/stats", params={"event_id": EA}, headers=h).status_code == 403
            t = DB.tickets.find_one({"code": T_GEN2}, {"_id": 0})
            assert t["checked_in"] is False  # nothing was written
        finally:
            _set(g["sid"], active=True)

    def test_deleted_staff_denied_on_legacy(self, g):
        h = _ck()
        doc = DB.checkers.find_one({"id": g["sid"]}, {"_id": 0})
        DB.checkers.delete_one({"id": g["sid"]})
        try:
            assert requests.get(f"{PUBLIC}/checkin/context", headers=h).status_code == 403
        finally:
            DB.checkers.insert_one(doc)


# ---- Gate routes: checkpoint scope from DB, not JWT ----
class TestGateDbCheckpoints:
    def test_narrowed_checkpoint_old_token(self, g):
        h = _ck()  # unrestricted token
        _set(g["sid"], checkpoint_ids=[CP1])
        try:
            cam = requests.post(f"{PUBLIC}/gate/camera/test", headers=h, json={"event_id": EA, "checkpoint_id": CP2})
            assert cam.status_code == 403
            q = requests.post(f"{PUBLIC}/gate/scan/qr", headers=h, json={"event_id": EA, "checkpoint_id": CP2,
                                                                       "qr_payload": T_GEN2})
            assert q.status_code == 403
            m = requests.post(f"{PUBLIC}/gate/scan/manual", headers=h, json={"event_id": EA, "checkpoint_id": CP2,
                                                                           "code": T_GEN2})
            assert m.status_code == 403
            act = requests.get(f"{PUBLIC}/gate/activity", params={"event_id": EA}, headers=h)
            assert act.status_code == 200
            print("activity with narrowed scope:", act.json())
        finally:
            _set(g["sid"], checkpoint_ids=[])

    def test_widened_checkpoint_old_token(self, g):
        _set(g["sid"], checkpoint_ids=[CP1])
        h = _ck()  # restricted token
        _set(g["sid"], checkpoint_ids=[])
        cam = requests.post(f"{PUBLIC}/gate/camera/test", headers=h, json={"event_id": EA, "checkpoint_id": CP2})
        assert cam.status_code == 200 and cam.json()["status"] == "camera_ready"


# ---- Shared kiosk (event mode) still works on legacy routes ----
class TestSharedKiosk:
    def test_kiosk_flow(self, g):
        r = requests.post(f"{PUBLIC}/checkin/login", json={"mode": "event", "event_code": KCODE.lower(), "pin": KPIN})
        assert r.status_code == 200, r.text
        assert r.json()["checker"]["mode"] == "event"
        h = {"Authorization": f"Bearer {r.json()['token']}"}
        ctx = requests.get(f"{PUBLIC}/checkin/context", headers=h)
        assert ctx.status_code == 200 and [e["id"] for e in ctx.json()["events"]] == [EA]
        assert len(ctx.json()["events"][0]["checkpoints"]) == 2
        s = requests.post(f"{PUBLIC}/checkin/scan", headers=h, json={"event_id": EA, "checkpoint_id": CP2,
                                                                   "code": T_VIP})
        assert s.status_code == 200 and s.json()["status"] == "checked_in", s.text
        assert requests.get(f"{PUBLIC}/checkin/stats", params={"event_id": EA}, headers=h).status_code == 200
        other = requests.post(f"{PUBLIC}/checkin/scan", headers=h, json={"event_id": EB, "checkpoint_id": "x",
                                                                       "code": T_VIP})
        assert other.status_code == 403
        bad = requests.post(f"{PUBLIC}/checkin/login", json={"mode": "event", "event_code": KCODE, "pin": "0000"})
        assert bad.status_code == 401
        # kiosk tokens must not reach staff-only gate route
        assert requests.get(f"{PUBLIC}/gate/staff/events", headers=h).status_code == 403


# ---- Google: blocked / suspended users ----
def test_google_paths_deny_blocked_and_suspended():
    import routes_auth
    from fastapi import HTTPException
    from starlette.requests import Request

    cid = os.environ.get("GOOGLE_CLIENT_ID") or "x"
    emails = {s: f"test_i26_{s}_{SFX}@example.com" for s in ("blocked", "suspended", "active")}
    uids = {}
    for s, e in emails.items():
        uid = f"user_TEST_i26_{s}_{SFX}"
        uids[s] = uid
        DB.users.insert_one({"id": uid, "email": e, "role": "customer", "name": f"TEST {s}", "status": s,
                             "email_verified": True, "password_hash": None, "rewards_balance": 0})

    def idt(email):
        c = {"aud": cid, "iss": "https://accounts.google.com", "email": email, "name": "TEST"}
        return "h." + base64.urlsafe_b64encode(json.dumps(c).encode()).decode().rstrip("=") + ".s"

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
            return Resp({"id_token": idt(emails[data["code"]])})
        async def get(self, url, params=None, **k):
            return Resp({"aud": cid, "iss": "accounts.google.com", "email": emails[params["id_token"]]})

    def req():
        return Request({"type": "http", "method": "GET", "scheme": "http", "path": "/", "query_string": b"",
                        "headers": [(b"host", b"eventvexa.com"), (b"x-forwarded-proto", b"https")],
                        "server": ("eventvexa.com", 443), "client": ("127.0.0.1", 0)})

    nonces = []

    async def run():
        import core, email_service
        from motor.motor_asyncio import AsyncIOMotorClient
        fresh_db = AsyncIOMotorClient(os.environ["MONGO_URL"])[os.environ["DB_NAME"]]
        saved = (core.db, routes_auth.db, email_service.db)
        core.db = routes_auth.db = email_service.db = fresh_db
        orig = routes_auth.httpx.AsyncClient
        routes_auth.httpx.AsyncClient = Client
        out = {}
        try:
            for s in ("blocked", "suspended", "active"):
                try:
                    res = await routes_auth.google_auth(routes_auth.GoogleBody(
                        code=s, redirect_uri="https://eventvexa.com/x", role="customer"))
                    out[f"web_{s}"] = 200 if res.get("token") else "no-token"
                except HTTPException as e:
                    out[f"web_{s}"] = e.status_code
                try:
                    res = await routes_auth.google_id_token_login(routes_auth.GoogleIdTokenBody(id_token=s))
                    out[f"idt_{s}"] = 200 if res.get("token") else "no-token"
                except HTTPException as e:
                    out[f"idt_{s}"] = e.status_code
                st = await routes_auth.google_mobile_start(req(), role="customer")
                state = parse_qs(urlparse(st.headers["location"]).query)["state"][0]
                nonces.append(pyjwt.decode(state, options={"verify_signature": False})["nonce"])
                cb = await routes_auth.google_mobile_callback(req(), code=s, state=state)
                out[f"cb_{s}"] = cb.headers["location"]
            # user blocked between callback and exchange
            st = await routes_auth.google_mobile_start(req(), role="customer")
            state = parse_qs(urlparse(st.headers["location"]).query)["state"][0]
            nonces.append(pyjwt.decode(state, options={"verify_signature": False})["nonce"])
            cb = await routes_auth.google_mobile_callback(req(), code="active", state=state)
            code = parse_qs(urlparse(cb.headers["location"]).query)["code"][0]
            DB.users.update_one({"id": uids["active"]}, {"$set": {"status": "suspended"}})
            try:
                await routes_auth.google_mobile_exchange(routes_auth.MobileGoogleExchangeBody(code=code))
                out["exchange_after_suspend"] = 200
            except HTTPException as e:
                out["exchange_after_suspend"] = e.status_code
        finally:
            routes_auth.httpx.AsyncClient = orig
            core.db, routes_auth.db, email_service.db = saved
        return out

    try:
        out = asyncio.run(run())
        print("GOOGLE STATUS MATRIX:", out)
        for s in ("blocked", "suspended"):
            assert out[f"web_{s}"] == 403 and out[f"idt_{s}"] == 403
            assert out[f"cb_{s}"] == "eventra://oauth?error=google_sign_in_failed"
        assert out["web_active"] == 200 and out["idt_active"] == 200
        assert out["cb_active"].startswith("eventra://oauth?code=gex_")
        assert out["exchange_after_suspend"] == 403
        for s in ("blocked", "suspended"):
            u = DB.users.find_one({"id": uids[s]}, {"_id": 0})
            assert u["status"] == s and not u.get("google_linked")  # not modified when denied
    finally:
        ids = list(uids.values())
        DB.mobile_google_exchanges.delete_many({"user_id": {"$in": ids}})
        DB.mobile_google_states.delete_many({"nonce": {"$in": nonces}})
        DB.audit_logs.delete_many({"$or": [{"user_id": {"$in": ids}}, {"entity_id": {"$in": ids}}]})
        DB.users.delete_many({"id": {"$in": ids}})


def test_cancel_callback_public_is_failed():
    r = requests.get(f"{PUBLIC}/auth/google/mobile/start", allow_redirects=False)
    assert r.status_code == 307
    st = parse_qs(urlparse(r.headers["location"]).query)["state"][0]
    nonce = pyjwt.decode(st, options={"verify_signature": False})["nonce"]
    try:
        c = requests.get(f"{PUBLIC}/auth/google/mobile/callback", params={"state": st, "error": "access_denied"},
                         allow_redirects=False)
        assert c.status_code == 302 and c.headers["location"] == "eventra://oauth?error=google_sign_in_failed"
    finally:
        DB.mobile_google_states.delete_many({"nonce": nonce})
