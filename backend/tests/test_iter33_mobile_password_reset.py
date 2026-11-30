# Iter33: Mobile OTP password reset (request + reset), generic responses, OTP hash storage, login after reset
import asyncio
import hashlib
import os
import subprocess
import sys
import uuid
from pathlib import Path

import pytest
import requests
from dotenv import load_dotenv
from fastapi import HTTPException

ROOT = Path(__file__).resolve().parents[1]
load_dotenv(ROOT / ".env")
load_dotenv(ROOT.parent / "frontend" / ".env")
sys.path.insert(0, str(ROOT))

import routes_auth  # noqa: E402
from core import db, gen_id, now_iso, now  # noqa: E402

BASE_URL = os.environ.get("REACT_APP_BACKEND_URL").rstrip("/")
LOOP = asyncio.new_event_loop()
asyncio.set_event_loop(LOOP)
GENERIC = {"message": "If an eligible account exists, a reset code has been sent."}
INVALID = "Invalid or expired reset code."


def run(coro):
    return LOOP.run_until_complete(coro)


def suf():
    return f"{uuid.uuid4().int % 100000000:08d}"


def h(code):
    return hashlib.sha256(code.encode()).hexdigest()


@pytest.fixture
def ctx():
    calls = {"sms": [], "email": []}
    orig = (routes_auth.send_sms_otp, routes_auth.send_otp_email)
    state = {"sms_ok": True}

    async def s(mobile, code):
        calls["sms"].append((mobile, code))
        return state["sms_ok"]

    async def e(to, name, code, purpose):
        calls["email"].append((to, purpose, code))
        return "id"

    routes_auth.send_sms_otp, routes_auth.send_otp_email = s, e
    track = {"ids": [], "idents": [], "emails": []}
    yield calls, state, track
    routes_auth.send_sms_otp, routes_auth.send_otp_email = orig
    run(db.users.delete_many({"id": {"$in": track["ids"]}}))
    run(db.otps.delete_many({"identifier": {"$in": track["idents"]}}))
    for em in track["emails"]:
        run(db.login_attempts.delete_many({"identifier": {"$regex": f":{em}$"}}))
    run(db.audit_logs.delete_many({"user_id": {"$in": track["ids"]}})) if hasattr(db, "audit_logs") else None


def mk_user(track, **kw):
    uid = gen_id("user_")
    track["ids"].append(uid)
    email = kw.pop("email", f"test_iter33-{uuid.uuid4().hex[:8]}@example.com")
    track["emails"].append(email)
    doc = {"id": uid, "email": email, "name": "TEST_iter33", "role": "customer", "status": "active",
           "email_verified": True, "password_hash": None, "mobile_verified": True,
           "created_at": now_iso(), "updated_at": now_iso(), **kw}
    if doc.get("mobile"):
        track["idents"].append(doc["mobile"])
    run(db.users.insert_one(dict(doc)))
    doc.pop("_id", None)
    return doc


def insert_otp(mobile, code, expires_in=600):
    run(db.otps.insert_one({
        "id": gen_id(), "identifier": mobile, "purpose": "mobile_password_reset", "channel": "sms",
        "code_hash": h(code), "attempts": 0, "used": False, "resend_count": 0, "created_at": now_iso(),
        "expires_ts": now().timestamp() + expires_in, "last_sent_ts": now().timestamp()}))


# ---- Request endpoint (in-process, SMS mocked) ----
def test_request_verified_sends_sms_stores_hash_only(ctx):
    calls, state, track = ctx
    m = f"+9181{suf()}"
    mk_user(track, mobile=m)
    r = run(routes_auth.mobile_password_reset_request(routes_auth.MobilePasswordResetRequestBody(mobile=m)))
    assert r == GENERIC
    assert len(calls["sms"]) == 1 and calls["sms"][0][0] == m
    code = calls["sms"][0][1]
    assert code not in str(r)
    doc = run(db.otps.find_one({"identifier": m, "purpose": "mobile_password_reset"}, {"_id": 0}))
    assert doc["code_hash"] == h(code)
    assert "code" not in doc and code not in str(doc)


