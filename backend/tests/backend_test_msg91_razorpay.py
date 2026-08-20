"""Regression tests: Razorpay live config + MSG91 OTP verify configured (BUG-1/BUG-2)."""
import os

import pytest
import requests
from dotenv import dotenv_values

frontend_env = dotenv_values("/app/frontend/.env")
base_url = os.environ.get("REACT_APP_BACKEND_URL") or frontend_env.get("REACT_APP_BACKEND_URL")
if not base_url:
    raise RuntimeError("REACT_APP_BACKEND_URL missing")
BASE_URL = base_url.rstrip("/")


@pytest.fixture(scope="module")
def client():
    s = requests.Session()
    s.headers.update({"Content-Type": "application/json"})
    return s


# --- Razorpay payments config ---
class TestPaymentsConfig:
    def test_config_returns_live_key(self, client):
        r = client.get(f"{BASE_URL}/api/payments/config", timeout=30)
        assert r.status_code == 200, r.text[:300]
        data = r.json()
        assert data.get("enabled") is True
        assert isinstance(data.get("key_id"), str)
        assert data["key_id"].startswith("rzp_live_"), f"not live key: {data['key_id']}"
        assert data.get("currency") == "INR"
        assert "_id" not in data


# --- MSG91 OTP verify ---
class TestMsg91Verify:
    def test_invalid_token_returns_401_not_503(self, client):
        r = client.post(
            f"{BASE_URL}/api/auth/msg91/verify",
            json={"access_token": "invalidtoken"},
            timeout=45,
        )
        assert r.status_code != 503, "MSG91_AUTH_KEY not configured (503)"
        assert r.status_code == 401, f"expected 401, got {r.status_code}: {r.text[:300]}"
        assert "detail" in r.json()

    def test_missing_token_is_validation_error(self, client):
        r = client.post(f"{BASE_URL}/api/auth/msg91/verify", json={}, timeout=30)
        assert r.status_code in (400, 401, 422), r.text[:300]


# --- Frontend build env vars must be present ---
def test_frontend_msg91_env_present():
    assert frontend_env.get("REACT_APP_MSG91_WIDGET_ID")
    assert frontend_env.get("REACT_APP_MSG91_WIDGET_TOKEN")
