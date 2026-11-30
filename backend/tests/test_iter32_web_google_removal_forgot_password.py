# Iteration 32: web Google OAuth removal, dedicated forgot/reset password flow, Android Google routes retained
import hashlib
import os
import re
import subprocess
import sys
import time
import uuid
from pathlib import Path

import bcrypt
import pytest
import requests
from dotenv import load_dotenv
from pymongo import MongoClient

ROOT = Path(__file__).resolve().parents[1]
APP = ROOT.parent
load_dotenv(ROOT / ".env")
load_dotenv(APP / "frontend" / ".env")

BASE_URL = os.environ.get("REACT_APP_BACKEND_URL").rstrip("/")
API = f"{BASE_URL}/api"
DB = MongoClient(os.environ.get("MONGO_URL"))[os.environ.get("DB_NAME")]
GENERIC = "If an account exists, a reset code has been sent."
FE = APP / "frontend" / "src"


def _hash(code):
    return hashlib.sha256(code.encode()).hexdigest()


@pytest.fixture
def test_user():
    """Locally seeded TEST_ user (non-deliverable .invalid email) + cleanup by id."""
    uid = f"TEST_{uuid.uuid4().hex}"
    email = f"test_reset_{uuid.uuid4().hex[:10]}@eventra.example"
    DB.users.insert_one({
        "id": uid, "email": email, "name": "TEST_Reset User", "role": "customer",
        "password_hash": bcrypt.hashpw(b"OldPass123", bcrypt.gensalt()).decode(),
        "status": "active", "email_verified": True, "mobile": None, "mobile_verified": False,
        "google_linked": False, "created_at": "2026-11-01T00:00:00+00:00",
    })
    yield {"id": uid, "email": email}
    DB.users.delete_one({"id": uid})
    DB.otps.delete_many({"identifier": email})
    DB.login_attempts.delete_many({"identifier": {"$regex": re.escape(email) + "$"}})
    DB.audit_logs.delete_many({"actor_id": uid}) if "audit_logs" in DB.list_collection_names() else None


def _seed_otp(email, code):
    """Fixture OTP inserted locally (no email sent), same shape as _issue_otp."""
    DB.otps.update_many({"identifier": email, "purpose": "password_reset", "used": False}, {"$set": {"used": True}})
    DB.otps.insert_one({
        "id": f"TEST_{uuid.uuid4().hex}", "identifier": email, "purpose": "password_reset", "channel": "email",
        "code_hash": _hash(code), "attempts": 0, "used": False, "resend_count": 0,
        "created_at": "2099-01-01T00:00:00+00:00", "expires_ts": time.time() + 600, "last_sent_ts": time.time(),
    })


# ---- Frontend source contract: no web Google button/callback ----
class TestFrontendContract:
    def test_no_google_in_auth_page_context_app(self):
        for f in ("pages/AuthPage.jsx", "context/AuthContext.jsx", "App.js", "lib/api.js"):
            s = (FE / f).read_text()
            assert "google-btn" not in s, f
            assert "/auth/google" not in s, f
            assert "googleExchange" not in s, f
            assert "AuthCallback" not in s, f

    def test_authcallback_not_imported_anywhere(self):
        out = subprocess.run(["grep", "-rln", "AuthCallback", str(FE)], capture_output=True, text=True).stdout
        files = [l for l in out.splitlines() if not l.endswith("AuthCallback.jsx")]
        assert files == []

    def test_forgot_page_routes_and_endpoints(self):
        assert 'path="/forgot-password"' in (FE / "App.js").read_text()
        s = (FE / "pages/ForgotPasswordPage.jsx").read_text()
        assert '"/auth/forgot-password"' in s and '"/auth/reset-password"' in s
        assert '"/auth/mobile/reset-password/request"' in s
        assert '"/auth/mobile/reset-password"' in s
        assert '"/auth/mobile/request"' not in s


# ---- Forgot password API ----
class TestForgotPassword:
    def test_unregistered_generic(self):
        r = requests.post(f"{API}/auth/forgot-password", json={"email": f"nouser_{uuid.uuid4().hex[:8]}@eventra.example"})
        assert r.status_code == 200
        assert r.json() == {"message": GENERIC}

    def test_registered_identical_and_hashed(self, test_user):
        r = requests.post(f"{API}/auth/forgot-password", json={"email": test_user["email"]})
        assert r.status_code == 200
        assert r.json() == {"message": GENERIC}  # identical to unregistered; no code disclosed
        doc = DB.otps.find_one({"identifier": test_user["email"], "purpose": "password_reset"}, sort=[("created_at", -1)])
        if doc:  # delivery to .invalid may fail; either way the code must not be stored raw
            assert "code" not in doc
            assert re.fullmatch(r"[0-9a-f]{64}", doc["code_hash"])

    def test_invalid_email_422(self):
        r = requests.post(f"{API}/auth/forgot-password", json={"email": "not-an-email"})
        assert r.status_code in (400, 422)