@pytest.mark.parametrize("kind", ["unknown", "unverified", "blocked", "suspended"])
def test_request_ineligible_generic_no_sms(ctx, kind):
    calls, state, track = ctx
    m = f"+9182{suf()}"
    track["idents"].append(m)
    if kind == "unverified":
        mk_user(track, mobile=m, mobile_verified=False)
    elif kind in ("blocked", "suspended"):
        mk_user(track, mobile=m, status=kind)
    r = run(routes_auth.mobile_password_reset_request(routes_auth.MobilePasswordResetRequestBody(mobile=m)))
    assert r == GENERIC
    assert calls["sms"] == []
    assert run(db.otps.find_one({"identifier": m, "purpose": "mobile_password_reset"})) is None


def test_request_cooldown_generic_no_second_sms(ctx):
    calls, state, track = ctx
    m = f"+9183{suf()}"
    mk_user(track, mobile=m)
    run(routes_auth.mobile_password_reset_request(routes_auth.MobilePasswordResetRequestBody(mobile=m)))
    r2 = run(routes_auth.mobile_password_reset_request(routes_auth.MobilePasswordResetRequestBody(mobile=m)))
    assert r2 == GENERIC and len(calls["sms"]) == 1


def test_request_sms_failure_status(ctx):
    """Records whether delivery failure leaks account existence (502 vs generic)."""
    calls, state, track = ctx
    state["sms_ok"] = False
    m = f"+9184{suf()}"
    mk_user(track, mobile=m)
    try:
        r = run(routes_auth.mobile_password_reset_request(routes_auth.MobilePasswordResetRequestBody(mobile=m)))
        outcome = ("generic", r)
    except HTTPException as e:
        outcome = (e.status_code, e.detail)
    print("SMS_FAILURE_OUTCOME", outcome)
    doc = run(db.otps.find_one({"identifier": m, "purpose": "mobile_password_reset"}))
    assert doc["used"] is True and doc.get("delivery_status") == "failed"
    # enumeration-safe expectation: same generic response as unknown numbers
    assert outcome[0] == "generic", f"Delivery failure differs from generic response: {outcome}"


def test_request_candidate_format_lookup(ctx):
    calls, state, track = ctx
    s = suf()
    m = f"+9185{s}"
    mk_user(track, mobile=m)
    r = run(routes_auth.mobile_password_reset_request(routes_auth.MobilePasswordResetRequestBody(mobile=f"85{s}")))
    assert r == GENERIC and len(calls["sms"]) == 1 and calls["sms"][0][0] == m


# ---- Reset endpoint via public HTTP (fixture OTP hashes, no SMS) ----
def test_http_unknown_mobile_request_generic():
    m = f"+9186{suf()}"
    r = requests.post(f"{BASE_URL}/api/auth/mobile/reset-password/request", json={"mobile": m}, timeout=20)
    assert r.status_code == 200 and r.json() == GENERIC
    assert run(db.otps.find_one({"identifier": m})) is None


