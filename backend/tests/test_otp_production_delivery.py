# Regression: production OTP delivery (no client-visible OTPs, MSG91-only SMS, safe 502s)
import asyncio
import os
import re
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
import email_service  # noqa: E402
import core  # noqa: E402
from core import db, gen_id, now_iso  # noqa: E402

BASE_URL = os.environ.get("REACT_APP_BACKEND_URL").rstrip("/")
LOOP = asyncio.new_event_loop()
SMS_ERR = "Unable to send OTP SMS. Please try again."
SUF = f"{uuid.uuid4().int % 100000000:08d}"


def run(coro):
    return LOOP.run_until_complete(coro)


def assert_no_code(payload, code=None):
    s = str(payload).lower()
    for bad in ("dev_otp", "demo otp", "shown for demo", "simulated", "'otp'", "'code'"):
        assert bad not in s, f"{bad} leaked in {payload}"
    if code:
        assert code not in str(payload)


async def latest(identifier, purpose):
    return await db.otps.find_one({"identifier": identifier, "purpose": purpose},
                                  {"_id": 0}, sort=[("created_at", -1)])


@pytest.fixture
def mocks():
    calls = {"email": [], "sms": [], "generic": [], "notify": []}
    orig = (routes_auth.send_otp_email, routes_auth.send_sms_otp,
            routes_auth.send_generic_email, core.notify, routes_organizer.notify)
    state = {"sms_ok": True, "email_ok": True}

    async def e(to, name, code, purpose):
        calls["email"].append((to, purpose, code))
        return "id" if state["email_ok"] else None

    async def s(mobile, code):
        calls["sms"].append((mobile, code))
        return state["sms_ok"]

    async def g(*a, **k):
        calls["generic"].append(a)
        return "id"

    async def n(*a, **k):
        calls["notify"].append(a)

    routes_auth.send_otp_email, routes_auth.send_sms_otp, routes_auth.send_generic_email = e, s, g
    core.notify = n
    routes_organizer.notify = n
    ids, idents = [], []
    yield calls, state, ids, idents
    (routes_auth.send_otp_email, routes_auth.send_sms_otp,
     routes_auth.send_generic_email, core.notify, routes_organizer.notify) = orig
    run(db.users.delete_many({"id": {"$in": ids}}))
    run(db.otps.delete_many({"identifier": {"$in": idents}}))


async def mk_user(ids, **kw):
    uid = gen_id("user_")
    ids.append(uid)
    doc = {"id": uid, "email": f"otpqa-{uuid.uuid4().hex[:8]}@example.com", "name": "QA",
           "role": "customer", "status": "active", "email_verified": True, "password_hash": None,
           "created_at": now_iso(), "updated_at": now_iso(), **kw}
    await db.users.insert_one(dict(doc))
    doc.pop("_id", None)
    return doc


# --- Static scan ---
def test_static_scan_no_demo_terms():
    out = subprocess.run(
        ["grep", "-rnE", "dev_otp|Demo OTP|Shown for demo|devOtp|dev-otp",
         "/app/frontend/src", "/app/mobile/src", "/app/backend/routes_auth.py", "/app/backend/routes_organizer.py"],
        capture_output=True, text=True)
    assert out.stdout.strip() == "", out.stdout
    sim = subprocess.run(["grep", "-rniE", "simulat[a-z]* otp|otp[^\\n]*simulat",
                          "/app/frontend/src", "/app/mobile/src", "/app/backend/routes_auth.py",
                          "/app/backend/routes_organizer.py"], capture_output=True, text=True)
    assert sim.stdout.strip() == "", sim.stdout


# --- Email flows ---
def test_email_register_resend_verify(mocks):
    calls, state, ids, idents = mocks
    email = f"otpqa-{uuid.uuid4().hex[:8]}@example.com"
    idents.append(email)
    r = run(routes_auth.register(routes_auth.RegisterBody(email=email, password="Passw0rd1",
                                                          first_name="A", last_name="B", role="customer")))
    ids.append(r["user_id"])
    code = calls["email"][-1][2]
    assert calls["email"][-1][:2] == (email, "email verify")
    assert_no_code(r, code)
    assert calls["sms"] == []
    run(db.otps.update_many({"identifier": email}, {"$set": {"last_sent_ts": 0}}))
    rs = run(routes_auth.resend_otp(routes_auth.ResendBody(email=email, purpose="email_verify")))
    code2 = calls["email"][-1][2]
    assert_no_code(rs, code2)
    assert len(calls["email"]) == 2
    # old code invalidated
    with pytest.raises(HTTPException):
        if code != code2:
            run(routes_auth.verify_email_otp(routes_auth.OTPVerifyBody(email=email, otp=code)))
        else:
            raise HTTPException(400, "same")
    v = run(routes_auth.verify_email_otp(routes_auth.OTPVerifyBody(email=email, otp=code2)))
    assert v["token"] and v["user"]["email_verified"] is True


