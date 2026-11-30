from fastapi import APIRouter, HTTPException, Depends, Request
from fastapi.responses import RedirectResponse
from pydantic import BaseModel, EmailStr, Field
from typing import Optional
import re
import os
import time
import json
import base64
import hashlib
import logging
import httpx
import jwt
from pymongo import ReturnDocument
from urllib.parse import urlencode
from datetime import timedelta

logger = logging.getLogger("eventra.auth")

from core import (db, gen_id, now, now_iso, get_config, get_current_user, create_token,
                  get_jwt_secret, hash_password, verify_password, audit_log, clean, gen_otp)
from email_service import send_otp_email, send_generic_email

router = APIRouter()

PWD_RE = re.compile(r"^(?=.*[A-Za-z])(?=.*\d).{8,}$")


def _pw_ok(p: str) -> bool:
    return bool(PWD_RE.match(p or ""))


class RegisterBody(BaseModel):
    email: EmailStr
    password: str
    role: str = "customer"
    first_name: Optional[str] = None
    last_name: Optional[str] = None
    mobile: Optional[str] = None


class OTPVerifyBody(BaseModel):
    email: EmailStr
    otp: str


class ResendBody(BaseModel):
    email: EmailStr
    purpose: str = "email_verify"


class LoginBody(BaseModel):
    email: Optional[EmailStr] = None
    mobile: Optional[str] = None
    password: str


class GoogleBody(BaseModel):
    code: Optional[str] = None
    redirect_uri: Optional[str] = None
    id_token: Optional[str] = None
    role: Optional[str] = None


class MobileGoogleExchangeBody(BaseModel):
    code: str


class ForgotBody(BaseModel):
    email: EmailStr


class ResetBody(BaseModel):
    email: EmailStr
    otp: str
    new_password: str


class MobilePasswordResetRequestBody(BaseModel):
    mobile: str


class MobilePasswordResetBody(BaseModel):
    mobile: str
    otp: str
    new_password: str


class ChangePwBody(BaseModel):
    old_password: str
    new_password: str


class ChangeContactReq(BaseModel):
    field: str  # email | mobile
    value: str


class ChangeContactVerify(BaseModel):
    field: str
    otp: str


def _otp_hash(code):
    return hashlib.sha256(str(code).strip().encode("utf-8")).hexdigest()


def _ensure_login_allowed(user):
    if user.get("status") in ("blocked", "suspended"):
        raise HTTPException(403, "This account is not permitted to sign in.")


async def _reset_login_attempts(email):
    if not email:
        return
    await db.login_attempts.update_many(
        {"identifier": {"$regex": f":{re.escape(email)}$"}},
        {
            "$set": {
                "count": 0,
                "first_ts": now().timestamp(),
                "password_reset_at": now_iso(),
            }
        },
    )


async def _verified_mobile_reset_user(mobile):
    candidates = _norm_mobile_candidates(mobile)
    if not candidates:
        return None
    users = await db.users.find(
        {
            "mobile": {"$in": candidates},
            "mobile_verified": True,
        },
        {"_id": 0},
    ).to_list(length=2)
    return users[0] if len(users) == 1 else None


def _login_client_ip(request: Request):
    headers = getattr(request, "headers", {})
    forwarded = headers.get("x-forwarded-for", "")
    if forwarded:
        return forwarded.split(",")[0].strip()
    return request.client.host if request.client else "x"


async def _issue_otp(identifier, purpose, channel, name="", email=None, send=True):
    cfg = await get_config()
    code = gen_otp()
    await db.otps.update_many({"identifier": identifier, "purpose": purpose, "used": False},
                              {"$set": {"used": True}})
    exp = now().timestamp() + cfg["otp"]["expiry_minutes"] * 60
    otp_id = gen_id()
    await db.otps.insert_one({
        "id": otp_id, "identifier": identifier, "purpose": purpose, "channel": channel,
        "code_hash": _otp_hash(code), "attempts": 0, "used": False, "resend_count": 0,
        "created_at": now_iso(), "expires_ts": exp, "last_sent_ts": now().timestamp(),
    })
    if send:
        if channel == "email" and email:
            sent = await send_otp_email(email, name, code, purpose.replace("_", " "))
            if not sent:
                await _mark_otp_delivery_failed(otp_id)
                raise HTTPException(502, "Unable to send OTP email. Please try again.")
        elif channel == "sms":
            sent = await send_sms_otp(identifier, code)
            if not sent:
                await _mark_otp_delivery_failed(otp_id)
                raise HTTPException(502, "Unable to send OTP SMS. Please try again.")
    return code


async def _mark_otp_delivery_failed(otp_id):
    await db.otps.update_one(
        {"id": otp_id},
        {
            "$set": {
                "used": True,
                "delivery_status": "failed",
                "last_sent_ts": 0,
            }
        },
    )


async def _issue_sms_otp(mobile, purpose, name=""):
    code = await _issue_otp(mobile, purpose, "sms", name, send=False)
    if await send_sms_otp(mobile, code):
        return code
    otp = await db.otps.find_one(
        {"identifier": mobile, "purpose": purpose, "code_hash": _otp_hash(code)},
        {"_id": 0, "id": 1},
        sort=[("created_at", -1)],
    )
    if otp:
        await _mark_otp_delivery_failed(otp["id"])
    raise HTTPException(502, "Unable to send OTP SMS. Please try again.")