def test_http_reset_invalid_replay_rules_and_login(ctx):
    calls, state, track = ctx
    m = f"+9187{suf()}"
    u = mk_user(track, mobile=m, password_hash=routes_auth.hash_password("OldPass123"))
    url = f"{BASE_URL}/api/auth/mobile/reset-password"
    # no active code
    r = requests.post(url, json={"mobile": m, "otp": "123456", "new_password": "NewPass456"}, timeout=20)
    assert r.status_code == 400 and r.json()["detail"] == INVALID
    insert_otp(m, "482913")
    # weak password rejected before OTP consumed
    r = requests.post(url, json={"mobile": m, "otp": "482913", "new_password": "short"}, timeout=20)
    assert r.status_code == 400 and "8 characters" in r.json()["detail"]
    r = requests.post(url, json={"mobile": m, "otp": "482913", "new_password": "lettersonly"}, timeout=20)
    assert r.status_code == 400
    # wrong code
    r = requests.post(url, json={"mobile": m, "otp": "000000", "new_password": "NewPass456"}, timeout=20)
    assert r.status_code == 400 and r.json()["detail"] == INVALID
    # lock out login first (5 failures)
    # lockout seeded across every observed ingress client IP (login keys attempts by request.client.host)
    for _ in range(4):
        requests.post(f"{BASE_URL}/api/auth/login", json={"email": u["email"], "password": "Wrong999x"}, timeout=20)
    run(db.login_attempts.update_many({"identifier": {"$regex": f":{u['email']}$"}},
                                      {"$set": {"count": 10, "first_ts": now().timestamp()}}))
    lk = requests.post(f"{BASE_URL}/api/auth/login", json={"email": u["email"], "password": "OldPass123"}, timeout=20)
    print("LOCKED_LOGIN", lk.status_code)
    # correct code
    r = requests.post(url, json={"mobile": m, "otp": "482913", "new_password": "NewPass456"}, timeout=20)
    assert r.status_code == 200 and r.json() == {"message": "Password reset successful. Please log in."}
    fresh = run(db.users.find_one({"id": u["id"]}))
    assert fresh["password_hash"].startswith("$2b$")
    assert routes_auth.verify_password("NewPass456", fresh["password_hash"])
    # replay
    r = requests.post(url, json={"mobile": m, "otp": "482913", "new_password": "Other789x"}, timeout=20)
    assert r.status_code == 400 and r.json()["detail"] == INVALID
    # login works with new password (lockout cleared), old fails
    ok = requests.post(f"{BASE_URL}/api/auth/login", json={"email": u["email"], "password": "NewPass456"}, timeout=20)
    assert ok.status_code == 200, ok.text
    assert ok.json()["token"] and ok.json()["user"]["id"] == u["id"]
    assert "password_hash" not in ok.json()["user"]
    bad = requests.post(f"{BASE_URL}/api/auth/login", json={"email": u["email"], "password": "OldPass123"}, timeout=20)
    assert bad.status_code == 401


def test_http_reset_expired_code(ctx):
    calls, state, track = ctx
    m = f"+9188{suf()}"
    mk_user(track, mobile=m)
    insert_otp(m, "551177", expires_in=-5)
    r = requests.post(f"{BASE_URL}/api/auth/mobile/reset-password",
                      json={"mobile": m, "otp": "551177", "new_password": "NewPass456"}, timeout=20)
    assert r.status_code == 400 and r.json()["detail"] == INVALID


def test_http_reset_unverified_mobile_rejected(ctx):
    calls, state, track = ctx
    m = f"+9189{suf()}"
    u = mk_user(track, mobile=m, mobile_verified=False)
    insert_otp(m, "661144")
    r = requests.post(f"{BASE_URL}/api/auth/mobile/reset-password",
                      json={"mobile": m, "otp": "661144", "new_password": "NewPass456"}, timeout=20)
    assert r.status_code == 400 and r.json()["detail"] == INVALID
    assert run(db.users.find_one({"id": u["id"]}))["password_hash"] is None


def test_http_reset_blocked_status(ctx):
    calls, state, track = ctx
    m = f"+9180{suf()}"
    u = mk_user(track, mobile=m, status="blocked")
    insert_otp(m, "771122")
    r = requests.post(f"{BASE_URL}/api/auth/mobile/reset-password",
                      json={"mobile": m, "otp": "771122", "new_password": "NewPass456"}, timeout=20)
    print("BLOCKED_RESET", r.status_code, r.text)
    assert r.status_code in (400, 403)
    assert run(db.users.find_one({"id": u["id"]}))["password_hash"] is None


def test_reset_only_target_user_counters(ctx):
    calls, state, track = ctx
    m = f"+9179{suf()}"
    u = mk_user(track, mobile=m, password_hash=routes_auth.hash_password("OldPass123"))
    other = f"test_iter33-other-{uuid.uuid4().hex[:6]}@example.com"
    track["emails"].append(other)
    run(db.login_attempts.insert_one({"identifier": f"1.2.3.4:x{u['email']}", "count": 5,
                                      "first_ts": now().timestamp()}))
    run(db.login_attempts.insert_one({"identifier": f"1.2.3.4:{other}", "count": 5,
                                      "first_ts": now().timestamp()}))
    run(db.login_attempts.insert_one({"identifier": f"1.2.3.4:{u['email']}", "count": 5,
                                      "first_ts": now().timestamp()}))
    insert_otp(m, "339911")
    run(routes_auth.mobile_reset_password(routes_auth.MobilePasswordResetBody(
        mobile=m, otp="339911", new_password="NewPass456")))
    tgt = run(db.login_attempts.find_one({"identifier": f"1.2.3.4:{u['email']}"}))
    oth = run(db.login_attempts.find_one({"identifier": f"1.2.3.4:{other}"}))
    pre = run(db.login_attempts.find_one({"identifier": f"1.2.3.4:x{u['email']}"}))
    run(db.login_attempts.delete_many({"identifier": f"1.2.3.4:x{u['email']}"}))
    assert tgt["count"] == 0
    assert oth["count"] == 5
    assert pre["count"] == 5


