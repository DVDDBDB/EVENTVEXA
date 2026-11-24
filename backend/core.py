import os
import uuid
import random
import string
import logging
from datetime import datetime, timezone, timedelta
from pathlib import Path

import bcrypt
import jwt
from dotenv import load_dotenv
from fastapi import Request, HTTPException, Depends
from motor.motor_asyncio import AsyncIOMotorClient

ROOT_DIR = Path(__file__).parent
load_dotenv(ROOT_DIR / '.env')

logger = logging.getLogger("eventra")

mongo_url = os.environ['MONGO_URL']
client = AsyncIOMotorClient(mongo_url)
db = client[os.environ['DB_NAME']]

JWT_ALGORITHM = "HS256"


# ---------------- helpers ----------------
def gen_id(prefix: str = "") -> str:
    return f"{prefix}{uuid.uuid4().hex}"


def now():
    return datetime.now(timezone.utc)


def now_iso() -> str:
    return now().isoformat()


def gen_otp(n: int = 6) -> str:
    return "".join(random.choices(string.digits, k=n))


def gen_pin(n: int = 6) -> str:
    return "".join(random.choices(string.digits, k=n))


def gen_code(n: int = 6) -> str:
    return "".join(random.choices(string.ascii_uppercase + string.digits, k=n))


def clean(doc):
    """Strip Mongo _id from a doc or list of docs."""
    if doc is None:
        return None
    if isinstance(doc, list):
        return [clean(d) for d in doc]
    doc.pop("_id", None)
    return doc


# ---------------- security ----------------
def hash_password(password: str) -> str:
    return bcrypt.hashpw(password.encode("utf-8"), bcrypt.gensalt()).decode("utf-8")


def verify_password(plain: str, hashed: str) -> bool:
    try:
        return bcrypt.checkpw(plain.encode("utf-8"), hashed.encode("utf-8"))
    except Exception:
        return False


def get_jwt_secret() -> str:
    return os.environ["JWT_SECRET"]


def create_token(user_id: str, role: str, email: str) -> str:
    payload = {
        "sub": user_id,
        "role": role,
        "email": email,
        "type": "access",
        "exp": now() + timedelta(days=7),
    }
    return jwt.encode(payload, get_jwt_secret(), algorithm=JWT_ALGORITHM)


def decode_token(token: str) -> dict:
    return jwt.decode(token, get_jwt_secret(), algorithms=[JWT_ALGORITHM])


def _extract_token(request: Request):
    auth = request.headers.get("Authorization", "")
    if auth.startswith("Bearer "):
        return auth[7:]
    return request.cookies.get("access_token")


async def get_current_user(request: Request) -> dict:
    token = _extract_token(request)
    if not token:
        raise HTTPException(status_code=401, detail="Not authenticated")
    try:
        payload = decode_token(token)
    except jwt.ExpiredSignatureError:
        raise HTTPException(status_code=401, detail="Session expired")
    except jwt.InvalidTokenError:
        raise HTTPException(status_code=401, detail="Invalid token")
    user = await db.users.find_one({"id": payload["sub"]}, {"_id": 0, "password_hash": 0})
    if not user:
        raise HTTPException(status_code=401, detail="User not found")
    if user.get("status") in ("blocked", "suspended"):
        raise HTTPException(status_code=403, detail="Account blocked")
    return user


async def get_optional_user(request: Request):
    try:
        return await get_current_user(request)
    except HTTPException:
        return None


# ---------------- lifetime full access ----------------
# Accounts with every feature unlocked for life (the platform owner). Granted only on the server with
# `python scripts/grant_full_access.py <email>` (sets users.full_access), or by listing the email in
# FULL_ACCESS_EMAILS. Either way the email must be verified, so nobody can claim it by signing up first.
FULL_ACCESS_EMAILS = {e.strip().lower() for e in os.environ.get("FULL_ACCESS_EMAILS", "").split(",") if e.strip()}


def has_full_access(user) -> bool:
    if not user or not user.get("email_verified") or user.get("status") in ("blocked", "suspended"):
        return False
    return user.get("full_access") is True or (user.get("email") or "").lower() in FULL_ACCESS_EMAILS


