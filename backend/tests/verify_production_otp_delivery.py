"""Verify production OTP responses never disclose codes or use simulated delivery."""
import asyncio
import os
import sys
import uuid
from pathlib import Path

from dotenv import load_dotenv
from fastapi import HTTPException

ROOT = Path(__file__).resolve().parents[1]
load_dotenv(ROOT / ".env")
sys.path.insert(0, str(ROOT))

import routes_auth
import routes_organizer
from core import db, gen_id, now_iso


SUFFIX = uuid.uuid4().hex[:10]
PHONE_SUFFIX = f"{uuid.uuid4().int % 100000000:08d}"
EMAIL = f"otpqa-{SUFFIX}@example.com"
MOBILE = f"+9198{PHONE_SUFFIX}"
SIGNUP_MOBILE = f"+9197{PHONE_SUFFIX}"
CHANGE_MOBILE = f"+9195{PHONE_SUFFIX}"
FAILED_CHANGE_MOBILE = f"+9194{PHONE_SUFFIX}"
ORGANIZER_MOBILE = f"+9196{PHONE_SUFFIX}"


def assert_no_otp(payload):
    encoded = str(payload).lower()
    assert "dev_otp" not in encoded
    assert "demo otp" not in encoded
    assert "simulated" not in encoded


async def main():
    deliveries = []
    original_email = routes_auth.send_otp_email
    original_sms = routes_auth.send_sms_otp
    original_generic = routes_auth.send_generic_email

    async def email_success(to, name, code, purpose):
        deliveries.append(("email", to, purpose, code))
        return "resend-test-id"

    async def sms_success(mobile, code):
        deliveries.append(("sms", mobile, "otp", code))
        return True

    async def generic_success(*args, **kwargs):
        return "resend-test-id"

    routes_auth.send_otp_email = email_success
    routes_auth.send_sms_otp = sms_success
    routes_auth.send_generic_email = generic_success
    created_user_ids = []
    try:
        registration = await routes_auth.register(
            routes_auth.RegisterBody(
                email=EMAIL,
                password="Passw0rd@123",
                first_name="OTP",
                last_name="QA",
                role="customer",
            )
        )
        created_user_ids.append(registration["user_id"])
        assert registration["message"] == "OTP sent to your email."
        assert_no_otp(registration)
        assert deliveries[-1][:3] == ("email", EMAIL, "email verify")
        stored_registration_otp = await db.otps.find_one(
            {"identifier": EMAIL, "purpose": "email_verify"},
            {"_id": 0},
            sort=[("created_at", -1)],
        )
        assert stored_registration_otp.get("code_hash")
        assert "code" not in stored_registration_otp

        await db.otps.update_many(
            {"identifier": EMAIL, "purpose": "email_verify"},
            {"$set": {"last_sent_ts": 0}},
        )
        resend = await routes_auth.resend_otp(
            routes_auth.ResendBody(email=EMAIL, purpose="email_verify")
        )
        assert resend["message"] == "OTP sent to your email."
        assert_no_otp(resend)

        code = deliveries[-1][3]
        verified = await routes_auth.verify_email_otp(
            routes_auth.OTPVerifyBody(email=EMAIL, otp=code)
        )
        assert "token" in verified
        assert_no_otp(verified)

        forgot = await routes_auth.forgot_password(routes_auth.ForgotBody(email=EMAIL))
        assert forgot["message"] == "If an account exists, a reset code has been sent."
        assert_no_otp(forgot)

        mobile_user_id = gen_id("user_")
        created_user_ids.append(mobile_user_id)
        await db.users.insert_one({
            "id": mobile_user_id,
            "email": f"mobile-{SUFFIX}@mobile.eventvexa",
            "name": "Mobile QA",
            "role": "customer",
            "mobile": MOBILE,
            "mobile_verified": False,
            "email_verified": True,
            "status": "active",
            "password_hash": None,
            "created_at": now_iso(),
            "updated_at": now_iso(),
        })
        mobile_request = await routes_auth.mobile_login_request(
            routes_auth.MobileReqBody(mobile=MOBILE)
        )
        assert mobile_request["message"] == "A one-time code was sent via SMS."
        assert_no_otp(mobile_request)
        mobile_code = next(
            code
            for channel, identifier, _, code in reversed(deliveries)
            if channel == "sms" and identifier == MOBILE
        )
        mobile_verified = await routes_auth.mobile_login_verify(
            routes_auth.MobileVerifyBody(mobile=MOBILE, otp=mobile_code)
        )
        assert "token" in mobile_verified
        assert_no_otp(mobile_verified)

        signup = await routes_auth.mobile_signup(
            routes_auth.MobileSignupBody(
                mobile=SIGNUP_MOBILE,
                name="Signup QA",
                role="customer",
            )
        )
        created_user_ids.append(signup["user_id"])
        assert signup["message"] == "Account created. Enter the OTP sent to your mobile."
        assert_no_otp(signup)

        account_user = await db.users.find_one({"id": mobile_user_id}, {"_id": 0})
        changed = await routes_auth.change_contact_request(
            routes_auth.ChangeContactReq(field="mobile", value=CHANGE_MOBILE),
            account_user,
        )
        assert "sent via SMS" in changed["message"]
        assert_no_otp(changed)
        pending_before_failure = CHANGE_MOBILE

        organizer_id = gen_id("user_")
        created_user_ids.append(organizer_id)
        organizer = {
            "id": organizer_id,
            "email": f"organizer-{SUFFIX}@example.com",
            "name": "Organizer QA",
            "role": "organizer",
            "status": "active",
        }
        await db.users.insert_one({**organizer, "created_at": now_iso(), "updated_at": now_iso()})
        onboarding = await routes_organizer.onboarding_mobile_request(
            routes_organizer.OrgMobileReq(mobile=ORGANIZER_MOBILE),
            organizer,
        )
        assert onboarding["message"] == "A one-time code was sent to your mobile."
        assert_no_otp(onboarding)

        async def sms_failure(mobile, code):
            return False

        routes_auth.send_sms_otp = sms_failure
        try:
            await routes_auth.change_contact_request(
                routes_auth.ChangeContactReq(field="mobile", value=FAILED_CHANGE_MOBILE),
                account_user,
            )
        except HTTPException as error:
            assert error.status_code == 502
            assert error.detail == "Unable to send OTP SMS. Please try again."
        else:
            raise AssertionError("SMS delivery failure must return 502")
        refreshed = await db.users.find_one({"id": mobile_user_id}, {"_id": 0})
        assert refreshed.get("pending_mobile") == pending_before_failure
        assert {entry[0] for entry in deliveries} == {"email", "sms"}
        print("PASS: production OTP delivery responses contain no client-visible OTP values")
    finally:
        routes_auth.send_otp_email = original_email
        routes_auth.send_sms_otp = original_sms
        routes_auth.send_generic_email = original_generic
        await db.users.delete_many({"id": {"$in": created_user_ids}})
        await db.otps.delete_many({"identifier": {"$in": [
            EMAIL,
            MOBILE,
            SIGNUP_MOBILE,
            CHANGE_MOBILE,
            FAILED_CHANGE_MOBILE,
            ORGANIZER_MOBILE,
        ]}})


if __name__ == "__main__":
    asyncio.run(main())