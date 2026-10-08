"""Tests ensuring password-related endpoints never expose dev_otp."""
import os
import time
import uuid
import requests
import pytest

BASE_URL = os.environ.get("REACT_APP_BACKEND_URL", "").rstrip("/")
if not BASE_URL:
    # fallback to frontend env
    try:
        with open("/app/frontend/.env") as f:
            for line in f:
                if line.startswith("REACT_APP_BACKEND_URL="):
                    BASE_URL = line.split("=", 1)[1].strip().rstrip("/")
    except Exception:
        pass
assert BASE_URL, "REACT_APP_BACKEND_URL must be set"

CUSTOMER_EMAIL = "customer@eventra.example"
CUSTOMER_PASSWORD = "Customer@123"


@pytest.fixture(scope="module")
def session():
    s = requests.Session()
    s.headers.update({"Content-Type": "application/json"})
    return s


class TestForgotPasswordNoDevOtp:
    def test_forgot_password_registered_no_dev_otp(self, session):
        r = session.post(f"{BASE_URL}/api/auth/forgot-password",
                         json={"email": CUSTOMER_EMAIL})
        assert r.status_code == 200, r.text
        data = r.json()
        assert "dev_otp" not in data, f"dev_otp leaked: {data}"
        assert data.get("message") == "If an account exists, a reset code has been sent."

    def test_forgot_password_unregistered_no_dev_otp(self, session):
        unreg = f"TEST_no_{uuid.uuid4().hex[:8]}@example.com"
        r = session.post(f"{BASE_URL}/api/auth/forgot-password",
                         json={"email": unreg})
        assert r.status_code == 200
        data = r.json()
        assert "dev_otp" not in data
        assert data.get("message") == "If an account exists, a reset code has been sent."

    def test_forgot_password_responses_identical(self, session):
        """Registered and unregistered responses should look identical."""
        r1 = session.post(f"{BASE_URL}/api/auth/forgot-password",
                          json={"email": CUSTOMER_EMAIL})
        r2 = session.post(f"{BASE_URL}/api/auth/forgot-password",
                          json={"email": f"TEST_x_{uuid.uuid4().hex[:6]}@example.com"})
        assert r1.json() == r2.json()


class TestResendOtpPasswordReset:
    def test_resend_password_reset_no_dev_otp_registered(self, session):
        # Wait to avoid cooldown from forgot-password call
        time.sleep(2)
        r = session.post(f"{BASE_URL}/api/auth/resend-otp",
                         json={"email": CUSTOMER_EMAIL, "purpose": "password_reset"})
        # may be 200 (sent) or 429 (cooldown); must never leak dev_otp
        assert r.status_code in (200, 429), r.text
        if r.status_code == 200:
            data = r.json()
            assert "dev_otp" not in data, f"dev_otp leaked: {data}"
            assert data.get("message") == "If an account exists, a reset code has been sent."

    def test_resend_password_reset_no_dev_otp_unregistered(self, session):
        unreg = f"TEST_rs_{uuid.uuid4().hex[:8]}@example.com"
        r = session.post(f"{BASE_URL}/api/auth/resend-otp",
                         json={"email": unreg, "purpose": "password_reset"})
        assert r.status_code == 200
        data = r.json()
        assert "dev_otp" not in data
        assert data.get("message") == "If an account exists, a reset code has been sent."


class TestResetPasswordInvalidOtp:
    def test_invalid_otp_returns_400_generic(self, session):
        r = session.post(f"{BASE_URL}/api/auth/reset-password",
                         json={"email": CUSTOMER_EMAIL,
                               "otp": "000000",
                               "new_password": "NewPass@123"})
        assert r.status_code == 400, r.text
        data = r.json()
        # FastAPI {detail: ...}
        body_str = str(data)
        assert "dev_otp" not in body_str
        detail = data.get("detail") if isinstance(data, dict) else None
        assert detail == "Invalid or expired reset code." or data.get("message") == "Invalid or expired reset code.", data

    def test_invalid_otp_for_unknown_email_generic(self, session):
        r = session.post(f"{BASE_URL}/api/auth/reset-password",
                         json={"email": f"TEST_rp_{uuid.uuid4().hex[:6]}@example.com",
                               "otp": "000000",
                               "new_password": "NewPass@123"})
        assert r.status_code == 400
        data = r.json()
        assert "dev_otp" not in str(data)


class TestChangePasswordStillWorks:
    def test_change_password_success_and_revert(self, session):
        # login
        r = session.post(f"{BASE_URL}/api/auth/login",
                         json={"email": CUSTOMER_EMAIL, "password": CUSTOMER_PASSWORD})
        assert r.status_code == 200, r.text
        token = r.json().get("token")
        assert token
        headers = {"Authorization": f"Bearer {token}", "Content-Type": "application/json"}
        new_pw = "Customer@124"
        # change
        r1 = requests.post(f"{BASE_URL}/api/auth/change-password",
                           headers=headers,
                           json={"old_password": CUSTOMER_PASSWORD, "new_password": new_pw})
        assert r1.status_code == 200, r1.text
        assert r1.json().get("message") == "Password changed successfully."
        # revert
        r2 = requests.post(f"{BASE_URL}/api/auth/change-password",
                           headers=headers,
                           json={"old_password": new_pw, "new_password": CUSTOMER_PASSWORD})
        assert r2.status_code == 200, r2.text

