"""Unified Services Wallet: balance, transactions, Razorpay recharge, and
editable WhatsApp templates with AI moderation."""
import asyncio

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from typing import List

from core import db, gen_id, now_iso, require_roles, get_config
import payments
import wallet_service
import ai_service

router = APIRouter()

DEFAULT_TEMPLATES = {
    "booking_confirmation": {"label": "Booking confirmation", "channel": "both",
        "body": "Hi {name}, your booking for {event} is confirmed 🎉 {tickets} ticket(s). Your QR pass: {link}",
        "variables": ["name", "event", "tickets", "link"]},
    "qr_issued": {"label": "Ticket / QR issued", "channel": "both",
        "body": "Hi {name}, your entry QR for {event} is ready. Show it at the gate: {link}",
        "variables": ["name", "event", "link"]},
    "booking_modified": {"label": "Booking modification", "channel": "both",
        "body": "Hi {name}, your booking for {event} was updated. Latest details: {link}",
        "variables": ["name", "event", "link"]},
    "event_modified": {"label": "Event modification", "channel": "both",
        "body": "Update for {event}: {change}. See full details: {link}",
        "variables": ["name", "event", "change", "link"]},
    "reminder": {"label": "Event reminder", "channel": "both",
        "body": "Reminder: {event} is on {date} at {time}, {venue}. See you there! {link}",
        "variables": ["name", "event", "date", "time", "venue", "link"]},
    "cancellation": {"label": "Cancellation", "channel": "both",
        "body": "Hi {name}, we're sorry — {event} has been cancelled. Refund details: {link}",
        "variables": ["name", "event", "link"]},
    "refund": {"label": "Refund / payment communication", "channel": "both",
        "body": "Hi {name}, your refund of {amount} for {event} has been initiated. Ref: {reference}.",
        "variables": ["name", "event", "amount", "reference"]},
}


# ---------------- Wallet ----------------
@router.get("/organizer/wallet")
async def get_wallet(user=Depends(require_roles("organizer"))):
    cfg = await get_config()
    txns = await db.wallet_transactions.find({"user_id": user["id"]}, {"_id": 0}).sort("created_at", -1).to_list(200)
    return {"balance": await wallet_service.get_balance(user["id"]),
            "pricing": cfg.get("service_pricing", {}),
            "currency_symbol": cfg["currency_symbol"],
            "razorpay_enabled": payments.enabled(),
            "transactions": txns}


class RechargeBody(BaseModel):
    amount: float


@router.post("/organizer/wallet/recharge/order")
async def recharge_order(body: RechargeBody, user=Depends(require_roles("organizer"))):
    if body.amount < 100:
        raise HTTPException(400, "Minimum recharge is ₹100.")
    if body.amount > 100000:
        raise HTTPException(400, "Maximum recharge in one go is ₹1,00,000.")
    if not payments.enabled():
        await wallet_service.credit(user["id"], body.amount, "Wallet recharge (simulated)", {"mode": "simulated"})
        return {"enabled": False, "credited": True, "balance": await wallet_service.get_balance(user["id"]),
                "message": f"₹{body.amount:.0f} added to your wallet (simulated)."}
    amount = int(round(body.amount * 100))
    try:
        order = await asyncio.to_thread(payments.create_order, amount, gen_id("wrcpt_"),
                                        {"user_id": user["id"], "purpose": "wallet_recharge"})
    except Exception as e:
        raise HTTPException(503, "The payment gateway is busy right now. Please wait a few seconds and try again.")
    await db.payment_orders.insert_one({"order_id": order["id"], "user_id": user["id"], "amount": amount,
                                        "purpose": "wallet_recharge", "status": "created", "created_at": now_iso()})
    return {"enabled": True, "order_id": order["id"], "amount": amount, "currency": "INR", "key_id": payments.key_id()}


class RechargeVerify(BaseModel):
    razorpay_order_id: str
    razorpay_payment_id: str
    razorpay_signature: str


@router.post("/organizer/wallet/recharge/verify")
async def recharge_verify(body: RechargeVerify, user=Depends(require_roles("organizer"))):
    if not payments.verify_signature(body.razorpay_order_id, body.razorpay_payment_id, body.razorpay_signature):
        raise HTTPException(400, "Payment verification failed. Please try again.")
    po = await db.payment_orders.find_one({"order_id": body.razorpay_order_id, "user_id": user["id"],
                                           "purpose": "wallet_recharge"})
    if not po:
        raise HTTPException(400, "Recharge order not found.")
    if po.get("status") == "consumed":
        raise HTTPException(400, "This payment has already been processed.")
    await db.payment_orders.update_one({"order_id": body.razorpay_order_id},
                                       {"$set": {"status": "consumed", "payment_id": body.razorpay_payment_id,
                                                 "updated_at": now_iso()}})
    amount = po["amount"] / 100.0
    await wallet_service.credit(user["id"], amount, "Wallet recharge", {"payment_id": body.razorpay_payment_id})
    return {"message": f"₹{amount:.0f} added to your Services Wallet.",
            "balance": await wallet_service.get_balance(user["id"])}


# ---------------- Editable WhatsApp templates (AI moderated) ----------------
@router.get("/organizer/wa-templates")
async def wa_templates(user=Depends(require_roles("organizer"))):
    saved = await db.wa_templates.find({"user_id": user["id"]}, {"_id": 0}).to_list(20)
    saved_map = {s["type"]: s for s in saved}
    out = []
    for t, d in DEFAULT_TEMPLATES.items():
        s = saved_map.get(t)
        out.append({"type": t, "label": d["label"], "variables": d["variables"],
                    "body": (s or {}).get("body", d["body"]),
                    "moderation": (s or {}).get("moderation"), "custom": bool(s)})
    return {"templates": out}


class WATemplateBody(BaseModel):
    body: str


@router.put("/organizer/wa-templates/{ttype}")
async def save_wa_template(ttype: str, body: WATemplateBody, user=Depends(require_roles("organizer"))):
    if ttype not in DEFAULT_TEMPLATES:
        raise HTTPException(404, "Unknown template type.")
    text = (body.body or "").strip()
    if len(text) < 10:
        raise HTTPException(400, "The message is too short.")
    if len(text) > 800:
        raise HTTPException(400, "Keep the message under 800 characters.")
    mod = await ai_service.moderate_template(text, ttype, f"wamod_{user['id']}")
    if not mod.get("approved"):
        raise HTTPException(400, "This message can't be saved — " +
                            (mod.get("reason") or "it may violate WhatsApp business policy."))
    doc = {"user_id": user["id"], "type": ttype, "body": text, "moderation": mod, "updated_at": now_iso()}
    await db.wa_templates.update_one({"user_id": user["id"], "type": ttype}, {"$set": doc}, upsert=True)
    return {"message": "Template saved.", "moderation": mod, "body": text}


@router.post("/organizer/wa-templates/{ttype}/reset")
async def reset_wa_template(ttype: str, user=Depends(require_roles("organizer"))):
    if ttype not in DEFAULT_TEMPLATES:
        raise HTTPException(404, "Unknown template type.")
    await db.wa_templates.delete_one({"user_id": user["id"], "type": ttype})
    return {"message": "Reset to default.", "body": DEFAULT_TEMPLATES[ttype]["body"]}
