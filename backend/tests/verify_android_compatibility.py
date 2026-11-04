"""Verify Android compatibility routes without contacting Google."""
import asyncio
import os
import sys
import uuid
from pathlib import Path
from urllib.parse import parse_qs, urlparse

from dotenv import load_dotenv
from fastapi import HTTPException


ROOT = Path(__file__).resolve().parents[1]
load_dotenv(ROOT / ".env")
sys.path.insert(0, str(ROOT))

import routes_auth
from core import db, gen_id, now_iso
from starlette.requests import Request


SUFFIX = uuid.uuid4().hex[:10]
USER_ID = gen_id("user_")


async def main():
    original_google_auth = routes_auth.google_auth
    original_client_id = os.environ.get("GOOGLE_CLIENT_ID")
    original_client_secret = os.environ.get("GOOGLE_CLIENT_SECRET")
    original_base_url = os.environ.get("APP_BASE_URL")
    os.environ["GOOGLE_CLIENT_ID"] = "android-compat-test-client"
    os.environ["GOOGLE_CLIENT_SECRET"] = "android-compat-test-secret"
    os.environ["APP_BASE_URL"] = "https://eventvexa.com"
    state_nonce = None

    async def fake_google_auth(body):
        assert body.code == "google-authorization-code"
        assert body.redirect_uri == "https://eventvexa.com/api/auth/google/mobile/callback"
        return {
            "token": "compat-session-token",
            "user": {"id": USER_ID, "email": f"android-{SUFFIX}@example.com"},
        }

    routes_auth.google_auth = fake_google_auth
    try:
        scope = {
            "type": "http",
            "method": "GET",
            "scheme": "https",
            "path": "/api/auth/google/mobile/start",
            "query_string": b"",
            "headers": [(b"host", b"eventvexa.com")],
            "server": ("eventvexa.com", 443),
            "client": ("127.0.0.1", 0),
        }
        request = Request(scope)
        await db.users.insert_one({
            "id": USER_ID,
            "email": f"android-{SUFFIX}@example.com",
            "name": "Android Compatibility QA",
            "role": "customer",
            "status": "active",
            "email_verified": True,
            "google_linked": True,
            "created_at": now_iso(),
            "updated_at": now_iso(),
        })

        start = await routes_auth.google_mobile_start(request, role="customer")
        assert start.status_code == 307
        google_url = urlparse(start.headers["location"])
        google_query = parse_qs(google_url.query)
        assert google_url.netloc == "accounts.google.com"
        assert google_query["redirect_uri"] == [
            "https://eventvexa.com/api/auth/google/mobile/callback"
        ]
        state = google_query["state"][0]
        state_nonce = routes_auth.jwt.decode(
            state,
            routes_auth.get_jwt_secret(),
            algorithms=["HS256"],
        )["nonce"]

        callback = await routes_auth.google_mobile_callback(
            request,
            code="google-authorization-code",
            state=state,
        )
        assert callback.status_code == 302
        deep_link = urlparse(callback.headers["location"])
        assert deep_link.scheme == "eventra"
        assert deep_link.netloc == "oauth"
        exchange_code = parse_qs(deep_link.query)["code"][0]

        exchange = await routes_auth.google_mobile_exchange(
            routes_auth.MobileGoogleExchangeBody(code=exchange_code)
        )
        assert isinstance(exchange["token"], str)
        assert exchange["token"] != "compat-session-token"
        assert exchange["user"]["id"] == USER_ID

        try:
            await routes_auth.google_mobile_exchange(
                routes_auth.MobileGoogleExchangeBody(code=exchange_code)
            )
        except HTTPException as error:
            assert error.status_code == 400
        else:
            raise AssertionError("One-time exchange code must not be reusable")

        try:
            await routes_auth.google_mobile_callback(
                request,
                code="google-authorization-code",
                state="invalid-state",
            )
        except HTTPException as error:
            assert error.status_code == 400
        else:
            raise AssertionError("Invalid OAuth state must be rejected")
        print("PASS: Android Google start, callback, exchange, and invalid state")
    finally:
        routes_auth.google_auth = original_google_auth
        if original_client_id is None:
            os.environ.pop("GOOGLE_CLIENT_ID", None)
        else:
            os.environ["GOOGLE_CLIENT_ID"] = original_client_id
        if original_client_secret is None:
            os.environ.pop("GOOGLE_CLIENT_SECRET", None)
        else:
            os.environ["GOOGLE_CLIENT_SECRET"] = original_client_secret
        if original_base_url is None:
            os.environ.pop("APP_BASE_URL", None)
        else:
            os.environ["APP_BASE_URL"] = original_base_url
        if state_nonce:
            await db.mobile_google_states.delete_many({"nonce": state_nonce})
        await db.mobile_google_exchanges.delete_many({"user_id": USER_ID})
        await db.users.delete_many({"id": USER_ID})


if __name__ == "__main__":
    asyncio.run(main())