async def _verify_otp(identifier, purpose, code):
    cfg = await get_config()
    doc = await db.otps.find_one({"identifier": identifier, "purpose": purpose, "used": False},
                                 sort=[("created_at", -1)])
    if not doc:
        raise HTTPException(400, "No active code. Please request a new one.")
    if now().timestamp() > doc["expires_ts"]:
        raise HTTPException(400, "Code expired. Please resend.")
    if doc.get("attempts", 0) >= cfg["otp"]["max_attempts"]:
        raise HTTPException(429, "Too many attempts. Please resend a new code.")
    stored_hash = doc.get("code_hash")
    valid_code = _otp_hash(code) == stored_hash if stored_hash else str(code).strip() == doc.get("code")
    if not valid_code:
        await db.otps.update_one({"id": doc["id"]}, {"$inc": {"attempts": 1}})
        raise HTTPException(400, "Invalid code. Please try again.")
    await db.otps.update_one({"id": doc["id"]}, {"$set": {"used": True}})
    return True


def _public_user(u):
    u = clean(dict(u))
    u.pop("password_hash", None)
    return u


@router.post("/auth/register")
async def register(body: RegisterBody):
    email = body.email.lower().strip()
    if body.role not in ("customer", "organizer"):
        raise HTTPException(400, "Invalid role")
    if not _pw_ok(body.password):
        raise HTTPException(400, "Password must be at least 8 characters and include letters and numbers.")
    existing = await db.users.find_one({"email": email})
    if existing and existing.get("status") != "pending_verification":
        raise HTTPException(400, "An account with this email already exists. Please log in.")
    uid = existing["id"] if existing else gen_id("user_")
    doc = {
        "id": uid, "email": email, "password_hash": hash_password(body.password), "role": body.role,
        "first_name": body.first_name, "last_name": body.last_name,
        "name": (f"{body.first_name or ''} {body.last_name or ''}").strip() or email.split("@")[0],
        "mobile": body.mobile, "mobile_verified": False, "email_verified": False, "google_linked": False,
        "status": "pending_verification", "profile_picture": None, "address": None, "preferences": {},
        "rewards_balance": 0, "created_at": now_iso(), "updated_at": now_iso(),
    }
    if existing:
        await db.users.update_one({"id": uid}, {"$set": doc})
    else:
        await db.users.insert_one(doc)
    await _issue_otp(email, "email_verify", "email", doc["name"], email=email)
    return {
        "user_id": uid,
        "email": email,
        "role": body.role,
        "message": "OTP sent to your email.",
    }


@router.post("/auth/verify-email-otp")
async def verify_email_otp(body: OTPVerifyBody):
    email = body.email.lower().strip()
    user = await db.users.find_one({"email": email})
    if not user:
        raise HTTPException(404, "Account not found")
    _ensure_login_allowed(user)
    if user.get("status") != "pending_verification" or user.get("email_verified"):
        raise HTTPException(400, "Email verification is not available for this account.")
    await _verify_otp(email, "email_verify", body.otp)
    updates = {"email_verified": True, "status": "active", "updated_at": now_iso()}
    await db.users.update_one({"id": user["id"]}, {"$set": updates})
    # new-user rewards bonus for customers
    if user["role"] == "customer":
        cfg = await get_config()
        bonus = cfg["rewards"].get("new_user_bonus", 0)
        if bonus and cfg["rewards"].get("enabled", True):
            await db.rewards_transactions.insert_one({
                "id": gen_id(), "user_id": user["id"], "type": "earn", "reason": "Welcome bonus",
                "points": bonus, "status": "available", "created_at": now_iso()})
            await db.users.update_one({"id": user["id"]}, {"$inc": {"rewards_balance": bonus}})
    if user["role"] == "organizer":
        exists = await db.organizer_profiles.find_one({"user_id": user["id"]})
        if not exists:
            await db.organizer_profiles.insert_one({
                "id": gen_id(), "user_id": user["id"], "status": "incomplete",
                "created_at": now_iso(), "updated_at": now_iso()})
    await audit_log(user["id"], "auth.email_verified", "user", user["id"])
    await send_generic_email(email, user.get("name"), "Welcome to EventVexa",
                             ["Your email is verified and your account is active.",
                              "You can now explore and book events."])
    fresh = await db.users.find_one({"id": user["id"]})
    token = create_token(user["id"], user["role"], email)
    return {"token": token, "user": _public_user(fresh)}


@router.post("/auth/resend-otp")
async def resend_otp(body: ResendBody):
    email = body.email.lower().strip()
    user = await db.users.find_one({"email": email})
    cfg = await get_config()
    reset_response = {
        "message": "If an account exists, a reset code has been sent.",
        "cooldown": cfg["otp"]["resend_cooldown_seconds"],
    }
    if not user:
        if body.purpose == "password_reset":
            return reset_response
        raise HTTPException(404, "Account not found")
    if body.purpose == "email_verify":
        _ensure_login_allowed(user)
        if user.get("status") != "pending_verification" or user.get("email_verified"):
            raise HTTPException(400, "Email verification is not available for this account.")
    last = await db.otps.find_one({"identifier": email, "purpose": body.purpose}, sort=[("created_at", -1)])
    if last:
        if now().timestamp() - last.get("last_sent_ts", 0) < cfg["otp"]["resend_cooldown_seconds"]:
            if body.purpose == "password_reset":
                return reset_response
            raise HTTPException(429, "Please wait before requesting another code.")
        if last.get("resend_count", 0) >= cfg["otp"]["resend_max"]:
            if body.purpose == "password_reset":
                return reset_response
            raise HTTPException(429, "Resend limit reached. Try again later.")
    try:
        code = await _issue_otp(email, body.purpose, "email", user.get("name"), email=email)
    except Exception:
        if body.purpose == "password_reset":
            logger.exception("Password reset resend delivery failed for %s", email)
            return reset_response
        raise
    await db.otps.update_one({"identifier": email, "purpose": body.purpose, "code_hash": _otp_hash(code)},
                             {"$inc": {"resend_count": (last.get("resend_count", 0) + 1) if last else 1}})
    if body.purpose == "password_reset":
        return reset_response
    return {
        "message": "OTP sent to your email.",
        "cooldown": cfg["otp"]["resend_cooldown_seconds"],
    }


