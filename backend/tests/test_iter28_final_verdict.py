"""Iteration 28: final Android/gate verdict. OAuth state/exchange rules, suspended/blocked denial across
auth entry points (incl. OTP bypass paths), draft/unpublished scope on gate+legacy, concurrent idempotency.
No Google/SMS/email provider calls: OTP + exchange records are inserted directly. TEST_ fixtures deleted by id."""
import os
import sys
import time
import uuid
import hashlib
import concurrent.futures as cf
from datetime import datetime, timezone, timedelta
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
FAIL = "eventra://oauth?error=google_sign_in_failed"
CANCELLED = "eventra://oauth?error=cancelled"
EV_CB = "https://eventvexa.com/api/auth/google/mobile/callback"
NONCES, EXCH, USERS, OTPS = [], [], [], []


def _secret():
    import core
    return core.get_jwt_secret()


@pytest.fixture(scope="module", autouse=True)
def _cleanup():
    yield
    DB.mobile_google_states.delete_many({"nonce": {"$in": NONCES}})
    DB.mobile_google_exchanges.delete_many({"code": {"$in": EXCH}})
    DB.otps.delete_many({"id": {"$in": OTPS}})
    DB.audit_logs.delete_many({"entity_id": {"$in": USERS}})
    DB.rewards_transactions.delete_many({"user_id": {"$in": USERS}})
    DB.organizer_profiles.delete_many({"user_id": {"$in": USERS}})
    DB.users.delete_many({"id": {"$in": USERS}})


def _start(headers=None, base=LOCAL):
    r = requests.get(f"{base}/auth/google/mobile/start", allow_redirects=False, headers=headers or {})
    assert r.status_code == 307, r.text
    q = parse_qs(urlparse(r.headers["location"]).query)
    NONCES.append(pyjwt.decode(q["state"][0], options={"verify_signature": False})["nonce"])
    return q


def _cb(params):
    return requests.get(f"{PUBLIC}/auth/google/mobile/callback", params=params, allow_redirects=False)


def _user(status, mobile=None, pw=True, email_verified=True):
    import core
    uid = f"user_TEST_i28_{status}_{uuid.uuid4().hex[:8]}"
    email = f"test_i28_{status}_{uuid.uuid4().hex[:8]}@example.com"
    DB.users.insert_one({"id": uid, "email": email, "role": "customer", "name": "TEST I28", "status": status,
                         "password_hash": core.hash_password("TestPass123") if pw else None,
                         "email_verified": email_verified, "mobile": mobile, "mobile_verified": False,
                         "google_linked": False, "created_at": "2026-01-01", "updated_at": "SENTINEL"})
    USERS.append(uid)
    return uid, email


def _otp(identifier, purpose, code="123456"):
    oid = f"otp_TEST_i28_{uuid.uuid4().hex[:8]}"
    DB.otps.insert_one({"id": oid, "identifier": identifier, "purpose": purpose, "channel": "email",
                        "code_hash": hashlib.sha256(code.encode()).hexdigest(), "attempts": 0, "used": False,
                        "resend_count": 0, "created_at": datetime.now(timezone.utc).isoformat(),
                        "expires_ts": time.time() + 600, "last_sent_ts": time.time()})
    OTPS.append(oid)
    return code


def _exchange_record(uid, expires_in=120, used=False):
    code = f"gex_TEST_i28_{uuid.uuid4().hex}"
    DB.mobile_google_exchanges.insert_one({"id": f"gexr_TEST_{uuid.uuid4().hex[:8]}", "code": code, "user_id": uid,
                                           "used": used, "expires_ts": time.time() + expires_in,
                                           "expires_at": datetime.now(timezone.utc) + timedelta(seconds=expires_in),
                                           "created_at": "2026-01-01"})
    EXCH.append(code)
    return code


