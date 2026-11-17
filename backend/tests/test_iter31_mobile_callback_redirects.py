"""Iteration 31: GET /api/auth/google/mobile/callback redirects (code / cancelled / generic failure),
60s single-use exchange, existing-email account linking, web + native Google compatibility.
Google provider is MOCKED in-process (routes_auth.httpx replaced); no real Google / email calls.
TEST_ fixtures are tracked and deleted by id."""
import base64
import json
import os
import sys
import time
import types
import uuid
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
DB = MongoClient(os.environ["MONGO_URL"])[os.environ["DB_NAME"]]
CLIENT_ID = os.environ["GOOGLE_CLIENT_ID"]
FAIL = "eventra://oauth?error=google_sign_in_failed"
CANCELLED = "eventra://oauth?error=cancelled"
USERS, NONCES, EXCH, EMAILS = [], [], [], []

import routes_auth  # noqa: E402
import core  # noqa: E402
from fastapi import FastAPI  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

# ---- Mock Google provider ----
PROVIDER = {"mode": "ok", "claims": {}}


class _Resp:
    def __init__(self, status, payload):
        self.status_code, self._p = status, payload

    def raise_for_status(self):
        if self.status_code >= 400:
            raise RuntimeError(f"HTTP {self.status_code}")

    def json(self):
        if self._p is _BAD_JSON:
            raise ValueError("not json")
        return self._p


_BAD_JSON = object()


def _id_token(claims):
    enc = lambda d: base64.urlsafe_b64encode(json.dumps(d).encode()).decode().rstrip("=")
    return f"{enc({'alg': 'RS256'})}.{enc(claims)}.sig"


class _FakeAsyncClient:
    def __init__(self, *a, **k):
        pass

    async def __aenter__(self):
        return self

    async def __aexit__(self, *a):
        return False

    def _resp(self, kind):
        m = PROVIDER["mode"]
        if m == "http_error":
            return _Resp(400, {"error": "invalid_grant"})
        if m == "network":
            raise ConnectionError("network down")
        if m == "bad_json":
            return _Resp(200, _BAD_JSON)
        if kind == "token":
            return _Resp(200, {"id_token": _id_token(PROVIDER["claims"])})
        return _Resp(200, PROVIDER["claims"])

    async def post(self, url, data=None, **k):
        assert url == routes_auth.GOOGLE_TOKEN_URL
        return self._resp("token")

    async def get(self, url, params=None, **k):
        assert url == routes_auth.GOOGLE_TOKENINFO_URL
        return self._resp("tokeninfo")


async def _no_email(*a, **k):
    raise AssertionError("email must not be sent in tests")


@pytest.fixture(scope="module")
def client():
    from motor.motor_asyncio import AsyncIOMotorClient
    orig_httpx, orig_email = routes_auth.httpx, routes_auth.send_generic_email
    orig_db = (routes_auth.db, core.db)
    # fresh motor client so this suite is isolated from other suites' (closed) event loops
    routes_auth.db = core.db = AsyncIOMotorClient(os.environ["MONGO_URL"])[os.environ["DB_NAME"]]
    routes_auth.httpx = types.SimpleNamespace(AsyncClient=_FakeAsyncClient)
    routes_auth.send_generic_email = _no_email
    app = FastAPI()
    app.include_router(routes_auth.router, prefix="/api")
    with TestClient(app) as c:
        yield c
    routes_auth.httpx, routes_auth.send_generic_email = orig_httpx, orig_email
    routes_auth.db, core.db = orig_db
    DB.mobile_google_states.delete_many({"nonce": {"$in": NONCES}})
    DB.mobile_google_exchanges.delete_many({"code": {"$in": EXCH}})
    ids = USERS + [u["id"] for u in DB.users.find({"email": {"$in": EMAILS}}, {"id": 1})]
    DB.audit_logs.delete_many({"entity_id": {"$in": ids}})
    DB.rewards_transactions.delete_many({"user_id": {"$in": ids}})
    DB.organizer_profiles.delete_many({"user_id": {"$in": ids}})
    DB.users.delete_many({"id": {"$in": ids}})


def _claims(email, aud=CLIENT_ID, iss="https://accounts.google.com", name="TEST Google"):
    EMAILS.append(email.lower())
    return {"email": email, "aud": aud, "iss": iss, "name": name, "picture": "https://x/p.png"}


def _email(tag):
    return f"test_i31_{tag}_{uuid.uuid4().hex[:8]}@example.com"


def _start(client, role=None):
    r = client.get("/api/auth/google/mobile/start", params={"role": role} if role else None,
                   follow_redirects=False)
    assert r.status_code == 307, r.text
    state = parse_qs(urlparse(r.headers["location"]).query)["state"][0]
    NONCES.append(pyjwt.decode(state, options={"verify_signature": False})["nonce"])
    return state


def _cb(client, **params):
    return client.get("/api/auth/google/mobile/callback", params=params, follow_redirects=False)


