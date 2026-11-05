"""Iteration 29: blocked/suspended login guard across ALL auth entry points (password, me, Google code,
Google id-token, email_verify resend, verify-email-otp, mobile/request, mobile/verify) + pending email OTP
single activation + already-verified rejection. No Google/SMS/email provider calls: providers are mocked
in-process or never reached (guard is before send). TEST_ fixtures deleted by id."""
import asyncio
import base64
import hashlib
import json
import os
import sys
import time
import uuid
from datetime import datetime, timezone
from pathlib import Path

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
EV_CB = "https://eventvexa.com/api/auth/google/mobile/callback"
OWNER = "jaineel014@gmail.com"
USERS, OTP_IDENTS = [], []
DENIED = ["blocked", "suspended"]


@pytest.fixture(scope="module", autouse=True)
def _cleanup():
    owner_before = DB.users.find_one({"email": OWNER}, {"_id": 0})
    yield
    DB.otps.delete_many({"identifier": {"$in": OTP_IDENTS}})
    DB.audit_logs.delete_many({"entity_id": {"$in": USERS}})
    DB.rewards_transactions.delete_many({"user_id": {"$in": USERS}})
    DB.organizer_profiles.delete_many({"user_id": {"$in": USERS}})
    DB.users.delete_many({"id": {"$in": USERS}})
    assert DB.users.find_one({"email": OWNER}, {"_id": 0}) == owner_before


def _user(status, role="customer", email_verified=True, mobile=None):
    import core
    tag = uuid.uuid4().hex[:8]
    uid = f"user_TEST_i29_{status}_{tag}"
    email = f"test_i29_{status}_{tag}@example.com"
    mobile = mobile or f"+9198{uuid.uuid4().int % 10**8:08d}"
    DB.users.insert_one({"id": uid, "email": email, "role": role, "name": "TEST I29", "status": status,
                         "password_hash": core.hash_password("TestPass123"), "email_verified": email_verified,
                         "mobile": mobile, "mobile_verified": False, "google_linked": False, "rewards_balance": 0,
                         "created_at": "2026-01-01", "updated_at": "SENTINEL"})
    USERS.append(uid)
    OTP_IDENTS.extend([email, mobile])
    return uid, email, mobile


def _otp(identifier, purpose, code="123456"):
    DB.otps.insert_one({"id": f"otp_TEST_i29_{uuid.uuid4().hex[:8]}", "identifier": identifier, "purpose": purpose,
                        "channel": "email", "code_hash": hashlib.sha256(code.encode()).hexdigest(), "attempts": 0,
                        "used": False, "resend_count": 0, "created_at": datetime.now(timezone.utc).isoformat(),
                        "expires_ts": time.time() + 600, "last_sent_ts": 0})
    return code


def _unchanged(uid, status):
    u = DB.users.find_one({"id": uid}, {"_id": 0})
    assert u["status"] == status and u["updated_at"] == "SENTINEL" and u.get("google_linked") is False, u
    assert u.get("rewards_balance", 0) == 0
    assert DB.rewards_transactions.count_documents({"user_id": uid}) == 0
    assert DB.audit_logs.count_documents({"entity_id": uid}) == 0
    return u