# ---- 1. OAuth state rules ----
class TestOAuthState:
    def test_exact_callback_trusted_host(self):
        q = _start({"Host": "eventvexa.com", "X-Forwarded-Proto": "https"})
        assert q["redirect_uri"] == [EV_CB]
        q2 = _start({"Host": "internal", "X-Forwarded-Host": "eventvexa.com", "X-Forwarded-Proto": "https"})
        assert q2["redirect_uri"] == [EV_CB]

    def test_unique_nonce_and_ttl_record(self):
        q1, q2 = _start(), _start()
        assert q1["state"] != q2["state"] and NONCES[-1] != NONCES[-2]
        rec = DB.mobile_google_states.find_one({"nonce": NONCES[-1]}, {"_id": 0})
        assert isinstance(rec["expires_at"], datetime) and rec["used"] is False
        assert 590 <= rec["expires_ts"] - time.time() <= 600

    @pytest.mark.parametrize("params", [{"code": "x"}, {"error": "access_denied"}, {},
                                        {"state": "garbage", "code": "x"}, {"state": "", "error": "x"},
                                        {"state": "a.b.c", "error": "access_denied"}])
    def test_invalid_state_400(self, params):
        r = _cb(params)
        assert r.status_code == 400, (params, r.status_code, r.headers.get("location"))
        assert "eventra://" not in (r.headers.get("location") or "")

    def test_forged_and_expired_400(self):
        forged = pyjwt.encode({"type": "google_mobile_oauth", "nonce": "gstate_x", "exp": time.time() + 600},
                              "wrong-key-wrong-key-wrong-key-0000", algorithm="HS256")
        assert _cb({"state": forged, "error": "access_denied"}).status_code == 400
        _start()
        exp = pyjwt.encode({"type": "google_mobile_oauth", "nonce": NONCES[-1], "exp": time.time() - 1}, _secret(),
                           algorithm="HS256")
        assert _cb({"state": exp, "error": "access_denied"}).status_code == 400
        # unexpired signed JWT whose nonce has no DB record (never issued)
        nodb = pyjwt.encode({"type": "google_mobile_oauth", "nonce": f"gstate_none_{SFX}", "exp": time.time() + 60},
                            _secret(), algorithm="HS256")
        assert _cb({"state": nodb, "error": "access_denied"}).status_code == 400

    def test_valid_cancel_deeplink_one_time(self):
        q = _start()
        r = _cb({"state": q["state"][0], "error": "access_denied"})
        assert r.status_code == 302 and r.headers["location"] == CANCELLED
        rec = DB.mobile_google_states.find_one({"nonce": NONCES[-1]})
        assert rec["used"] is True
        assert _cb({"state": q["state"][0], "error": "access_denied"}).status_code == 400
        assert _cb({"state": q["state"][0], "code": "x"}).status_code == 400

    def test_invalid_state_does_not_consume_valid(self):
        q = _start()
        assert _cb({"code": "x"}).status_code == 400
        assert DB.mobile_google_states.find_one({"nonce": NONCES[-1]})["used"] is False
        r = _cb({"state": q["state"][0]})
        assert r.status_code == 302 and r.headers["location"] == FAIL


# ---- 2/3. Exchange one-time, fresh JWT, status, no token at rest ----
class TestExchange:
    def test_active_exchange_fresh_jwt_once(self):
        uid, _ = _user("active")
        code = _exchange_record(uid)
        r = requests.post(f"{PUBLIC}/auth/google/mobile/exchange", json={"code": code})
        assert r.status_code == 200, r.text
        p = pyjwt.decode(r.json()["token"], _secret(), algorithms=["HS256"])
        assert p["sub"] == uid and p["type"] == "access"
        assert "password_hash" not in r.json()["user"] and "_id" not in r.json()["user"]
        rec = DB.mobile_google_exchanges.find_one({"code": code}, {"_id": 0})
        assert rec["used"] is True and "token" not in rec and "eyJ" not in str(rec)
        assert requests.post(f"{PUBLIC}/auth/google/mobile/exchange", json={"code": code}).status_code == 400
        me = requests.get(f"{PUBLIC}/auth/me", headers={"Authorization": f"Bearer {r.json()['token']}"})
        assert me.status_code == 200

    def test_expired_used_bogus_missing(self):
        uid, _ = _user("active")
        assert requests.post(f"{PUBLIC}/auth/google/mobile/exchange",
                             json={"code": _exchange_record(uid, expires_in=-5)}).status_code == 400
        assert requests.post(f"{PUBLIC}/auth/google/mobile/exchange",
                             json={"code": _exchange_record(uid, used=True)}).status_code == 400
        assert requests.post(f"{PUBLIC}/auth/google/mobile/exchange", json={"code": "gex_bogus"}).status_code == 400
        assert requests.post(f"{PUBLIC}/auth/google/mobile/exchange", json={"code": ""}).status_code == 400
        assert requests.post(f"{PUBLIC}/auth/google/mobile/exchange", json={}).status_code == 422

    @pytest.mark.parametrize("status", ["blocked", "suspended"])
    def test_denied_status_exchange(self, status):
        uid, _ = _user(status)
        r = requests.post(f"{PUBLIC}/auth/google/mobile/exchange", json={"code": _exchange_record(uid)})
        assert r.status_code == 403 and "token" not in r.text

    def test_ttl_indexes_and_no_token_at_rest(self):
        for coll in (DB.mobile_google_states, DB.mobile_google_exchanges):
            idx = {i["name"]: i for i in coll.list_indexes()}
            ttl = [i for i in idx.values() if i.get("expireAfterSeconds") is not None]
            assert any(list(i["key"].keys()) == ["expires_at"] and i["expireAfterSeconds"] == 0 for i in ttl), idx
            assert coll.count_documents({"expires_at": {"$not": {"$type": "date"}}}) == 0
        assert DB.mobile_google_exchanges.count_documents({"token": {"$exists": True}}) == 0
        assert DB.mobile_google_exchanges.count_documents({"jwt": {"$exists": True}}) == 0


