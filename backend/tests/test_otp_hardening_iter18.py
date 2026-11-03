# Regression (iteration 18): OTP hashing, signup-SMS-failure rollback, reset-resend uniformity, 502 semantics
import asyncio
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
import routes_organizer  # noqa: E402
import core  # noqa: E402
from core import db, gen_id, now_iso, now  # noqa: E402

BASE_URL = os.environ.get("REACT_APP_BACKEND_URL").rstrip("/")
LOOP = asyncio.new_event_loop()
SUF = f"{uuid.uuid4().int % 100000000:08d}"
RESET_MSG = "If an account exists, a reset code has been sent."


def run(c):
    return LOOP.run_until_complete(c)


@pytest.fixture
def mocks():
    calls = {"email": [], "sms": []}
    state = {"sms_ok": True, "email_ok": True, "email_raise": False}
    orig = (routes_auth.send_otp_email, routes_auth.send_sms_otp, routes_auth.send_generic_email)

    async def e(to, name, code, purpose):
        calls["email"].append((to, purpose, code))
        if state["email_raise"]:
            raise RuntimeError("provider down")
        return "id" if state["email_ok"] else None

    async def s(m, code):
        calls["sms"].append((m, code))
        return state["sms_ok"]

    async def g(*a, **k):
        return "id"

    routes_auth.send_otp_email, routes_auth.send_sms_otp, routes_auth.send_generic_email = e, s, g
    ids, idents = [], []
    yield calls, state, ids, idents
    routes_auth.send_otp_email, routes_auth.send_sms_otp, routes_auth.send_generic_email = orig
    run(db.users.delete_many({"id": {"$in": ids}}))
    run(db.otps.delete_many({"identifier": {"$in": idents}}))


async def mk_user(ids, **kw):
    uid = gen_id("user_")
    ids.append(uid)
    doc = {"id": uid, "email": f"otpqa18-{uuid.uuid4().hex[:8]}@example.com", "name": "QA",
           "role": "customer", "status": "active", "email_verified": True,
           "password_hash": routes_auth.hash_password("Passw0rd1"),
           "created_at": now_iso(), "updated_at": now_iso(), **kw}
    await db.users.insert_one(dict(doc))
    doc.pop("_id", None)
    return doc


# --- OTP storage: hashed only ---
def test_all_flows_store_code_hash_only(mocks):
    calls, state, ids, idents = mocks
    email = f"otpqa18-{uuid.uuid4().hex[:8]}@example.com"
    m1, m2 = f"+9188{SUF}", f"+9187{SUF}"
    idents += [email, m1, m2]
    r = run(routes_auth.register(routes_auth.RegisterBody(email=email, password="Passw0rd1", role="customer")))
    ids.append(r["user_id"])
    s = run(routes_auth.mobile_signup(routes_auth.MobileSignupBody(mobile=m1, name="H Q")))
    ids.append(s["user_id"])
    org = run(mk_user(ids, role="organizer"))
    run(routes_organizer.onboarding_mobile_request(routes_organizer.OrgMobileReq(mobile=m2), org))
    docs = run(db.otps.find({"identifier": {"$in": [email, m1, m2]}}, {"_id": 0}).to_list(50))
    assert len(docs) == 3
    for d in docs:
        assert "code" not in d, d
        assert isinstance(d["code_hash"], str) and len(d["code_hash"]) == 64
    sent = {c[0]: c[2] for c in calls["email"]} | {c[0]: c[1] for c in calls["sms"]}
    for d in docs:
        assert d["code_hash"] == routes_auth._otp_hash(sent[d["identifier"]])
        assert sent[d["identifier"]] not in str(d)
    # server-side verify still works
    v = run(routes_auth.verify_email_otp(routes_auth.OTPVerifyBody(email=email, otp=sent[email])))
    assert v["token"]
    v2 = run(routes_auth.mobile_login_verify(routes_auth.MobileVerifyBody(mobile=m1, otp=sent[m1])))
    assert v2["token"] and v2["user"]["mobile_verified"] is True


def test_wrong_code_increments_attempts_and_legacy_raw_record(mocks):
    calls, state, ids, idents = mocks
    u = run(mk_user(ids))
    idents.append(u["email"])
    run(routes_auth.forgot_password(routes_auth.ForgotBody(email=u["email"])))
    with pytest.raises(HTTPException) as ei:
        run(routes_auth.reset_password(routes_auth.ResetBody(email=u["email"], otp="000000" if calls["email"][-1][2] != "000000" else "111111", new_password="Passw0rd2")))
    assert ei.value.status_code == 400 and ei.value.detail == "Invalid or expired reset code."
    d = run(db.otps.find_one({"identifier": u["email"], "used": False}, {"_id": 0}))
    assert d["attempts"] == 1
    ok = run(routes_auth.reset_password(routes_auth.ResetBody(email=u["email"], otp=calls["email"][-1][2], new_password="Passw0rd2")))
    assert ok["message"].startswith("Password reset successful")
    # legacy raw record still verifies
    run(db.otps.insert_one({"id": gen_id(), "identifier": u["email"], "purpose": "email_verify", "channel": "email",
                            "code": "424242", "attempts": 0, "used": False, "resend_count": 0,
                            "created_at": now_iso(), "expires_ts": now().timestamp() + 600, "last_sent_ts": 0}))
    assert run(routes_auth._verify_otp(u["email"], "email_verify", "424242")) is True