def _existing(status="active", role="customer", email=None):
    uid = f"user_TEST_i31_{uuid.uuid4().hex[:8]}"
    email = email or _email(status)
    DB.users.insert_one({"id": uid, "email": email, "role": role, "name": "TEST I31", "first_name": "TEST",
                         "last_name": "I31", "status": status, "password_hash": core.hash_password("TestPass123"),
                         "email_verified": status == "active", "mobile": None, "mobile_verified": False,
                         "google_linked": False, "rewards_balance": 0, "created_at": "2026-01-01",
                         "updated_at": "2026-01-01"})
    USERS.append(uid)
    return uid, email


def _success(client, claims, role=None):
    PROVIDER.update(mode="ok", claims=claims)
    r = _cb(client, state=_start(client, role), code="mock_auth_code")
    assert r.status_code == 302, r.text
    loc = r.headers["location"]
    assert loc.startswith("eventra://oauth?code=gex_"), loc
    code = parse_qs(urlparse(loc).query)["code"][0]
    EXCH.append(code)
    return code


# 1. constants + record shape
class TestTTLAndRecord:
    def test_constants(self):
        assert routes_auth.GOOGLE_MOBILE_EXCHANGE_TTL_SECONDS == 60
        assert routes_auth.GOOGLE_MOBILE_STATE_TTL_SECONDS == 600

    def test_success_redirect_and_record(self, client):
        t0 = time.time()
        code = _success(client, _claims(_email("new")))
        rec = DB.mobile_google_exchanges.find_one({"code": code}, {"_id": 0})
        assert rec and rec["used"] is False
        assert 58 <= rec["expires_ts"] - t0 <= 62
        assert isinstance(rec["expires_at"], datetime)
        exp_at = rec["expires_at"].replace(tzinfo=timezone.utc).timestamp()
        assert abs(exp_at - rec["expires_ts"]) < 2
        assert set(rec.keys()) <= {"id", "code", "user_id", "used", "expires_ts", "expires_at", "created_at"}
        assert "eyJ" not in str(rec)

    def test_success_is_redirect_not_json(self, client):
        PROVIDER.update(mode="ok", claims=_claims(_email("nojson")))
        r = _cb(client, state=_start(client), code="mock_code")
        assert r.status_code == 302 and not r.text.strip().startswith("{")
        q = parse_qs(urlparse(r.headers["location"]).query)
        assert list(q.keys()) == ["code"]
        EXCH.append(q["code"][0])


# 2/3/4. cancellation + safe failure redirects
class TestRedirects:
    @pytest.mark.parametrize("err", ["access_denied"])
    def test_cancel_exact_and_state_consumed_once(self, client, err):
        state = _start(client)
        r = _cb(client, state=state, error=err)
        assert r.status_code == 302 and r.headers["location"] == CANCELLED
        assert DB.mobile_google_states.find_one({"nonce": NONCES[-1]})["used"] is True
        assert _cb(client, state=state, error=err).status_code == 400
        assert _cb(client, state=state, code="x").status_code == 400

    def test_cancel_with_code_still_cancelled(self, client):
        r = _cb(client, state=_start(client), error="access_denied", code="x")
        assert r.headers["location"] == CANCELLED

    @pytest.mark.parametrize("err", ["server_error", "temporarily_unavailable", "<script>alert(1)</script>"])
    def test_other_provider_errors_generic(self, client, err):
        r = _cb(client, state=_start(client), error=err)
        assert r.status_code == 302 and r.headers["location"] == FAIL

    def test_missing_code_generic(self, client):
        r = _cb(client, state=_start(client))
        assert r.status_code == 302 and r.headers["location"] == FAIL

    @pytest.mark.parametrize("mode", ["http_error", "network", "bad_json"])
    def test_token_failures_generic(self, client, mode):
        PROVIDER.update(mode=mode, claims={})
        n = DB.mobile_google_exchanges.count_documents({})
        r = _cb(client, state=_start(client), code="mock_code")
        assert r.status_code == 302 and r.headers["location"] == FAIL
        assert DB.mobile_google_exchanges.count_documents({}) == n

    @pytest.mark.parametrize("bad", ["aud", "iss", "email"])
    def test_claim_failures_generic(self, client, bad):
        c = _claims(_email("bad"))
        if bad == "aud":
            c["aud"] = "someone-else.apps.googleusercontent.com"
        elif bad == "iss":
            c["iss"] = "https://evil.example.com"
        else:
            c.pop("email")
        PROVIDER.update(mode="ok", claims=c)
        r = _cb(client, state=_start(client), code="mock_code")
        assert r.status_code == 302 and r.headers["location"] == FAIL

    def test_invalid_state_stays_400(self, client):
        assert _cb(client, code="x").status_code == 400
        assert _cb(client, state="garbage", error="access_denied").status_code == 400
        forged = pyjwt.encode({"type": "google_mobile_oauth", "nonce": "gstate_forged", "exp": time.time() + 60},
                              "wrong-secret", algorithm="HS256")
        assert _cb(client, state=forged, code="x").status_code == 400


