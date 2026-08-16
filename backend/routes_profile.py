from fastapi import APIRouter, HTTPException, Depends
from pydantic import BaseModel
from typing import Optional

from core import db, gen_id, now_iso, get_current_user, audit_log, clean

router = APIRouter()


class ProfileUpdate(BaseModel):
    first_name: Optional[str] = None
    last_name: Optional[str] = None
    profile_picture: Optional[str] = None
    address: Optional[dict] = None
    preferences: Optional[dict] = None
    mobile: Optional[str] = None


class PaymentMethodBody(BaseModel):
    type: str  # card | upi
    card_number: Optional[str] = None
    card_holder: Optional[str] = None
    expiry: Optional[str] = None
    upi_id: Optional[str] = None


def _detect_brand(num: str) -> str:
    num = (num or "").replace(" ", "")
    if num.startswith("4"):
        return "Visa"
    if num[:2] in ("51", "52", "53", "54", "55"):
        return "Mastercard"
    if num.startswith(("34", "37")):
        return "Amex"
    if num.startswith("6"):
        return "RuPay"
    return "Card"


@router.get("/account/profile")
async def get_profile(user=Depends(get_current_user)):
    return user


@router.put("/account/profile")
async def update_profile(body: ProfileUpdate, user=Depends(get_current_user)):
    updates = {k: v for k, v in body.model_dump().items() if v is not None}
    if "first_name" in updates or "last_name" in updates:
        fn = updates.get("first_name", user.get("first_name") or "")
        ln = updates.get("last_name", user.get("last_name") or "")
        updates["name"] = f"{fn} {ln}".strip()
    updates["updated_at"] = now_iso()
    await db.users.update_one({"id": user["id"]}, {"$set": updates})
    await audit_log(user["id"], "profile.update", "user", user["id"], list(updates.keys()))
    fresh = await db.users.find_one({"id": user["id"]}, {"_id": 0, "password_hash": 0})
    return fresh


@router.get("/account/security")
async def security(user=Depends(get_current_user)):
    logs = await db.audit_logs.find({"actor_id": user["id"],
                                     "action": {"$regex": "^auth"}}, {"_id": 0}).sort("created_at", -1).to_list(15)
    full = await db.users.find_one({"id": user["id"]}, {"_id": 0, "password_hash": 0})
    return {
        "email": user["email"], "email_verified": user.get("email_verified", False),
        "mobile": user.get("mobile"), "mobile_verified": user.get("mobile_verified", False),
        "google_linked": user.get("google_linked", False),
        "has_password": bool((await db.users.find_one({"id": user["id"]})).get("password_hash")),
        "login_methods": [m for m, on in [("Password", bool((await db.users.find_one({"id": user['id']})).get('password_hash'))),
                                           ("Google", user.get("google_linked"))] if on],
        "recent_activity": logs,
    }


@router.get("/account/payment-methods")
async def list_pms(user=Depends(get_current_user)):
    pms = await db.payment_methods.find({"user_id": user["id"], "status": {"$ne": "removed"}}, {"_id": 0}).to_list(50)
    return pms


@router.post("/account/payment-methods")
async def add_pm(body: PaymentMethodBody, user=Depends(get_current_user)):
    if body.type == "card":
        if not body.card_number or len(body.card_number.replace(" ", "")) < 12:
            raise HTTPException(400, "Enter a valid card number.")
        last4 = body.card_number.replace(" ", "")[-4:]
        pm = {"id": gen_id("pm_"), "user_id": user["id"], "type": "card", "brand": _detect_brand(body.card_number),
              "last4": last4, "holder": body.card_holder, "expiry": body.expiry,
              "token": gen_id("tok_"), "label": f"{_detect_brand(body.card_number)} •••• {last4}",
              "status": "pending", "is_default": False, "created_at": now_iso()}
    elif body.type == "upi":
        if not body.upi_id or "@" not in body.upi_id:
            raise HTTPException(400, "Enter a valid UPI ID.")
        masked = body.upi_id.split("@")[0][:3] + "•••@" + body.upi_id.split("@")[1]
        pm = {"id": gen_id("pm_"), "user_id": user["id"], "type": "upi", "vpa_masked": masked,
              "token": gen_id("tok_"), "label": masked, "status": "pending", "is_default": False,
              "created_at": now_iso()}
    else:
        raise HTTPException(400, "Unsupported payment type.")
    existing = await db.payment_methods.count_documents({"user_id": user["id"], "status": {"$ne": "removed"}})
    if existing == 0:
        pm["is_default"] = True
    await db.payment_methods.insert_one(pm)
    return clean(pm)


@router.post("/account/payment-methods/{pm_id}/verify")
async def verify_pm(pm_id: str, user=Depends(get_current_user)):
    pm = await db.payment_methods.find_one({"id": pm_id, "user_id": user["id"]})
    if not pm:
        raise HTTPException(404, "Payment method not found")
    await db.payment_methods.update_one({"id": pm_id}, {"$set": {"status": "verified"}})
    return {"message": "Payment method verified.", "status": "verified"}


@router.post("/account/payment-methods/{pm_id}/default")
async def default_pm(pm_id: str, user=Depends(get_current_user)):
    pm = await db.payment_methods.find_one({"id": pm_id, "user_id": user["id"]})
    if not pm:
        raise HTTPException(404, "Payment method not found")
    await db.payment_methods.update_many({"user_id": user["id"]}, {"$set": {"is_default": False}})
    await db.payment_methods.update_one({"id": pm_id}, {"$set": {"is_default": True}})
    return {"message": "Default payment method updated."}


@router.delete("/account/payment-methods/{pm_id}")
async def remove_pm(pm_id: str, user=Depends(get_current_user)):
    pm = await db.payment_methods.find_one({"id": pm_id, "user_id": user["id"]})
    if not pm:
        raise HTTPException(404, "Payment method not found")
    await db.payment_methods.update_one({"id": pm_id}, {"$set": {"status": "removed", "is_default": False}})
    return {"message": "Payment method removed."}