def test_email_send_failure_returns_502(mocks):
    calls, state, ids, idents = mocks
    state["email_ok"] = False
    email = f"otpqa-{uuid.uuid4().hex[:8]}@example.com"
    idents.append(email)
    with pytest.raises(HTTPException) as ei:
        run(routes_auth.register(routes_auth.RegisterBody(email=email, password="Passw0rd1", role="customer")))
    u = run(db.users.find_one({"email": email}))
    if u:
        ids.append(u["id"])
    assert ei.value.status_code == 502
    assert ei.value.detail == "Unable to send OTP email. Please try again."
    o = run(latest(email, "email_verify"))
    assert o["used"] is True and o["delivery_status"] == "failed"


def test_change_email_and_forgot(mocks):
    calls, state, ids, idents = mocks
    u = run(mk_user(ids, password_hash=routes_auth.hash_password("Passw0rd1")))
    new = f"otpqa-new-{uuid.uuid4().hex[:8]}@example.com"
    idents += [new, u["email"]]
    r = run(routes_auth.change_contact_request(routes_auth.ChangeContactReq(field="email", value=new), u))
    assert_no_code(r, calls["email"][-1][2])
    assert calls["email"][-1][0] == new and calls["sms"] == []
    code = calls["email"][-1][2]
    v = run(routes_auth.change_contact_verify(routes_auth.ChangeContactVerify(field="email", otp=code), u))
    assert v["value"] == new
    f = run(routes_auth.forgot_password(routes_auth.ForgotBody(email=new)))
    assert f == {"message": "If an account exists, a reset code has been sent."}
    assert calls["email"][-1][0] == new
    # failure path still identical response
    state["email_ok"] = False
    f2 = run(routes_auth.forgot_password(routes_auth.ForgotBody(email=new)))
    assert f2 == f
    f3 = run(routes_auth.forgot_password(routes_auth.ForgotBody(email="nobody-" + new)))
    assert f3 == f


def test_verified_mobile_password_reset(mocks):
    calls, state, ids, idents = mocks
    mobile = f"+9194{SUF}"
    unverified_mobile = f"+9190{SUF}"
    idents.extend([mobile, unverified_mobile])
    user = run(
        mk_user(
            ids,
            mobile=mobile,
            mobile_verified=True,
            password_hash=routes_auth.hash_password("OldPass123"),
        )
    )
    response = run(
        routes_auth.mobile_password_reset_request(
            routes_auth.MobilePasswordResetRequestBody(mobile=mobile)
        )
    )
    code = calls["sms"][-1][1]
    assert response == {
        "message": "If an eligible account exists, a reset code has been sent.",
    }
    assert_no_code(response, code)
    assert calls["sms"][-1][0] == mobile

    reset = run(
        routes_auth.mobile_reset_password(
            routes_auth.MobilePasswordResetBody(
                mobile=mobile,
                otp=code,
                new_password="NewPass456",
            )
        )
    )
    assert reset == {"message": "Password reset successful. Please log in."}
    refreshed = run(db.users.find_one({"id": user["id"]}))
    assert routes_auth.verify_password("NewPass456", refreshed["password_hash"])

    run(mk_user(ids, mobile=unverified_mobile, mobile_verified=False))
    generic = run(
        routes_auth.mobile_password_reset_request(
            routes_auth.MobilePasswordResetRequestBody(mobile=unverified_mobile)
        )
    )
    assert generic == response
    assert len(calls["sms"]) == 1