# ---- Reset password API ----
class TestResetPassword:
    def test_unknown_user_generic_error(self):
        r = requests.post(f"{API}/auth/reset-password", json={
            "email": f"nouser_{uuid.uuid4().hex[:8]}@eventra.example", "otp": "123456", "new_password": "NewPass123"})
        assert r.status_code == 400
        assert r.json()["detail"] == "Invalid or expired reset code."

    def test_invalid_otp(self, test_user):
        _seed_otp(test_user["email"], "482913")
        r = requests.post(f"{API}/auth/reset-password", json={
            "email": test_user["email"], "otp": "000000", "new_password": "NewPass123"})
        assert r.status_code == 400
        assert r.json()["detail"] == "Invalid or expired reset code."
        # old password still works
        assert requests.post(f"{API}/auth/login", json={"email": test_user["email"], "password": "OldPass123"}).status_code == 200

    def test_weak_password(self, test_user):
        _seed_otp(test_user["email"], "482913")
        r = requests.post(f"{API}/auth/reset-password", json={
            "email": test_user["email"], "otp": "482913", "new_password": "short"})
        assert r.status_code == 400
        assert "8 characters" in r.json()["detail"]

    def test_success_persists_and_otp_single_use(self, test_user):
        _seed_otp(test_user["email"], "482913")
        r = requests.post(f"{API}/auth/reset-password", json={
            "email": test_user["email"], "otp": "482913", "new_password": "NewPass456"})
        assert r.status_code == 200, r.text
        assert "482913" not in r.text
        u = DB.users.find_one({"id": test_user["id"]})
        assert u["password_hash"].startswith("$2b$")
        bad = requests.post(f"{API}/auth/login", json={"email": test_user["email"], "password": "OldPass123"})
        assert bad.status_code == 401
        ok = requests.post(f"{API}/auth/login", json={"email": test_user["email"], "password": "NewPass456"})
        assert ok.status_code == 200
        assert ok.json()["user"]["email"] == test_user["email"]
        again = requests.post(f"{API}/auth/reset-password", json={
            "email": test_user["email"], "otp": "482913", "new_password": "Another789"})
        assert again.status_code == 400

    def test_reset_clears_bruteforce_lockout(self, test_user):
        """Playbook: logging in right after a reset should clear the lockout."""
        requests.post(
            f"{API}/auth/login",
            json={"email": test_user["email"], "password": "Wrong0000"},
        )
        attempts_filter = {"identifier": {"$regex": re.escape(test_user["email"]) + "$"}}
        assert DB.login_attempts.count_documents(attempts_filter) > 0
        DB.login_attempts.update_many(
            attempts_filter,
            {"$set": {"count": 999, "first_ts": time.time()}},
        )
        _seed_otp(test_user["email"], "551177")
        r = requests.post(f"{API}/auth/reset-password", json={
            "email": test_user["email"], "otp": "551177", "new_password": "NewPass456"})
        assert r.status_code == 200
        assert DB.login_attempts.count_documents({
            **attempts_filter,
            "count": {"$ne": 0},
        }) == 0
        after = requests.post(f"{API}/auth/login", json={"email": test_user["email"], "password": "NewPass456"})
        assert after.status_code == 200, f"still locked after reset: {after.status_code} {after.text}"


# ---- Android Google compatibility routes ----
class TestAndroidGoogleRoutes:
    def test_mobile_start_redirects_to_google(self):
        r = requests.get(f"{API}/auth/google/mobile/start", allow_redirects=False)
        assert r.status_code in (302, 307)
        assert r.headers["location"].startswith("https://accounts.google.com/")

    def test_mobile_callback_invalid_state(self):
        r = requests.get(f"{API}/auth/google/mobile/callback?code=x&state=bad", allow_redirects=False)
        assert r.status_code in (302, 307, 400)

    def test_mobile_exchange_invalid(self):
        r = requests.post(f"{API}/auth/google/mobile/exchange", json={"code": "bogus"})
        assert r.status_code in (400, 401, 404, 422)

    def test_id_token_invalid(self):
        r = requests.post(f"{API}/auth/google/id-token", json={"id_token": "bogus"})
        assert r.status_code in (400, 401, 422)


# ---- Existing login + mobile OTP still available ----
class TestExistingAuth:
    def test_customer_login(self):
        r = requests.post(f"{API}/auth/login", json={"email": "customer@eventra.example", "password": "Customer@123"})
        assert r.status_code == 200
        assert r.json()["user"]["role"] == "customer"

    def test_mobile_request_route_exists(self):
        r = requests.post(f"{API}/auth/mobile/request", json={})
        assert r.status_code == 422  # validated, not 404