# ---- 1. Denied statuses over the public URL ----
class TestDeniedHttp:
    @pytest.mark.parametrize("status", DENIED)
    @pytest.mark.parametrize("verified", [False, True])
    def test_resend_email_verify_denied_no_otp(self, status, verified):
        uid, email, _ = _user(status, email_verified=verified)
        r = requests.post(f"{PUBLIC}/auth/resend-otp", json={"email": email, "purpose": "email_verify"})
        assert r.status_code == 403, r.text
        assert DB.otps.count_documents({"identifier": email}) == 0
        _unchanged(uid, status)

    @pytest.mark.parametrize("status", DENIED)
    @pytest.mark.parametrize("verified", [False, True])
    def test_verify_email_otp_denied_otp_not_consumed(self, status, verified):
        uid, email, _ = _user(status, email_verified=verified)
        code = _otp(email, "email_verify")
        r = requests.post(f"{PUBLIC}/auth/verify-email-otp", json={"email": email, "otp": code})
        assert r.status_code == 403 and "token" not in r.text, r.text
        assert DB.otps.find_one({"identifier": email})["used"] is False
        u = _unchanged(uid, status)
        assert u["email_verified"] is verified

    @pytest.mark.parametrize("status", DENIED)
    def test_mobile_request_denied_no_sms(self, status):
        uid, _, mobile = _user(status)
        r = requests.post(f"{PUBLIC}/auth/mobile/request", json={"mobile": mobile})
        assert r.status_code == 403, r.text
        assert DB.otps.count_documents({"identifier": mobile}) == 0
        _unchanged(uid, status)

    @pytest.mark.parametrize("status", DENIED)
    def test_mobile_verify_denied_no_token(self, status):
        uid, _, mobile = _user(status)
        code = _otp(mobile, "mobile_login")
        r = requests.post(f"{PUBLIC}/auth/mobile/verify", json={"mobile": mobile, "otp": code})
        assert r.status_code == 403 and "token" not in r.text, r.text
        assert DB.otps.find_one({"identifier": mobile})["used"] is False
        assert _unchanged(uid, status)["mobile_verified"] is False

    @pytest.mark.parametrize("status", DENIED)
    def test_password_login_and_me_denied(self, status):
        import core
        uid, email, _ = _user(status)
        r = requests.post(f"{PUBLIC}/auth/login", json={"email": email, "password": "TestPass123"})
        assert r.status_code == 403 and "token" not in r.text
        tok = core.create_token(uid, "customer", email)
        assert requests.get(f"{PUBLIC}/auth/me", headers={"Authorization": f"Bearer {tok}"}).status_code == 403
        _unchanged(uid, status)


# ---- 2. Already-verified users cannot use email_verify again ----
class TestAlreadyVerified:
    def test_active_verified_resend_and_verify_400(self):
        uid, email, _ = _user("active", email_verified=True)
        r = requests.post(f"{PUBLIC}/auth/resend-otp", json={"email": email, "purpose": "email_verify"})
        assert r.status_code == 400, r.text
        assert DB.otps.count_documents({"identifier": email}) == 0
        code = _otp(email, "email_verify")
        r = requests.post(f"{PUBLIC}/auth/verify-email-otp", json={"email": email, "otp": code})
        assert r.status_code == 400 and "token" not in r.text
        assert DB.otps.find_one({"identifier": email})["used"] is False
        _unchanged(uid, "active")

    def test_pending_but_flag_verified_rejected(self):
        uid, email, _ = _user("pending_verification", email_verified=True)
        code = _otp(email, "email_verify")
        r = requests.post(f"{PUBLIC}/auth/verify-email-otp", json={"email": email, "otp": code})
        assert r.status_code == 400
        _unchanged(uid, "pending_verification")


# ---- 3. In-process: pending verifies once; Google code/id-token denied; concurrency ----
def _idt(claims):
    return "h." + base64.urlsafe_b64encode(json.dumps(claims).encode()).decode().rstrip("=") + ".s"


def _run_inprocess(coro_fn):
    import core
    import email_service
    import routes_auth
    from motor.motor_asyncio import AsyncIOMotorClient
    sent = []

    async def fake_generic(to, name, heading, lines, kind="notification"):
        sent.append(("generic", to, heading))
        return True

    async def fake_otp(to, name, code, purpose):
        sent.append(("otp", to, purpose))
        return True

    async def wrapper():
        fresh = AsyncIOMotorClient(os.environ["MONGO_URL"])[os.environ["DB_NAME"]]
        saved = (core.db, routes_auth.db, email_service.db, routes_auth.send_generic_email,
                 routes_auth.send_otp_email, routes_auth.httpx.AsyncClient)
        core.db = routes_auth.db = email_service.db = fresh
        routes_auth.send_generic_email, routes_auth.send_otp_email = fake_generic, fake_otp
        try:
            return await coro_fn(routes_auth)
        finally:
            (core.db, routes_auth.db, email_service.db, routes_auth.send_generic_email,
             routes_auth.send_otp_email, routes_auth.httpx.AsyncClient) = saved

    return asyncio.run(wrapper()), sent


async def _status(coro):
    from fastapi import HTTPException
    try:
        return 200, await coro
    except HTTPException as e:
        return e.status_code, None