def require_roles(*roles):
    async def _dep(user: dict = Depends(get_current_user)):
        if has_full_access(user):
            return user
        if user.get("role") not in roles:
            raise HTTPException(status_code=403, detail="You do not have access to this resource")
        return user
    return _dep


# ---------------- config (admin-managed business rules) ----------------
DEFAULT_CONFIG = {
    "currency": "INR",
    "currency_symbol": "₹",
    "gst_percent": 18.0,
    "platform_commission_percent": 5.0,
    "convenience_fee_percent": 2.5,
    "convenience_fee_flat": 20.0,
    "gateway_charge_percent": 2.0,
    "rewards": {
        "points_per_100": 2,
        "point_value": 1.0,
        "min_redeem_points": 50,
        "max_redeem_percent": 20,
        "expiry_days": 365,
        "new_user_bonus": 100,
        "enabled": True,
    },
    "otp": {
        "expiry_minutes": 10,
        "resend_cooldown_seconds": 30,
        "resend_max": 5,
        "max_attempts": 5,
    },
    "login": {"max_attempts": 5, "lockout_minutes": 15},
    "service_pricing": {
        "whatsapp_message": 0.5,
        "sms": 0.25,
        "qr_ticket": 2.0,
        "marketing_campaign": 500.0,
    },
    "settlement": {"hold_days": 3, "auto_eligible": True},
    "auto_settlement": {"enabled": True, "min_amount": 100},
    "wallet_refund": {"enabled": True, "min_amount": 100},
    "booking_fee_label": "Convenience Fee",
    "brand_name": "EventVexa",
}


async def get_config() -> dict:
    doc = await db.config.find_one({"key": "platform"}, {"_id": 0})
    cfg = dict(DEFAULT_CONFIG)
    if doc:
        for k, v in doc.items():
            if k == "key":
                continue
            if isinstance(v, dict) and isinstance(cfg.get(k), dict):
                cfg[k] = {**cfg[k], **v}
            else:
                cfg[k] = v
    return cfg


async def set_config(updates: dict, actor_id: str = None):
    await db.config.update_one({"key": "platform"}, {"$set": updates}, upsert=True)
    if actor_id:
        await audit_log(actor_id, "config.update", "config", "platform", updates)
    return await get_config()


# ---------------- audit + notifications ----------------
async def audit_log(actor_id, action, entity_type, entity_id, meta=None):
    await db.audit_logs.insert_one({
        "id": gen_id(),
        "actor_id": actor_id,
        "action": action,
        "entity_type": entity_type,
        "entity_id": entity_id,
        "meta": meta or {},
        "created_at": now_iso(),
    })


async def notify(user_id, channel, ntype, title, body, meta=None):
    """Simulated multi-channel notification (SMS/WhatsApp simulated, logged)."""
    doc = {
        "id": gen_id(),
        "user_id": user_id,
        "channel": channel,  # email | sms | whatsapp | inapp
        "type": ntype,
        "title": title,
        "body": body,
        "meta": meta or {},
        "read": False,
        "created_at": now_iso(),
    }
    await db.notifications.insert_one(doc)
    if channel in ("sms", "whatsapp"):
        logger.info(f"[SIMULATED {channel.upper()}] to user={user_id}: {title} - {body}")
    return clean(doc)


# ---------------- checker (ticket scanner) tokens ----------------
def create_checker_token(checker_id: str, name: str, organizer_id: str,
                         event_ids: list, checkpoint_ids: list) -> str:
    payload = {
        "sub": checker_id, "type": "checker", "name": name, "organizer_id": organizer_id,
        "event_ids": event_ids, "checkpoint_ids": checkpoint_ids,
        "exp": now() + timedelta(hours=18),
    }
    return jwt.encode(payload, get_jwt_secret(), algorithm=JWT_ALGORITHM)


async def get_current_checker(request: Request) -> dict:
    token = _extract_token(request)
    if not token:
        raise HTTPException(status_code=401, detail="Not authenticated as a checker")
    try:
        payload = decode_token(token)
    except jwt.ExpiredSignatureError:
        raise HTTPException(status_code=401, detail="Checker session expired. Please sign in again.")
    except jwt.InvalidTokenError:
        raise HTTPException(status_code=401, detail="Invalid checker session")
    if payload.get("type") != "checker":
        raise HTTPException(status_code=403, detail="Not a checker session")
    return payload