@router.post("/auth/login")
async def login(body: LoginBody, request: Request):
    email = body.email.lower().strip() if body.email else ""
    mobile = _norm_mobile(body.mobile) if body.mobile else ""
    if bool(email) == bool(mobile):
        raise HTTPException(400, "Enter an email address or mobile number.")
    user = (
        await db.users.find_one({"email": email})
        if email
        else await _verified_mobile_reset_user(mobile)
    )
    login_identifier = email or (user.get("email") if user else mobile)
    ident = f"{_login_client_ip(request)}:{login_identifier}"
    cfg = await get_config()
    att = await db.login_attempts.find_one({"identifier": ident})
    if att and att.get("count", 0) >= cfg["login"]["max_attempts"]:
        if now().timestamp() - att.get("first_ts", 0) < cfg["login"]["lockout_minutes"] * 60:
            raise HTTPException(429, "Too many failed attempts. Please try again later.")
        await db.login_attempts.delete_one({"identifier": ident})
    if not user or not user.get("password_hash") or not verify_password(body.password, user["password_hash"]):
        await db.login_attempts.update_one({"identifier": ident},
                                           {"$inc": {"count": 1}, "$setOnInsert": {"first_ts": now().timestamp()}},
                                           upsert=True)
        raise HTTPException(401, "Invalid email or password.")
    if user.get("status") in ("blocked", "suspended"):
        raise HTTPException(403, "Your account has been blocked. Contact support.")
    mobile_only_account = (
        user.get("mobile_verified")
        and user.get("email", "").endswith("@mobile.eventra")
    )
    requires_email_verification = (
        user.get("status") == "pending_verification" or not user.get("email_verified")
    )
    if requires_email_verification and not mobile_only_account:
        await _issue_otp(
            user["email"],
            "email_verify",
            "email",
            user.get("name"),
            email=user["email"],
        )
        raise HTTPException(
            403,
            detail={
                "reason": "unverified",
                "email": user["email"],
                "message": "Please verify your email. We sent a new code.",
            },
        )
    await db.login_attempts.delete_one({"identifier": ident})
    await audit_log(user["id"], "auth.login", "user", user["id"])
    token = create_token(user["id"], user["role"], user["email"])
    return {"token": token, "user": _public_user(user)}


GOOGLE_TOKEN_URL = "https://oauth2.googleapis.com/token"
GOOGLE_MOBILE_STATE_TTL_SECONDS = 600
GOOGLE_MOBILE_EXCHANGE_TTL_SECONDS = 60


def _mobile_google_callback_url(request: Request):
    forwarded_proto = request.headers.get("x-forwarded-proto", request.url.scheme)
    forwarded_host = request.headers.get("x-forwarded-host", request.headers.get("host", ""))
    scheme = forwarded_proto.split(",")[0].strip()
    host = forwarded_host.split(",")[0].strip()
    if not scheme or not host:
        raise HTTPException(503, "Google sign-in is not configured. Please contact the administrator.")
    # REMINDER: DO NOT HARDCODE THE URL, OR ADD ANY FALLBACKS OR REDIRECT URLS, THIS BREAKS THE AUTH
    return f"{scheme}://{host}/api/auth/google/mobile/callback"


def _create_mobile_google_state(role):
    nonce = gen_id("gstate_")
    payload = {
        "type": "google_mobile_oauth",
        "role": role if role in ("customer", "organizer") else "customer",
        "nonce": nonce,
        "exp": now().timestamp() + GOOGLE_MOBILE_STATE_TTL_SECONDS,
    }
    return payload, jwt.encode(payload, get_jwt_secret(), algorithm="HS256")


async def _consume_mobile_google_state(state):
    try:
        payload = jwt.decode(state, get_jwt_secret(), algorithms=["HS256"])
    except jwt.InvalidTokenError:
        raise HTTPException(400, "Invalid or expired Google OAuth state.")
    if payload.get("type") != "google_mobile_oauth":
        raise HTTPException(400, "Invalid Google OAuth state.")
    state_record = await db.mobile_google_states.find_one_and_update(
        {
            "nonce": payload.get("nonce"),
            "used": False,
            "expires_ts": {"$gte": now().timestamp()},
        },
        {"$set": {"used": True, "used_at": now_iso()}},
        projection={"_id": 0},
        return_document=ReturnDocument.AFTER,
    )
    if not state_record:
        raise HTTPException(400, "Invalid or expired Google OAuth state.")
    return payload


def _mobile_oauth_redirect(params):
    return RedirectResponse(f"eventra://oauth?{urlencode(params)}", status_code=302)


def _mobile_oauth_error_redirect(error: Optional[str] = None):
    if error in {"access_denied", "cancelled", "user_cancelled"}:
        return _mobile_oauth_redirect({"error": "cancelled"})
    return _mobile_oauth_redirect({"error": "google_sign_in_failed"})