def test_mobile_only_placeholder_account_can_login_after_reset(ctx):
    """Mobile-signup accounts have placeholder email + email_verified False. Can they use email/password login?"""
    calls, state, track = ctx
    s = suf()
    m = f"+9178{s}"
    placeholder = f"9178{s}@mobile.eventra"
    track["idents"].append(placeholder)
    u = mk_user(track, mobile=m, email=placeholder, email_verified=False)
    insert_otp(m, "224466")
    r = requests.post(f"{BASE_URL}/api/auth/mobile/reset-password",
                      json={"mobile": m, "otp": "224466", "new_password": "NewPass456"}, timeout=20)
    assert r.status_code == 200
    # in-process login (email sender mocked) so no real email is sent to the placeholder address
    from types import SimpleNamespace
    fake_req = SimpleNamespace(client=SimpleNamespace(host="127.0.0.9"))
    try:
        out = run(routes_auth.login(routes_auth.LoginBody(email=placeholder, password="NewPass456"), fake_req))
        status, detail = 200, out.get("user", {}).get("id")
    except HTTPException as e:
        status, detail = e.status_code, e.detail
    print("MOBILE_ONLY_LOGIN", status, detail, "emails_attempted:", calls["email"])
    run(db.otps.delete_many({"identifier": placeholder}))
    assert status == 200, f"mobile-only account cannot log in with new password: {detail}"


# ---- Existing behaviours intact ----
def test_email_forgot_generic_http():
    r = requests.post(f"{BASE_URL}/api/auth/forgot-password",
                      json={"email": f"test_nobody_{uuid.uuid4().hex[:6]}@example.com"}, timeout=20)
    assert r.status_code == 200 and r.json() == {"message": "If an account exists, a reset code has been sent."}


def test_email_reset_invalid_code_http():
    r = requests.post(f"{BASE_URL}/api/auth/reset-password",
                      json={"email": "customer@eventra.example", "otp": "000000", "new_password": "NewPass456"},
                      timeout=20)
    assert r.status_code == 400 and r.json()["detail"] == INVALID


def test_existing_customer_login_http():
    r = requests.post(f"{BASE_URL}/api/auth/login",
                      json={"email": "customer@eventra.example", "password": "Customer@123"}, timeout=20)
    assert r.status_code == 200 and r.json()["user"]["email"] == "customer@eventra.example"


def test_mobile_login_unknown_404_http():
    r = requests.post(f"{BASE_URL}/api/auth/mobile/request", json={"mobile": f"+9177{suf()}"}, timeout=20)
    assert r.status_code == 404


def test_android_google_routes_present():
    r = requests.get(f"{BASE_URL}/api/auth/google/mobile/start", allow_redirects=False, timeout=20)
    assert r.status_code in (302, 307, 503)
    cb = requests.get(f"{BASE_URL}/api/auth/google/mobile/callback?error=access_denied",
                      allow_redirects=False, timeout=20)
    assert cb.status_code == 400  # missing state is rejected
    ex = requests.post(f"{BASE_URL}/api/auth/google/mobile/exchange", json={"code": "bogus"}, timeout=20)
    assert ex.status_code in (400, 401, 404)


def test_mobile_sources_unchanged():
    out = subprocess.run(["git", "status", "--porcelain", "mobile/app.json", "mobile/src"], cwd="/app",
                         capture_output=True, text=True)
    assert out.stdout.strip() == "", out.stdout