# ---- 6. Suspension/blocked across entry points ----
class TestStatusDenial:
    @pytest.mark.parametrize("status", ["blocked", "suspended"])
    def test_password_and_me(self, status):
        import core
        uid, email = _user(status)
        r = requests.post(f"{PUBLIC}/auth/login", json={"email": email, "password": "TestPass123"})
        assert r.status_code == 403 and "token" not in r.text
        tok = core.create_token(uid, "customer", email)
        assert requests.get(f"{PUBLIC}/auth/me", headers={"Authorization": f"Bearer {tok}"}).status_code == 403

    @pytest.mark.parametrize("status", ["blocked", "suspended"])
    def test_email_otp_verify_cannot_reactivate(self, status):
        """A denied user holding a valid email_verify OTP must not be reactivated or get a token."""
        uid, email = _user(status, email_verified=False)
        code = _otp(email, "email_verify")
        r = requests.post(f"{PUBLIC}/auth/verify-email-otp", json={"email": email, "otp": code})
        after = DB.users.find_one({"id": uid})["status"]
        print(f"verify-email-otp {status}: http={r.status_code} status_after={after}")
        assert after == status, f"{status} user was changed to '{after}' via verify-email-otp"
        assert r.status_code == 403

    @pytest.mark.parametrize("status", ["blocked", "suspended"])
    def test_mobile_otp_verify_denied(self, status):
        mobile = f"+9199{uuid.uuid4().int % 10**8:08d}"
        uid, _ = _user(status, mobile=mobile)
        code = _otp(mobile, "mobile_login")
        r = requests.post(f"{PUBLIC}/auth/mobile/verify", json={"mobile": mobile, "otp": code})
        print(f"mobile/verify {status}: http={r.status_code}")
        assert r.status_code == 403 and "token" not in r.text


# ---- 4/5/7. Draft/unpublished scope + concurrency ----
EA, ED = f"evt_TEST_i28_a_{SFX}", f"evt_TEST_i28_d_{SFX}"
CPA, CPD = f"cp_TEST_i28_a_{SFX}", f"cp_TEST_i28_d_{SFX}"
OCC = f"occ_TEST_i28_{SFX}"
S1 = f"test-i28-s1-{SFX}@example.com"
TKT = {k: (f"tkt_TEST_i28_{k}_{SFX}", f"TEST-I28{k.upper()}-{SFX.upper()}") for k in ("a", "b", "c", "d")}
KCODE = f"TESTI28{SFX.upper()}"


@pytest.fixture(scope="module")
def g():
    r = requests.post(f"{PUBLIC}/auth/login", json={"email": "organizer@eventra.example", "password": "Organizer@123"})
    if r.status_code != 200:
        pytest.skip("organizer login failed")
    org = r.json()
    oh = {"Authorization": f"Bearer {org['token']}"}
    occ = {"id": OCC, "label": "QA", "date": "2030-01-01", "time": "18:00", "venue": "QA", "city": "X"}
    for eid, status, cp, kc in ((EA, "published", CPA, KCODE), (ED, "draft", CPD, KCODE + "D")):
        DB.events.insert_one({"id": eid, "organizer_id": org["user"]["id"], "title": f"TEST {eid}", "status": status,
                              "occurrences": [occ], "checkpoints": [{"id": cp, "name": "Main"}],
                              "checkin_pin": "2222", "checkin_code": kc})
    for k, (tid, code) in TKT.items():
        DB.tickets.insert_one({"id": tid, "code": code, "event_id": ED if k == "d" else EA, "occurrence_id": OCC,
                               "status": "valid", "category": "General", "holder_name": "TEST",
                               "checked_in": False, "scans": []})
    r = requests.post(f"{PUBLIC}/gate/staff", headers=oh, json={"name": "TEST I28", "email": S1, "pin": "4567",
                      "event_ids": [EA, ED], "checkpoint_ids": []})
    assert r.status_code == 200, r.text
    sid = r.json()["staff"]["id"]
    yield {"sid": sid}
    DB.checkers.delete_one({"id": sid})
    DB.audit_logs.delete_many({"entity_id": sid})
    DB.tickets.delete_many({"id": {"$in": [t[0] for t in TKT.values()]}})
    DB.events.delete_many({"id": {"$in": [EA, ED]}})