@router.get("/auth/google/mobile/start")
async def google_mobile_start(request: Request, role: Optional[str] = None):
    client_id = os.environ.get("GOOGLE_CLIENT_ID")
    if not client_id or not os.environ.get("GOOGLE_CLIENT_SECRET"):
        raise HTTPException(503, "Google sign-in is not configured. Please contact the administrator.")
    callback_url = _mobile_google_callback_url(request)
    state_payload, state = _create_mobile_google_state(role)
    await db.mobile_google_states.insert_one({
        "id": gen_id("gstr_"),
        "nonce": state_payload["nonce"],
        "used": False,
        "expires_ts": now().timestamp() + GOOGLE_MOBILE_STATE_TTL_SECONDS,
        "expires_at": now() + timedelta(seconds=GOOGLE_MOBILE_STATE_TTL_SECONDS),
        "created_at": now_iso(),
    })
    params = {
        "client_id": client_id,
        "redirect_uri": callback_url,
        "response_type": "code",
        "scope": "openid email profile",
        "state": state,
        "prompt": "select_account",
    }
    return RedirectResponse(
        f"https://accounts.google.com/o/oauth2/v2/auth?{urlencode(params)}",
        status_code=307,
    )


@router.get("/auth/google/mobile/callback")
async def google_mobile_callback(
    request: Request,
    code: Optional[str] = None,
    state: Optional[str] = None,
    error: Optional[str] = None,
):
    if not state:
        raise HTTPException(400, "Missing Google OAuth state.")
    state_payload = await _consume_mobile_google_state(state)
    if error or not code:
        return _mobile_oauth_error_redirect(error)
    try:
        result = await google_auth(
            GoogleBody(
                code=code,
                redirect_uri=_mobile_google_callback_url(request),
                role=state_payload.get("role"),
            )
        )
    except HTTPException:
        return _mobile_oauth_error_redirect()
    except Exception:
        logger.exception("Google mobile OAuth callback failed")
        return _mobile_oauth_error_redirect()
    exchange_code = gen_id("gex_")
    await db.mobile_google_exchanges.insert_one({
        "id": gen_id("gexr_"),
        "code": exchange_code,
        "user_id": result["user"]["id"],
        "used": False,
        "expires_ts": now().timestamp() + GOOGLE_MOBILE_EXCHANGE_TTL_SECONDS,
        "expires_at": now() + timedelta(seconds=GOOGLE_MOBILE_EXCHANGE_TTL_SECONDS),
        "created_at": now_iso(),
    })
    return _mobile_oauth_redirect({"code": exchange_code})


@router.post("/auth/google/mobile/exchange")
async def google_mobile_exchange(body: MobileGoogleExchangeBody):
    exchange = await db.mobile_google_exchanges.find_one_and_update(
        {
            "code": body.code,
            "used": False,
            "expires_ts": {"$gte": now().timestamp()},
        },
        {"$set": {"used": True, "used_at": now_iso()}},
        projection={"_id": 0},
        return_document=ReturnDocument.AFTER,
    )
    if not exchange:
        raise HTTPException(400, "Invalid or expired Google mobile exchange code.")
    user = await db.users.find_one({"id": exchange["user_id"]}, {"_id": 0})
    if not user:
        raise HTTPException(401, "Google session is no longer available.")
    if user.get("status") in ("blocked", "suspended"):
        raise HTTPException(403, "This account is not permitted to sign in.")
    token = create_token(user["id"], user["role"], user["email"])
    return {"token": token, "user": _public_user(user)}


def _decode_id_token(token: str) -> dict:
    """Decode the JWT payload of a Google id_token. The token is trusted because
    it was returned directly from Google's token endpoint over TLS using our
    client secret (server-to-server); we still validate aud + iss below."""
    try:
        part = token.split(".")[1]
        part += "=" * (-len(part) % 4)
        return json.loads(base64.urlsafe_b64decode(part))
    except Exception:
        return {}