class TestInProcess:
    @pytest.mark.parametrize("role", ["customer", "organizer"])
    def test_pending_resend_verify_once(self, role):
        uid, email, _ = _user("pending_verification", role=role, email_verified=False)

        async def flow(ra):
            out = {}
            out["resend"] = await _status(ra.resend_otp(ra.ResendBody(email=email, purpose="email_verify")))
            # replace sent OTP with a known one (latest unused wins)
            code = _otp(email, "email_verify", "654321")
            out["v1"] = await _status(ra.verify_email_otp(ra.OTPVerifyBody(email=email, otp=code)))
            _otp(email, "email_verify", "111222")
            out["v2"] = await _status(ra.verify_email_otp(ra.OTPVerifyBody(email=email, otp="111222")))
            out["resend2"] = await _status(ra.resend_otp(ra.ResendBody(email=email, purpose="email_verify")))
            return out

        out, sent = _run_inprocess(flow)
        assert out["resend"][0] == 200, out
        assert out["v1"][0] == 200 and out["v1"][1]["token"] and out["v1"][1]["user"]["status"] == "active"
        assert out["v2"][0] == 400 and out["resend2"][0] == 400, out
        u = DB.users.find_one({"id": uid})
        assert u["status"] == "active" and u["email_verified"] is True
        n_rewards = DB.rewards_transactions.count_documents({"user_id": uid})
        welcome = [s for s in sent if s[0] == "generic"]
        assert len(welcome) == 1, sent
        if role == "customer":
            assert n_rewards == 1 and u["rewards_balance"] == 100
        else:
            assert n_rewards == 0 and DB.organizer_profiles.count_documents({"user_id": uid}) == 1

    def test_concurrent_pending_verify_single_activation(self):
        """Race probe: N parallel verify calls with the same valid OTP must activate/reward once."""
        uid, email, _ = _user("pending_verification", email_verified=False)
        code = _otp(email, "email_verify", "777888")

        async def flow(ra):
            return await asyncio.gather(*[_status(ra.verify_email_otp(ra.OTPVerifyBody(email=email, otp=code)))
                                          for _ in range(8)])

        out, sent = _run_inprocess(flow)
        oks = [s for s, _ in out if s == 200]
        rewards = DB.rewards_transactions.count_documents({"user_id": uid})
        welcome = len([s for s in sent if s[0] == "generic"])
        print(f"concurrent verify: 200s={len(oks)} statuses={[s for s, _ in out]} rewards={rewards} welcome={welcome}")
        assert len(oks) == 1 and rewards == 1 and welcome == 1, (out, rewards, welcome)

    def test_google_code_and_idtoken_denied_no_side_effects(self):
        cid = os.environ.get("GOOGLE_CLIENT_ID") or "x"
        fx = {s: _user(s, email_verified=False) for s in DENIED}

        class Resp:
            def __init__(self, p): self.p = p
            def raise_for_status(self): pass
            def json(self): return self.p

        class Client:
            def __init__(self, *a, **k): pass
            async def __aenter__(self): return self
            async def __aexit__(self, *a): return False
            async def post(self, url, data=None, **k):
                assert url == "https://oauth2.googleapis.com/token" and data["redirect_uri"] == EV_CB
                return Resp({"id_token": _idt({"aud": cid, "iss": "https://accounts.google.com",
                                                "email": fx[data["code"]][1]})})
            async def get(self, url, params=None, **k):
                return Resp({"aud": cid, "iss": "https://accounts.google.com", "email": fx[params["id_token"]][1]})

        async def flow(ra):
            ra.httpx.AsyncClient = Client
            out = {}
            for s in DENIED:
                out[f"code_{s}"] = (await _status(ra.google_auth(ra.GoogleBody(code=s, redirect_uri=EV_CB))))[0]
                out[f"post_idt_{s}"] = (await _status(ra.google_auth(ra.GoogleBody(id_token=s))))[0]
                out[f"idt_{s}"] = (await _status(ra.google_id_token_login(ra.GoogleIdTokenBody(id_token=s))))[0]
            return out

        if not os.environ.get("GOOGLE_CLIENT_ID") or not os.environ.get("GOOGLE_CLIENT_SECRET"):
            pytest.skip("Google not configured")
        out, sent = _run_inprocess(flow)
        assert all(v == 403 for v in out.values()), out
        assert sent == []
        for s in DENIED:
            u = _unchanged(fx[s][0], s)
            assert u["email_verified"] is False