# --- Mobile signup SMS failure: no user left, retry works ---
def test_mobile_signup_failure_no_user_then_retry(mocks):
    calls, state, ids, idents = mocks
    m = f"+9186{SUF}"
    idents.append(m)
    state["sms_ok"] = False
    with pytest.raises(HTTPException) as ei:
        run(routes_auth.mobile_signup(routes_auth.MobileSignupBody(mobile=m, name="R Q")))
    assert ei.value.status_code == 502 and ei.value.detail == "Unable to send OTP SMS. Please try again."
    assert run(db.users.find_one({"mobile": m})) is None
    state["sms_ok"] = True
    r = run(routes_auth.mobile_signup(routes_auth.MobileSignupBody(mobile=m, name="R Q")))
    ids.append(r["user_id"])
    assert run(db.users.count_documents({"mobile": m})) == 1
    v = run(routes_auth.mobile_login_verify(routes_auth.MobileVerifyBody(mobile=m, otp=calls["sms"][-1][1])))
    assert v["token"]


# --- Password reset resend: same shape/status ---
def test_reset_resend_uniform(mocks):
    calls, state, ids, idents = mocks
    u = run(mk_user(ids))
    idents.append(u["email"])
    body = lambda e: routes_auth.ResendBody(email=e, purpose="password_reset")  # noqa: E731
    r_unknown = run(routes_auth.resend_otp(body(f"nobody18-{SUF}@example.com")))
    r_first = run(routes_auth.resend_otp(body(u["email"])))
    r_cool = run(routes_auth.resend_otp(body(u["email"])))
    assert len(calls["email"]) == 1  # cooldown did not resend
    run(db.otps.update_many({"identifier": u["email"]}, {"$set": {"last_sent_ts": 0, "resend_count": 99}}))
    r_limit = run(routes_auth.resend_otp(body(u["email"])))
    assert len(calls["email"]) == 1
    run(db.otps.update_many({"identifier": u["email"]}, {"$set": {"resend_count": 0}}))
    state["email_ok"] = False
    r_fail = run(routes_auth.resend_otp(body(u["email"])))
    run(db.otps.update_many({"identifier": u["email"]}, {"$set": {"last_sent_ts": 0}}))
    state["email_ok"], state["email_raise"] = True, True
    r_raise = run(routes_auth.resend_otp(body(u["email"])))
    for r in (r_first, r_cool, r_limit, r_fail, r_raise):
        assert r == r_unknown, (r, r_unknown)
    assert set(r_unknown) == {"message", "cooldown"} and r_unknown["message"] == RESET_MSG
    for c in calls["email"]:
        assert c[2] not in str(r_unknown)


def test_http_reset_resend_unknown_shape():
    r = requests.post(f"{BASE_URL}/api/auth/resend-otp",
                      json={"email": f"nobody18-{SUF}@example.com", "purpose": "password_reset"})
    assert r.status_code == 200
    d = r.json()
    assert d["message"] == RESET_MSG and isinstance(d["cooldown"], int)


# --- 502 semantics over public URL (no external send: short number) ---
def test_http_signup_502_and_no_user():
    m = f"+1{SUF[:6]}"
    try:
        r = requests.post(f"{BASE_URL}/api/auth/mobile/signup", json={"mobile": m, "name": "TEST_ X"})
        assert r.status_code == 502
        assert run(db.users.find_one({"mobile": m})) is None
        r2 = requests.post(f"{BASE_URL}/api/auth/mobile/signup", json={"mobile": m, "name": "TEST_ X"})
        assert r2.status_code == 502  # retry possible (not 400 already-registered)
        docs = run(db.otps.find({"identifier": m}, {"_id": 0}).to_list(10))
        assert docs and all("code" not in d and d.get("delivery_status") == "failed" for d in docs)
    finally:
        run(db.users.delete_many({"mobile": m}))
        run(db.otps.delete_many({"identifier": m}))


def test_local_signup_502_json_body():
    m = f"+1{SUF[:6]}"
    try:
        r = requests.post("http://localhost:8001/api/auth/mobile/signup", json={"mobile": m, "name": "TEST_ X"})
        assert r.status_code == 502 and r.json() == {"detail": "Unable to send OTP SMS. Please try again."}
    finally:
        run(db.users.delete_many({"mobile": m}))
        run(db.otps.delete_many({"identifier": m}))


# --- Static scan ---
def test_static_scan_clean():
    out = subprocess.run(["grep", "-rniE", "dev_otp|devOtp|demo otp|shown for demo|simulat[a-z]* (otp|sms)|otp.{0,40}simulat",
                          "/app/frontend/src", "/app/mobile/src", "/app/backend/routes_auth.py",
                          "/app/backend/routes_organizer.py", "/app/backend/email_service.py"],
                         capture_output=True, text=True)
    assert out.stdout.strip() == "", out.stdout