@router.post("/auth/google")
async def google_auth(body: GoogleBody):
    # Supports BOTH web (OAuth authorization code) and mobile/native (Google id_token) sign-in.
    # REMINDER: DO NOT HARDCODE THE URL, OR ADD ANY FALLBACKS OR REDIRECT URLS, THIS BREAKS THE AUTH
    client_id = os.environ.get("GOOGLE_CLIENT_ID")
    if not client_id:
        raise HTTPException(503, "Google sign-in is not configured. Please contact the administrator.")
    claims = {}
    if body.id_token:
        # Mobile/native path: verify the Google ID token via Google's tokeninfo endpoint.
        allowed = {client_id}
        for k in ("GOOGLE_ANDROID_CLIENT_ID", "GOOGLE_IOS_CLIENT_ID"):
            v = os.environ.get(k)
            if v:
                allowed.add(v)
        try:
            async with httpx.AsyncClient(timeout=15) as c:
                r = await c.get(GOOGLE_TOKENINFO_URL, params={"id_token": body.id_token})
            r.raise_for_status()
            claims = r.json()
        except Exception:
            logger.error("Google id_token verification failed")
            raise HTTPException(401, "Google sign-in failed. Please try again.")
        if claims.get("aud") not in allowed or "accounts.google.com" not in str(claims.get("iss", "")):
            raise HTTPException(401, "Google sign-in verification failed. Please try again.")
    else:
        # Web path: exchange the authorization code using our own credentials.
        client_secret = os.environ.get("GOOGLE_CLIENT_SECRET")
        if not client_secret:
            raise HTTPException(503, "Google sign-in is not configured. Please contact the administrator.")
        if not body.code or not body.redirect_uri:
            raise HTTPException(400, "Missing Google authorization code.")
        try:
            async with httpx.AsyncClient(timeout=20) as c:
                r = await c.post(GOOGLE_TOKEN_URL, data={
                    "code": body.code, "client_id": client_id, "client_secret": client_secret,
                    "redirect_uri": body.redirect_uri, "grant_type": "authorization_code"})
            r.raise_for_status()
            tok = r.json()
        except Exception:
            logger.error("Google token exchange failed")
            raise HTTPException(401, "Google sign-in failed. Please try again.")
        claims = _decode_id_token(tok.get("id_token") or "")
        if not claims or claims.get("aud") != client_id or "accounts.google.com" not in str(claims.get("iss", "")):
            raise HTTPException(401, "Google sign-in verification failed. Please try again.")
    data = {"email": claims.get("email"), "name": claims.get("name"), "picture": claims.get("picture")}
    email = (data.get("email") or "").lower().strip()
    if not email:
        raise HTTPException(401, "Google account has no email.")
    user = await db.users.find_one({"email": email})
    if user:
        if user.get("status") in ("blocked", "suspended"):
            raise HTTPException(403, "This account is not permitted to sign in.")
        await db.users.update_one({"id": user["id"]}, {"$set": {
            "google_linked": True, "email_verified": True,
            "status": "active" if user.get("status") == "pending_verification" else user.get("status", "active"),
            "profile_picture": user.get("profile_picture") or data.get("picture"), "updated_at": now_iso()}})
    else:
        name = data.get("name") or email.split("@")[0]
        parts = name.split(" ", 1)
        role = body.role if body.role in ("customer", "organizer") else "customer"
        user = {"id": gen_id("user_"), "email": email, "password_hash": None, "role": role,
                "first_name": parts[0], "last_name": parts[1] if len(parts) > 1 else "", "name": name,
                "mobile": None, "mobile_verified": False, "email_verified": True, "google_linked": True,
                "status": "active", "profile_picture": data.get("picture"), "address": None,
                "preferences": {}, "rewards_balance": 0, "created_at": now_iso(), "updated_at": now_iso()}
        await db.users.insert_one(user)
        cfg = await get_config()
        bonus = cfg["rewards"].get("new_user_bonus", 0)
        if bonus:
            await db.rewards_transactions.insert_one({"id": gen_id(), "user_id": user["id"], "type": "earn",
                                                      "reason": "Welcome bonus", "points": bonus,
                                                      "status": "available", "created_at": now_iso()})
            await db.users.update_one({"id": user["id"]}, {"$inc": {"rewards_balance": bonus}})
        try:
            await send_generic_email(email, name, "Welcome to EventVexa", [
                "Your account is ready — you signed in with Google.",
                "Discover events, book tickets and manage your bookings anytime.",
                "Need a hand? Just reply to this email or open Live Support in the app.",
            ])
        except Exception:
            pass
    fresh = await db.users.find_one({"email": email})
    # Existing accounts keep their stored role — never downgrade an organizer to customer.
    if fresh["role"] == "organizer" and not await db.organizer_profiles.find_one({"user_id": fresh["id"]}):
        await db.organizer_profiles.insert_one({"id": gen_id(), "user_id": fresh["id"],
                                                "status": "incomplete", "created_at": now_iso(), "updated_at": now_iso()})
    await audit_log(fresh["id"], "auth.google_login", "user", fresh["id"])
    token = create_token(fresh["id"], fresh["role"], email)
    return {"token": token, "user": _public_user(fresh)}


class GoogleIdTokenBody(BaseModel):
    id_token: str
    role: Optional[str] = None


GOOGLE_TOKENINFO_URL = "https://oauth2.googleapis.com/tokeninfo"


@router.post("/auth/google/id-token")
async def google_id_token_login(body: GoogleIdTokenBody):
    """Mobile Google sign-in: verify a Google ID token (from Expo AuthSession) via
    Google's tokeninfo endpoint, then find-or-create the user and issue our JWT."""
    client_id = os.environ.get("GOOGLE_CLIENT_ID")
    if not client_id:
        raise HTTPException(503, "Google sign-in is not configured. Please contact the administrator.")
    allowed = {client_id}
    for k in ("GOOGLE_ANDROID_CLIENT_ID", "GOOGLE_IOS_CLIENT_ID"):
        v = os.environ.get(k)
        if v:
            allowed.add(v)
    try:
        async with httpx.AsyncClient(timeout=15) as c:
            r = await c.get(GOOGLE_TOKENINFO_URL, params={"id_token": body.id_token})
        r.raise_for_status()
        claims = r.json()
    except Exception:
        logger.error("Google id_token verification failed")
        raise HTTPException(401, "Google sign-in failed. Please try again.")
    if claims.get("aud") not in allowed or "accounts.google.com" not in str(claims.get("iss", "")):
        raise HTTPException(401, "Google sign-in verification failed. Please try again.")
    email = (claims.get("email") or "").lower().strip()
    if not email:
        raise HTTPException(401, "Google account has no email.")
    user = await db.users.find_one({"email": email})
    if user:
        if user.get("status") in ("blocked", "suspended"):
            raise HTTPException(403, "This account is not permitted to sign in.")
        await db.users.update_one({"id": user["id"]}, {"$set": {
            "google_linked": True, "email_verified": True,
            "status": "active" if user.get("status") == "pending_verification" else user.get("status", "active"),
            "profile_picture": user.get("profile_picture") or claims.get("picture"), "updated_at": now_iso()}})
    else:
        name = claims.get("name") or email.split("@")[0]
        parts = name.split(" ", 1)
        role = body.role if body.role in ("customer", "organizer") else "customer"
        user = {"id": gen_id("user_"), "email": email, "password_hash": None, "role": role,
                "first_name": parts[0], "last_name": parts[1] if len(parts) > 1 else "", "name": name,
                "mobile": None, "mobile_verified": False, "email_verified": True, "google_linked": True,
                "status": "active", "profile_picture": claims.get("picture"), "address": None,
                "preferences": {}, "rewards_balance": 0, "created_at": now_iso(), "updated_at": now_iso()}
        await db.users.insert_one(user)
        cfg = await get_config()
        bonus = cfg["rewards"].get("new_user_bonus", 0)
        if bonus:
            await db.rewards_transactions.insert_one({"id": gen_id(), "user_id": user["id"], "type": "earn",
                                                      "reason": "Welcome bonus", "points": bonus,
                                                      "status": "available", "created_at": now_iso()})
            await db.users.update_one({"id": user["id"]}, {"$inc": {"rewards_balance": bonus}})
        try:
            await send_generic_email(email, name, "Welcome to EventVexa", [
                "Your account is ready — you signed in with Google.",
                "Discover events, book tickets and manage your bookings anytime.",
            ], kind="welcome")
        except Exception:
            pass
    fresh = await db.users.find_one({"email": email})
    # Existing accounts keep their stored role — never downgrade an organizer to customer.
    if fresh["role"] == "organizer" and not await db.organizer_profiles.find_one({"user_id": fresh["id"]}):
        await db.organizer_profiles.insert_one({"id": gen_id(), "user_id": fresh["id"],
                                                "status": "incomplete", "created_at": now_iso(), "updated_at": now_iso()})
    await audit_log(fresh["id"], "auth.google_login_mobile", "user", fresh["id"])
    token = create_token(fresh["id"], fresh["role"], email)
    return {"token": token, "user": _public_user(fresh)}