# 5. exchange single use / expiry
class TestExchange:
    def test_exchange_once_and_jwt(self, client):
        email = _email("ex")
        code = _success(client, _claims(email))
        r = client.post("/api/auth/google/mobile/exchange", json={"code": code})
        assert r.status_code == 200, r.text
        uid = DB.users.find_one({"email": email})["id"]
        assert pyjwt.decode(r.json()["token"], core.get_jwt_secret(), algorithms=["HS256"])["sub"] == uid
        assert client.post("/api/auth/google/mobile/exchange", json={"code": code}).status_code == 400

    def test_expired_rejected(self, client):
        code = _success(client, _claims(_email("exp")))
        DB.mobile_google_exchanges.update_one({"code": code}, {"$set": {"expires_ts": time.time() - 1}})
        assert client.post("/api/auth/google/mobile/exchange", json={"code": code}).status_code == 400

    def test_concurrent_single_use_live(self):
        uid, _ = _existing()
        code = f"gex_TEST_i31_{uuid.uuid4().hex}"
        DB.mobile_google_exchanges.insert_one({"id": f"gexr_TEST_{uuid.uuid4().hex[:8]}", "code": code,
                                               "user_id": uid, "used": False, "expires_ts": time.time() + 60,
                                               "expires_at": datetime.now(timezone.utc) + timedelta(seconds=60),
                                               "created_at": "2026-01-01"})
        EXCH.append(code)
        with cf.ThreadPoolExecutor(8) as ex:
            codes = list(ex.map(lambda _: requests.post(f"{PUBLIC}/auth/google/mobile/exchange",
                                                        json={"code": code}).status_code, range(8)))
        assert codes.count(200) == 1 and codes.count(400) == 7, codes


# 6. existing account linking
class TestLinking:
    def test_existing_active_reused(self, client):
        uid, email = _existing(role="organizer")
        before = DB.users.find_one({"id": uid})
        code = _success(client, _claims(email.upper()), role="customer")
        assert DB.mobile_google_exchanges.find_one({"code": code})["user_id"] == uid
        assert DB.users.count_documents({"email": email}) == 1
        assert DB.users.count_documents({"email": email.upper()}) == 0
        u = DB.users.find_one({"id": uid})
        assert u["google_linked"] is True and u["role"] == "organizer"
        assert u["password_hash"] == before["password_hash"]
        r = client.post("/api/auth/google/mobile/exchange", json={"code": code})
        assert r.status_code == 200 and r.json()["user"]["id"] == uid

    def test_second_login_no_duplicate(self, client):
        email = _email("twice")
        c1 = _success(client, _claims(email))
        c2 = _success(client, _claims(email))
        ex = DB.mobile_google_exchanges
        assert ex.find_one({"code": c1})["user_id"] == ex.find_one({"code": c2})["user_id"]
        assert DB.users.count_documents({"email": email}) == 1

    @pytest.mark.parametrize("status", ["blocked", "suspended"])
    def test_blocked_suspended_denied(self, client, status):
        uid, email = _existing(status=status)
        PROVIDER.update(mode="ok", claims=_claims(email))
        n = DB.mobile_google_exchanges.count_documents({"user_id": uid})
        r = _cb(client, state=_start(client), code="mock_code")
        assert r.status_code == 302 and r.headers["location"] == FAIL
        assert DB.mobile_google_exchanges.count_documents({"user_id": uid}) == n
        assert DB.users.count_documents({"email": email}) == 1
        assert DB.users.find_one({"id": uid})["status"] == status


# 7. web + native compatibility (mocked provider)
class TestCompat:
    def test_web_post_google(self, client):
        email = _email("web")
        PROVIDER.update(mode="ok", claims=_claims(email))
        r = client.post("/api/auth/google", json={"code": "c", "redirect_uri": "https://x/cb"})
        assert r.status_code == 200 and r.json()["user"]["email"] == email and r.json()["token"]
        assert client.post("/api/auth/google", json={}).status_code == 400
        PROVIDER.update(mode="http_error")
        assert client.post("/api/auth/google", json={"code": "c", "redirect_uri": "https://x/cb"}).status_code == 401

    def test_native_id_token(self, client):
        uid, email = _existing()
        PROVIDER.update(mode="ok", claims=_claims(email, aud=os.environ.get("GOOGLE_ANDROID_CLIENT_ID", CLIENT_ID)))
        r = client.post("/api/auth/google/id-token", json={"id_token": "tok"})
        assert r.status_code == 200 and r.json()["user"]["id"] == uid
        assert DB.users.count_documents({"email": email}) == 1
        PROVIDER.update(mode="ok", claims=_claims(email, aud="other"))
        assert client.post("/api/auth/google/id-token", json={"id_token": "tok"}).status_code == 401

    def test_live_public_redirects(self):
        r = requests.get(f"{PUBLIC}/auth/google/mobile/start", allow_redirects=False)
        assert r.status_code == 307
        state = parse_qs(urlparse(r.headers["location"]).query)["state"][0]
        NONCES.append(pyjwt.decode(state, options={"verify_signature": False})["nonce"])
        r = requests.get(f"{PUBLIC}/auth/google/mobile/callback", params={"state": state, "error": "access_denied"},
                         allow_redirects=False)
        assert r.status_code == 302 and r.headers["location"] == CANCELLED