# --- SMS flows ---
def test_mobile_login_signup_change_onboarding_success(mocks):
    calls, state, ids, idents = mocks
    m1, m2, m3, m4 = (f"+9198{SUF}", f"+9197{SUF}", f"+9195{SUF}", f"+9196{SUF}")
    idents += [m1, m2, m3, m4]
    u = run(mk_user(ids, mobile=m1))
    r = run(routes_auth.mobile_login_request(routes_auth.MobileReqBody(mobile=m1)))
    assert_no_code(r, calls["sms"][-1][1])
    v = run(routes_auth.mobile_login_verify(routes_auth.MobileVerifyBody(mobile=m1, otp=calls["sms"][-1][1])))
    assert v["token"]
    s = run(routes_auth.mobile_signup(routes_auth.MobileSignupBody(mobile=m2, name="S Q")))
    ids.append(s["user_id"])
    assert_no_code(s, calls["sms"][-1][1]) and calls["sms"][-1][0] == m2
    c = run(routes_auth.change_contact_request(routes_auth.ChangeContactReq(field="mobile", value=m3), u))
    assert_no_code(c, calls["sms"][-1][1])
    org = run(mk_user(ids, role="organizer"))
    o = run(routes_organizer.onboarding_mobile_request(routes_organizer.OrgMobileReq(mobile=m4), org))
    assert_no_code(o, calls["sms"][-1][1])
    assert [x[0] for x in calls["sms"]] == [m1, m2, m3, m4]
    assert calls["email"] == [] and calls["notify"] == [] and calls["generic"] == []


@pytest.mark.parametrize("flow", ["login", "signup", "change", "onboarding"])
def test_sms_failure_502_no_fallback(mocks, flow):
    calls, state, ids, idents = mocks
    state["sms_ok"] = False
    m = f"+9193{SUF}" if flow != "signup" else f"+9192{SUF}"
    idents.append(m)
    with pytest.raises(HTTPException) as ei:
        if flow == "login":
            run(mk_user(ids, mobile=m))
            run(routes_auth.mobile_login_request(routes_auth.MobileReqBody(mobile=m)))
        elif flow == "signup":
            try:
                run(routes_auth.mobile_signup(routes_auth.MobileSignupBody(mobile=m, name="F Q")))
            finally:
                u = run(db.users.find_one({"mobile": m}))
                if u:
                    ids.append(u["id"])
        elif flow == "change":
            u = run(mk_user(ids))
            run(routes_auth.change_contact_request(routes_auth.ChangeContactReq(field="mobile", value=m), u))
        else:
            org = run(mk_user(ids, role="organizer"))
            run(routes_organizer.onboarding_mobile_request(routes_organizer.OrgMobileReq(mobile=m), org))
    assert ei.value.status_code == 502
    assert ei.value.detail == SMS_ERR
    assert len(calls["sms"]) == 1
    assert calls["email"] == [] and calls["notify"] == [] and calls["generic"] == []
    o = run(latest(m, "org_onboarding" if flow == "onboarding" else
                   ("change_mobile" if flow == "change" else "mobile_login")))
    assert o["used"] is True and o["delivery_status"] == "failed"


def test_sms_helper_unconfigured_returns_false(monkeypatch):
    monkeypatch.delenv("MSG91_AUTH_KEY", raising=False)
    assert run(routes_auth.send_sms_otp("+919812345678", "123456")) is False


# --- Public HTTP (no external sends) ---
def test_http_forgot_unregistered_identical():
    r = requests.post(f"{BASE_URL}/api/auth/forgot-password", json={"email": f"nobody-{SUF}@example.com"})
    assert r.status_code == 200
    assert r.json() == {"message": "If an account exists, a reset code has been sent."}


def test_http_reset_invalid_generic():
    r = requests.post(f"{BASE_URL}/api/auth/reset-password",
                      json={"email": f"nobody-{SUF}@example.com", "otp": "000000", "new_password": "Passw0rd1"})
    assert r.status_code == 400 and r.json()["detail"] == "Invalid or expired reset code."


def test_http_mobile_request_unknown_404():
    r = requests.post(f"{BASE_URL}/api/auth/mobile/request", json={"mobile": f"+9191{SUF}"})
    assert r.status_code == 404
    assert_no_code(r.json())


def test_http_mobile_signup_sms_failure_502():
    # short number -> send_sms_otp returns False locally w/o calling MSG91
    m = f"+1{SUF[:6]}"
    try:
        r = requests.post(f"{BASE_URL}/api/auth/mobile/signup", json={"mobile": m, "name": "TEST_ X"})
        assert r.status_code == 502, r.text
        if "application/json" in r.headers.get("content-type", ""):
            assert r.json() == {"detail": SMS_ERR}
        else:
            assert "text/html" in r.headers.get("content-type", "")
    finally:
        run(db.users.delete_many({"mobile": m}))
        run(db.otps.delete_many({"identifier": m}))


def test_http_onboarding_requires_auth():
    r = requests.post(f"{BASE_URL}/api/organizer/onboarding/mobile/request", json={"mobile": "+919812345678"})
    assert r.status_code in (401, 403)