MSG91_VERIFY_URL = "https://control.msg91.com/api/v5/widget/verifyAccessToken"
MSG91_SEND_OTP_URL = "https://control.msg91.com/api/v5/otp"
_MSG91_RL = {}


def _msg91_number(raw: str) -> str:
    digits = re.sub(r"\D", "", raw or "")
    if len(digits) == 10:
        digits = "91" + digits
    return digits


async def send_sms_otp(mobile: str, code: str) -> bool:
    """Deliver a real SMS OTP via MSG91 v5 Send-OTP API (sends our own generated
    code). Returns True only on a MSG91 success response; never raises."""
    auth_key = os.environ.get("MSG91_AUTH_KEY")
    template_id = os.environ.get("MSG91_OTP_TEMPLATE_ID")
    number = _msg91_number(mobile)
    if not auth_key or not template_id or len(number) < 11:
        return False
    params = {"template_id": template_id, "mobile": number, "otp": code,
              "authkey": auth_key, "otp_expiry": 10}
    try:
        async with httpx.AsyncClient(timeout=10.0) as client:
            r = await client.post(MSG91_SEND_OTP_URL, params=params, json={},
                                  headers={"Accept": "application/json"})
        data = r.json() if r.content else {}
    except (httpx.HTTPError, ValueError) as e:
        logger.error(f"MSG91 send OTP transport error: {e}")
        return False
    if r.is_success and isinstance(data, dict) and str(data.get("type", "")).lower() == "success":
        return True
    logger.error("MSG91 send OTP failed: HTTP %s type=%s",
                 r.status_code, (data.get("type") if isinstance(data, dict) else "?"))
    return False


def _rate_limit(request: Request, key="msg91", limit=10, window=60):
    ip = request.client.host if request.client else "?"
    k = f"{key}:{ip}"
    t = time.time()
    hits = [x for x in _MSG91_RL.get(k, []) if t - x < window]
    if len(hits) >= limit:
        raise HTTPException(429, "Too many attempts. Please wait a minute and try again.")
    hits.append(t)
    _MSG91_RL[k] = hits


def _norm_mobile_candidates(raw: str):
    digits = re.sub(r"\D", "", raw or "")
    if len(digits) < 10:
        return []
    last10 = digits[-10:]
    return list({digits, "+" + digits, last10, "+" + last10, "91" + last10, "+91" + last10})


def _extract_msg91_mobile(data: dict):
    if not isinstance(data, dict):
        return None
    inner = data.get("data") if isinstance(data.get("data"), dict) else {}
    for v in [data.get("mobile"), data.get("identifier"), inner.get("mobile"),
              inner.get("identifier"), data.get("message")]:
        if isinstance(v, str) and len(re.sub(r"\D", "", v)) >= 10:
            return v
    return None


class Msg91Body(BaseModel):
    access_token: str = Field(min_length=1, max_length=4096)


@router.post("/auth/msg91/verify")
async def msg91_verify(body: Msg91Body, request: Request):
    """Verify an MSG91 Web-OTP-Widget access token server-side, then log the
    matching EventVerse user in with the normal JWT session. No auto-provisioning."""
    _rate_limit(request)
    auth_key = os.environ.get("MSG91_AUTH_KEY")
    if not auth_key:
        raise HTTPException(503, "Mobile OTP login is not configured. Please contact the administrator.")
    try:
        async with httpx.AsyncClient(timeout=10.0) as client:
            r = await client.post(MSG91_VERIFY_URL,
                                  headers={"authkey": auth_key, "Content-Type": "application/json",
                                           "Accept": "application/json"},
                                  json={"authkey": auth_key, "access-token": body.access_token})
    except httpx.HTTPError:
        raise HTTPException(502, "Could not reach the OTP verification service. Please try again.")
    try:
        data = r.json()
    except ValueError:
        raise HTTPException(502, "OTP verification service returned an unexpected response.")
    verified = r.is_success and (
        data.get("type") == "success"
        or str(data.get("status", "")).lower() in ("success", "verified", "true")
        or data.get("verified") is True)
    if not verified:
        raise HTTPException(401, "OTP verification failed. Please request a new code.")
    raw_mobile = _extract_msg91_mobile(data)
    if not raw_mobile:
        raise HTTPException(502, "OTP verified but the mobile number could not be read.")
    user = await db.users.find_one({"mobile": {"$in": _norm_mobile_candidates(raw_mobile)}}, {"_id": 0})
    if not user:
        raise HTTPException(404, "This mobile number is not registered with EventVerse. Please contact the administrator.")
    if user.get("status") in ("blocked", "suspended"):
        raise HTTPException(403, "Your account is blocked. Please contact the administrator.")
    token = create_token(user["id"], user["role"], user.get("email"))
    await db.users.update_one({"id": user["id"]}, {"$set": {"mobile_verified": True, "updated_at": now_iso()}})
    await audit_log(user["id"], "auth.msg91_login", "user", user["id"])
    return {"token": token, "user": _public_user(user)}