def _ck():
    r = requests.post(f"{PUBLIC}/checkin/login", json={"mode": "staff", "email": S1, "pin": "4567"})
    assert r.status_code == 200, r.text
    return {"Authorization": f"Bearer {r.json()['token']}"}


def _calls(h, eid, cp, code):
    return {
        "qr": requests.post(f"{PUBLIC}/gate/scan/qr", headers=h, json={"event_id": eid, "checkpoint_id": cp, "qr_payload": code}).status_code,
        "manual": requests.post(f"{PUBLIC}/gate/scan/manual", headers=h, json={"event_id": eid, "checkpoint_id": cp, "code": code}).status_code,
        "camera": requests.post(f"{PUBLIC}/gate/camera/test", headers=h, json={"event_id": eid, "checkpoint_id": cp}).status_code,
        "activity": requests.get(f"{PUBLIC}/gate/activity", params={"event_id": eid}, headers=h).status_code,
        "legacy_scan": requests.post(f"{PUBLIC}/checkin/scan", headers=h, json={"event_id": eid, "checkpoint_id": cp, "code": code}).status_code,
        "legacy_stats": requests.get(f"{PUBLIC}/checkin/stats", params={"event_id": eid}, headers=h).status_code,
    }


class TestDraftScope:
    def test_staff_draft_event_denied_everywhere(self, g):
        h = _ck()
        res = _calls(h, ED, CPD, TKT["d"][1])
        print("draft:", res)
        assert all(v in (403, 404) for v in res.values()), res
        assert DB.tickets.find_one({"id": TKT["d"][0]})["checked_in"] is False
        ctx = requests.get(f"{PUBLIC}/checkin/context", headers=h).json()
        assert [e["id"] for e in ctx["events"]] == [EA]
        ev = requests.get(f"{PUBLIC}/gate/staff/events", headers=h).json()["events"]
        assert [e["id"] for e in ev] == [EA]

    def test_kiosk_login_draft_denied(self, g):
        r = requests.post(f"{PUBLIC}/checkin/login", json={"mode": "event", "event_code": KCODE + "D", "pin": "2222"})
        assert r.status_code == 401

    def test_unpublish_after_token_denies_staff_and_kiosk(self, g):
        h = _ck()
        k = requests.post(f"{PUBLIC}/checkin/login", json={"mode": "event", "event_code": KCODE, "pin": "2222"})
        assert k.status_code == 200
        kh = {"Authorization": f"Bearer {k.json()['token']}"}
        DB.events.update_one({"id": EA}, {"$set": {"status": "draft"}})
        try:
            for name, hh in (("staff", h), ("kiosk", kh)):
                res = _calls(hh, EA, CPA, TKT["b"][1])
                print(f"unpublished {name}:", res)
                assert all(v in (403, 404) for v in res.values()), (name, res)
                ctx = requests.get(f"{PUBLIC}/checkin/context", headers=hh).json()
                assert EA not in [e["id"] for e in ctx["events"]]
            assert DB.tickets.find_one({"id": TKT["b"][0]})["checked_in"] is False
        finally:
            DB.events.update_one({"id": EA}, {"$set": {"status": "published"}})

    def test_staff_events_safe_fields(self, g):
        r = requests.get(f"{PUBLIC}/gate/staff/events", headers=_ck())
        txt = r.text
        assert r.status_code == 200 and "2222" not in txt and KCODE not in txt and "organizer_id" not in txt

    def test_concurrent_idempotency_gate_and_legacy(self, g):
        h = _ck()
        code = TKT["c"][1]

        def hit(i):
            if i % 2:
                return requests.post(f"{PUBLIC}/gate/scan/qr", headers=h,
                                     json={"event_id": EA, "checkpoint_id": CPA, "qr_payload": code}).json()
            return requests.post(f"{PUBLIC}/checkin/scan", headers=h,
                                 json={"event_id": EA, "checkpoint_id": CPA, "code": code}).json()
        with cf.ThreadPoolExecutor(8) as ex:
            out = list(ex.map(hit, range(8)))
        st = [o.get("status") for o in out]
        assert st.count("checked_in") == 1 and st.count("already_checked_in") == 7, st
        assert len(DB.tickets.find_one({"id": TKT["c"][0]})["scans"]) == 1


def test_no_leftovers_precheck():
    # sanity: nothing from older iterations remains
    assert DB.checkers.count_documents({"email": {"$regex": "^test-i2[4-7]"}}) == 0
    assert DB.events.count_documents({"id": {"$regex": "^evt_TEST_i2[4-7]"}}) == 0