@router.get("/auth/me")
async def me(user=Depends(get_current_user)):
    return _public_user(user)


@router.post("/auth/logout")
async def logout(user=Depends(get_current_user)):
    await audit_log(user["id"], "auth.logout", "user", user["id"])
    return {"message": "Logged out"}


@router.post("/auth/forgot-password")
async def forgot_password(body: ForgotBody):
    email = body.email.lower().strip()
    user = await db.users.find_one({"email": email})
    if user and user.get("password_hash"):
        try:
            await _issue_otp(email, "password_reset", "email", user.get("name"), email=email)
        except Exception:
            logger.error("Password reset OTP delivery failed for %s", email)
    return {"message": "If an account exists, a reset code has been sent."}


@router.post("/auth/reset-password")
async def reset_password(body: ResetBody):
    email = body.email.lower().strip()
    if not _pw_ok(body.new_password):
        raise HTTPException(400, "Password must be at least 8 characters and include letters and numbers.")
    user = await db.users.find_one({"email": email})
    if not user:
        raise HTTPException(400, "Invalid or expired reset code.")
    try:
        await _verify_otp(email, "password_reset", body.otp)
    except HTTPException as error:
        if error.status_code in (400, 429):
            raise HTTPException(400, "Invalid or expired reset code.")
        raise
    await db.users.update_one({"id": user["id"]},
                              {"$set": {"password_hash": hash_password(body.new_password), "updated_at": now_iso()}})
    await _reset_login_attempts(email)
    await audit_log(user["id"], "auth.password_reset", "user", user["id"])
    return {"message": "Password reset successful. Please log in."}


@router.post("/auth/mobile/reset-password/request")
async def mobile_password_reset_request(body: MobilePasswordResetRequestBody):
    mobile = _norm_mobile(body.mobile)
    generic_response = {
        "message": "If an eligible account exists, a reset code has been sent.",
    }
    user = await _verified_mobile_reset_user(mobile)
    if not user:
        return generic_response
    if user.get("status") in ("blocked", "suspended"):
        return generic_response
    cfg = await get_config()
    last = await db.otps.find_one(
        {"identifier": user["mobile"], "purpose": "mobile_password_reset"},
        sort=[("created_at", -1)],
    )
    if last:
        if (
            now().timestamp() - last.get("last_sent_ts", 0)
            < cfg["otp"]["resend_cooldown_seconds"]
        ):
            return generic_response
        if last.get("resend_count", 0) >= cfg["otp"]["resend_max"]:
            return generic_response
    try:
        code = await _issue_sms_otp(
            user["mobile"],
            "mobile_password_reset",
            user.get("name", ""),
        )
    except HTTPException:
        logger.exception("Mobile password reset OTP delivery failed for %s", user["mobile"])
        return generic_response
    await db.otps.update_one(
        {
            "identifier": user["mobile"],
            "purpose": "mobile_password_reset",
            "code_hash": _otp_hash(code),
        },
        {"$set": {"resend_count": (last.get("resend_count", 0) + 1) if last else 1}},
    )
    return generic_response


@router.post("/auth/mobile/reset-password")
async def mobile_reset_password(body: MobilePasswordResetBody):
    mobile = _norm_mobile(body.mobile)
    if not _pw_ok(body.new_password):
        raise HTTPException(400, "Password must be at least 8 characters and include letters and numbers.")
    user = await _verified_mobile_reset_user(mobile)
    if not user or user.get("status") in ("blocked", "suspended"):
        raise HTTPException(400, "Invalid or expired reset code.")
    try:
        await _verify_otp(user["mobile"], "mobile_password_reset", body.otp)
    except HTTPException as error:
        if error.status_code in (400, 429):
            raise HTTPException(400, "Invalid or expired reset code.")
        raise
    await db.users.update_one(
        {"id": user["id"]},
        {"$set": {"password_hash": hash_password(body.new_password), "updated_at": now_iso()}},
    )
    await _reset_login_attempts(user.get("email"))
    await audit_log(user["id"], "auth.mobile_password_reset", "user", user["id"])
    return {"message": "Password reset successful. Please log in."}


@router.post("/auth/change-password")
async def change_password(body: ChangePwBody, user=Depends(get_current_user)):
    full = await db.users.find_one({"id": user["id"]})
    if not full.get("password_hash") or not verify_password(body.old_password, full["password_hash"]):
        raise HTTPException(400, "Current password is incorrect.")
    if not _pw_ok(body.new_password):
        raise HTTPException(400, "Password must be at least 8 characters and include letters and numbers.")
    await db.users.update_one({"id": user["id"]},
                              {"$set": {"password_hash": hash_password(body.new_password), "updated_at": now_iso()}})
    await audit_log(user["id"], "auth.password_changed", "user", user["id"])
    return {"message": "Password changed successfully."}


@router.post("/auth/change-contact/request")
async def change_contact_request(body: ChangeContactReq, user=Depends(get_current_user)):
    if body.field not in ("email", "mobile"):
        raise HTTPException(400, "Invalid field")
    value = body.value.lower().strip() if body.field == "email" else body.value.strip()
    if body.field == "email":
        dup = await db.users.find_one({"email": value, "id": {"$ne": user["id"]}})
        if dup:
            raise HTTPException(400, "This email is already in use.")
        await _issue_otp(value, "change_email", "email", user.get("name"), email=value)
        await db.users.update_one({"id": user["id"]}, {"$set": {"pending_email": value}})
        return {"message": "Verification code sent to your new email."}
    # mobile → send a real SMS OTP via MSG91
    dupm = await db.users.find_one({"mobile": {"$in": _norm_mobile_candidates(value)},
                                    "id": {"$ne": user["id"]}})
    if dupm:
        raise HTTPException(400, "This mobile number is already in use.")
    await _issue_sms_otp(value, "change_mobile", user.get("name"))
    await db.users.update_one({"id": user["id"]}, {"$set": {"pending_mobile": value}})
    return {"message": "A verification code was sent via SMS to your new mobile number."}


@router.post("/auth/change-contact/verify")
async def change_contact_verify(body: ChangeContactVerify, user=Depends(get_current_user)):
    full = await db.users.find_one({"id": user["id"]})
    new_val = full.get(f"pending_{body.field}")
    if not new_val:
        raise HTTPException(400, "No pending change found.")
    await _verify_otp(new_val, f"change_{body.field}", body.otp)
    updates = {body.field: new_val, f"{body.field}_verified": True, f"pending_{body.field}": None, "updated_at": now_iso()}
    await db.users.update_one({"id": user["id"]}, {"$set": updates})
    await audit_log(user["id"], f"auth.{body.field}_changed", "user", user["id"])
    return {"message": f"Your {body.field} has been updated.", "value": new_val}


# ---------------- Mobile OTP (passwordless) login — MSG91 SMS ----------------
class MobileReqBody(BaseModel):
    mobile: str


class MobileVerifyBody(BaseModel):
    mobile: str
    otp: str


def _norm_mobile(m: str) -> str:
    return (m or "").strip().replace(" ", "")


@router.post("/auth/mobile/request")
async def mobile_login_request(body: MobileReqBody):
    mobile = _norm_mobile(body.mobile)
    if len(mobile) < 8:
        raise HTTPException(400, "Enter a valid mobile number (with country code, e.g. +91…).")
    user = await db.users.find_one({"mobile": mobile})
    if not user:
        raise HTTPException(404, "No account is linked to this mobile number. Please sign up or use email login.")
    _ensure_login_allowed(user)
    cfg = await get_config()
    last = await db.otps.find_one({"identifier": mobile, "purpose": "mobile_login"}, sort=[("created_at", -1)])
    if last and now().timestamp() - last.get("last_sent_ts", 0) < cfg["otp"]["resend_cooldown_seconds"]:
        raise HTTPException(429, "Please wait a few seconds before requesting another code.")
    await _issue_sms_otp(mobile, "mobile_login", user.get("name"))
    return {
        "message": "A one-time code was sent via SMS.",
        "cooldown": cfg["otp"]["resend_cooldown_seconds"],
    }


@router.post("/auth/mobile/verify")
async def mobile_login_verify(body: MobileVerifyBody):
    mobile = _norm_mobile(body.mobile)
    user = await db.users.find_one({"mobile": mobile})
    if not user:
        raise HTTPException(404, "Account not found for this mobile number.")
    _ensure_login_allowed(user)
    await _verify_otp(mobile, "mobile_login", body.otp)
    updates = {"mobile_verified": True, "updated_at": now_iso()}
    if user.get("status") == "pending_verification":
        updates["status"] = "active"
    await db.users.update_one({"id": user["id"]}, {"$set": updates})
    fresh = await db.users.find_one({"id": user["id"]})
    await audit_log(user["id"], "auth.mobile_login", "user", user["id"])
    token = create_token(user["id"], user["role"], user["email"])
    return {"token": token, "user": _public_user(fresh)}


class MobileSignupBody(BaseModel):
    mobile: str
    name: str
    role: Optional[str] = "customer"


@router.post("/auth/mobile/signup")
async def mobile_signup(body: MobileSignupBody):
    mobile = _norm_mobile(body.mobile)
    if len(mobile) < 8:
        raise HTTPException(400, "Enter a valid mobile number including country code (e.g. +91…).")
    if await db.users.find_one({"mobile": mobile}):
        raise HTTPException(400, "This mobile number is already registered. Please log in instead.")
    role = body.role if body.role in ("customer", "organizer") else "customer"
    name = (body.name or "").strip() or "Guest"
    parts = name.split(" ", 1)
    placeholder_email = f"{mobile.lstrip('+')}@mobile.eventra"
    user = {"id": gen_id("user_"), "email": placeholder_email, "password_hash": None, "role": role,
            "first_name": parts[0], "last_name": parts[1] if len(parts) > 1 else "", "name": name,
            "mobile": mobile, "mobile_verified": False, "email_verified": False, "google_linked": False,
            "status": "active", "rewards_balance": 0, "preferences": {}, "address": None,
            "created_at": now_iso(), "updated_at": now_iso()}
    await _issue_sms_otp(mobile, "mobile_login", name)
    await db.users.insert_one(user)
    await audit_log(user["id"], "auth.mobile_signup", "user", user["id"])
    return {
        "user_id": user["id"],
        "message": "Account created. Enter the OTP sent to your mobile.",
    }
