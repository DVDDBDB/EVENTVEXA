import io
import base64
import json
import secrets
import asyncio
import logging
import qrcode
from datetime import datetime
from fastapi import APIRouter, Depends, HTTPException, BackgroundTasks, Request
from fastapi.responses import Response
from pydantic import BaseModel
from typing import List, Optional

from core import (db, gen_id, now_iso, get_current_user, require_roles, get_config, notify, clean, audit_log, has_full_access)
from delivery_service import deliver_tickets
from pdf_service import build_ticket_pdf
from event_utils import (
    cats,
    find_cat,
    find_occ,
    maps_link,
    occ_paid,
    occurrence_has_ended,
    public_event,
)
from routes_coupons import validate_coupon, record_redemption
import payments

router = APIRouter()
logger = logging.getLogger("eventra.booking")


def _deadline_past(deadline):
    if not deadline:
        return False
    try:
        from datetime import timezone
        d = datetime.fromisoformat(str(deadline).replace("Z", "+00:00"))
        if d.tzinfo is None:
            d = d.replace(tzinfo=timezone.utc)
        return datetime.now(timezone.utc) > d
    except Exception:
        return False


class QuoteItem(BaseModel):
    category_id: str
    qty: int


class QuoteBody(BaseModel):
    event_id: str
    occurrence_id: str
    items: List[QuoteItem]
    coupon_code: Optional[str] = None
    use_credits: bool = False


class BookBody(QuoteBody):
    payment_method_id: Optional[str] = None
    invite_token: Optional[str] = None
    razorpay_order_id: Optional[str] = None
    razorpay_payment_id: Optional[str] = None
    razorpay_signature: Optional[str] = None


def make_qr(data: str) -> str:
    img = qrcode.make(data)
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    return "data:image/png;base64," + base64.b64encode(buf.getvalue()).decode()


def _inv_no():
    return f"INV-{datetime.now():%Y%m}-{gen_id()[:6].upper()}"


async def _validate_coupon(code, base):
    if not code:
        return 0.0, None
    c = await db.coupons.find_one({"code": code.upper(), "active": True}, {"_id": 0})
    if not c:
        raise HTTPException(400, "Invalid or expired coupon.")
    if base < c.get("min_amount", 0):
        raise HTTPException(400, f"Minimum order of ₹{c.get('min_amount')} required for this coupon.")
    if c.get("usage_limit") and c.get("used_count", 0) >= c["usage_limit"]:
        raise HTTPException(400, "This coupon has reached its usage limit.")
    if c["type"] == "percent":
        disc = base * c["value"] / 100.0
        if c.get("max_discount"):
            disc = min(disc, c["max_discount"])
    else:
        disc = c["value"]
    return round(min(disc, base), 2), c


async def _compute(body, user, cfg):
    event = await db.events.find_one({"id": body.event_id}, {"_id": 0})
    if not event:
        raise HTTPException(404, "Event not available for booking.")
    occ = find_occ(event, body.occurrence_id)
    _assert_bookable(event, occ)
    dl = (event.get("deadlines") or {}).get("tickets")
    if _deadline_past(dl):
        raise HTTPException(400, "Ticket sales have closed for this event.")
    paid = occ_paid(occ)
    cat_map = {c["id"]: c for c in cats(occ)}
    line_items, subtotal, total_qty = [], 0.0, 0
    for it in body.items:
        if it.qty <= 0:
            continue
        cat = cat_map.get(it.category_id)
        if not cat:
            raise HTTPException(400, "Invalid ticket category.")
        avail = cat.get("quantity", 0) - cat.get("sold", 0)
        if it.qty > avail:
            raise HTTPException(400, f"Only {max(0, avail)} '{cat['name']}' tickets left." if avail > 0 else f"'{cat['name']}' is sold out.")
        txn_limit = cat.get("per_txn_limit") or cat.get("per_user_limit") or 10
        if it.qty > txn_limit:
            raise HTTPException(400, f"Max {txn_limit} '{cat['name']}' tickets per transaction.")
        user_limit = cat.get("per_user_limit") or 10
        already = await db.tickets.count_documents({"user_id": user["id"], "occurrence_id": occ["id"],
                                                    "category_id": cat["id"], "status": "valid"})
        if already + it.qty > user_limit:
            raise HTTPException(400, f"You can hold at most {user_limit} '{cat['name']}' tickets (you already have {already}).")
        price = cat.get("price", 0) if paid else 0
        line = price * it.qty
        subtotal += line
        total_qty += it.qty
        line_items.append({"category_id": cat["id"], "name": cat["name"], "type": cat.get("type"),
                           "unit_price": price, "qty": it.qty, "line_total": line,
                           "checkpoint_ids": cat.get("checkpoint_ids", [])})
    if not line_items:
        raise HTTPException(400, "Select at least one ticket.")
    base_result = {"event": event, "occurrence": occ, "paid": paid, "line_items": line_items,
                   "total_qty": total_qty, "currency_symbol": cfg["currency_symbol"]}
    if not paid:
        base_result.update({"subtotal": 0.0, "discount": 0.0, "coupon": None, "convenience_fee": 0.0,
                            "gst": 0.0, "credits_amount": 0.0, "credits_points": 0, "total": 0.0, "earn_points": 0})
        return base_result
    discount, coupon = await validate_coupon(body.coupon_code, body.event_id, subtotal, user["id"], [li["name"] for li in line_items])
    base = subtotal - discount
    conv_fee = round(base * cfg["convenience_fee_percent"] / 100.0 + cfg["convenience_fee_flat"], 2)
    gst = round(conv_fee * cfg["gst_percent"] / 100.0, 2)
    credits_amount, credits_points = 0.0, 0
    if body.use_credits and cfg["rewards"].get("enabled", True):
        bal = user.get("rewards_balance", 0)
        pv = cfg["rewards"]["point_value"]
        max_by_pct = base * cfg["rewards"]["max_redeem_percent"] / 100.0
        redeemable_amt = min(bal * pv, max_by_pct)
        credits_points = int(redeemable_amt / pv)
        if credits_points >= cfg["rewards"]["min_redeem_points"]:
            credits_amount = round(credits_points * pv, 2)
        else:
            credits_points = 0
    total = round(max(0.0, base + conv_fee + gst - credits_amount), 2)
    earn = int(base // 100) * cfg["rewards"]["points_per_100"] if cfg["rewards"].get("enabled", True) else 0
    base_result.update({"subtotal": round(subtotal, 2), "discount": discount, "coupon": coupon,
                        "convenience_fee": conv_fee, "gst": gst, "credits_amount": credits_amount,
                        "credits_points": credits_points, "total": total, "earn_points": earn})
    return base_result


def _assert_bookable(event, occ):
    if event.get("status") == "cancelled":
        raise HTTPException(409, "This event has been cancelled and is no longer accepting bookings.")
    if event.get("status") != "published":
        raise HTTPException(404, "Event not available for booking.")
    if not occ:
        raise HTTPException(404, "Show not found.")
    if occ.get("status") == "cancelled":
        raise HTTPException(409, "This show has been cancelled and is no longer accepting bookings.")
    if occurrence_has_ended(occ):
        raise HTTPException(410, "This event has ended and is no longer accepting bookings.")


@router.post("/bookings/quote")
async def quote(body: QuoteBody, user=Depends(require_roles("customer"))):
    cfg = await get_config()
    q = await _compute(body, user, cfg)
    q.pop("event")
    q.pop("occurrence")
    q.pop("coupon", None)
    return q


@router.get("/payments/config")
async def payments_config():
    return {"enabled": payments.enabled(), "key_id": payments.key_id(), "currency": "INR"}


@router.post("/payments/order")
async def create_payment_order(body: BookBody, user=Depends(require_roles("customer"))):
    cfg = await get_config()
    q = await _compute(body, user, cfg)
    if not q["paid"] or q["total"] <= 0:
        return {"free": True}
    if not payments.enabled():
        return {"free": False, "enabled": False}
    amount = int(round(q["total"] * 100))
    try:
        order = await asyncio.to_thread(payments.create_order, amount, gen_id("rcpt_"),
                                        {"event_id": body.event_id, "user_id": user["id"]})
    except Exception as e:
        raise HTTPException(503, "The payment gateway is busy right now. Please wait a few seconds and try again.")
    await db.payment_orders.insert_one({"order_id": order["id"], "user_id": user["id"],
                                        "event_id": body.event_id, "occurrence_id": body.occurrence_id,
                                        "amount": amount, "status": "created", "created_at": now_iso()})
    return {"free": False, "enabled": True, "order_id": order["id"], "amount": amount,
            "currency": "INR", "key_id": payments.key_id()}


@router.post("/bookings")
async def create_booking(body: BookBody, background: BackgroundTasks, user=Depends(require_roles("customer"))):
    cfg = await get_config()
    event = await db.events.find_one({"id": body.event_id}, {"_id": 0})
    if not event:
        raise HTTPException(404, "Event not available for booking.")
    occ = find_occ(event, body.occurrence_id)
    _assert_bookable(event, occ)
    mode = occ.get("mode", "public")
    invite = None
    approval = None
    guest = None
    if mode == "invite_only":
        if not body.invite_token:
            raise HTTPException(403, "This is an invite-only show. A valid invite link is required.")
        invite = await db.invites.find_one({"token": body.invite_token, "event_id": event["id"],
                                            "occurrence_id": occ["id"]})
        if invite:
            if invite.get("expires_at") and invite["expires_at"] < now_iso():
                raise HTTPException(403, "This invite link has expired.")
            if invite.get("max_uses") and invite.get("used_count", 0) >= invite["max_uses"]:
                raise HTTPException(403, "This invite link has been fully used.")
        else:
            guest = await db.guests.find_one({"token": body.invite_token, "event_id": event["id"]})
            if not guest:
                raise HTTPException(403, "Invalid invite link.")
    if mode == "approval":
        approval = await db.approval_requests.find_one({"event_id": event["id"], "occurrence_id": occ["id"],
                                                        "user_id": user["id"], "status": "approved"})
        if not approval:
            raise HTTPException(403, "Your request to attend must be approved before you can book.")
        if approval.get("expires_at") and approval["expires_at"] < now_iso():
            raise HTTPException(403, "Your approval has expired. Please request to attend again.")

    q = await _compute(body, user, cfg)
    rzp_payment_id = None
    if q["paid"] and q["total"] > 0 and payments.enabled():
        if not (body.razorpay_order_id and body.razorpay_payment_id and body.razorpay_signature):
            raise HTTPException(402, "Payment required. Please complete the Razorpay payment to confirm your booking.")
        if not payments.verify_signature(body.razorpay_order_id, body.razorpay_payment_id, body.razorpay_signature):
            raise HTTPException(400, "Payment verification failed. Please try again.")
        po = await db.payment_orders.find_one({"order_id": body.razorpay_order_id, "user_id": user["id"]})
        if not po or po.get("amount") != int(round(q["total"] * 100)):
            raise HTTPException(400, "Payment amount mismatch. Please retry your booking.")
        if po.get("status") == "consumed":
            raise HTTPException(400, "This payment has already been used for a booking.")
        await db.payment_orders.update_one({"order_id": body.razorpay_order_id},
                                           {"$set": {"status": "consumed", "payment_id": body.razorpay_payment_id, "updated_at": now_iso()}})
        rzp_payment_id = body.razorpay_payment_id
    booking_id = gen_id("bkg_")
    checkpoints = {c["id"]: c["name"] for c in event.get("checkpoints", [])}
    occ_label = occ.get("label") or f"{occ.get('city')} · {occ.get('date')}"

    for li in q["line_items"]:
        res = await db.events.update_one(
            {"id": event["id"]},
            {"$inc": {"occurrences.$[o].ticket_categories.$[c].sold": li["qty"]}},
            array_filters=[{"o.id": occ["id"]}, {"c.id": li["category_id"]}])
        if res.modified_count == 0:
            raise HTTPException(400, "Could not reserve tickets, please retry.")

    tickets = []
    for li in q["line_items"]:
        access = [checkpoints[c] for c in li.get("checkpoint_ids", []) if c in checkpoints]
        for _ in range(li["qty"]):
            code = gen_id("TKT").upper()[:16]
            payload = f"EVENTRA|{booking_id}|{code}"
            tickets.append({
                "id": gen_id("tkt_"), "booking_id": booking_id, "user_id": user["id"],
                "event_id": event["id"], "event_title": event["title"],
                "occurrence_id": occ["id"], "occurrence_label": occ_label,
                "venue": occ.get("venue"), "city": occ.get("city"), "map_link": maps_link(occ),
                "show_date": occ.get("date"), "show_time": occ.get("time"),
                "category": li["name"], "category_id": li["category_id"], "code": code,
                "qr": make_qr(payload), "status": "valid", "checked_in": False,
                "checkpoint_ids": li.get("checkpoint_ids", []), "access_checkpoints": access,
                "scans": [], "mode": mode, "holder_name": user.get("name"),
                "share_token": secrets.token_urlsafe(9), "created_at": now_iso()})
    if tickets:
        await db.tickets.insert_many([dict(t) for t in tickets])

    invoice = None
    if q["paid"]:
        if q["credits_points"] > 0:
            await db.rewards_transactions.insert_one({"id": gen_id(), "user_id": user["id"], "type": "redeem",
                                                      "reason": f"Redeemed on {event['title']}", "points": -q["credits_points"],
                                                      "status": "redeemed", "booking_id": booking_id, "created_at": now_iso()})
            await db.users.update_one({"id": user["id"]}, {"$inc": {"rewards_balance": -q["credits_points"]}})
        if q["earn_points"] > 0:
            await db.rewards_transactions.insert_one({"id": gen_id(), "user_id": user["id"], "type": "earn",
                                                      "reason": f"Booking {event['title']}", "points": q["earn_points"],
                                                      "status": "available", "booking_id": booking_id, "created_at": now_iso()})
            await db.users.update_one({"id": user["id"]}, {"$inc": {"rewards_balance": q["earn_points"]}})
        if q["coupon"]:
            await record_redemption(q["coupon"], user["id"], booking_id, q["discount"])
        invoice = {"id": gen_id("inv_"), "invoice_number": _inv_no(), "type": "ticket", "booking_id": booking_id,
                   "buyer": {"id": user["id"], "name": user.get("name"), "email": user["email"]},
                   "seller": {"id": event.get("organizer_id"), "name": "EventVexa (on behalf of organizer)"},
                   "line_items": q["line_items"], "subtotal": q["subtotal"], "discount": q["discount"],
                   "convenience_fee": q["convenience_fee"], "tax": q["gst"], "credits": q["credits_amount"],
                   "total": q["total"], "status": "paid", "txn_ref": gen_id("txn_").upper()[:14],
                   "created_at": now_iso()}
        await db.invoices.insert_one(dict(invoice))

    if invite:
        await db.invites.update_one({"id": invite["id"]}, {"$inc": {"used_count": 1}})
    if guest:
        await db.guests.update_one({"id": guest["id"]}, {"$set": {"response": {"status": "confirmed", "custom_answers": {}, "responded_at": now_iso()}, "invite_status": "responded", "updated_at": now_iso()}})
    if approval:
        await db.approval_requests.update_one({"id": approval["id"]}, {"$set": {
            "status": "paid", "payment_status": "paid", "booking_id": booking_id,
            "ticketed": True, "updated_at": now_iso()}})

    booking = {"id": booking_id, "user_id": user["id"], "event_id": event["id"], "event_title": event["title"],
               "event_banner": event.get("banner"), "occurrence_id": occ["id"], "occurrence_label": occ_label,
               "mode": mode, "city": occ.get("city"), "venue": occ.get("venue"),
               "show_date": occ.get("date"), "show_time": occ.get("time"),
               "event_timezone": occ.get("timezone"), "end_date": occ.get("end_date"),
               "end_time": occ.get("end_time"), "ends_at": occ.get("ends_at"),
               "line_items": q["line_items"], "subtotal": q["subtotal"], "discount": q["discount"],
               "convenience_fee": q["convenience_fee"], "gst": q["gst"], "credits_amount": q["credits_amount"],
               "total": q["total"], "paid": q["paid"], "status": "confirmed",
               "payment_status": "paid" if q["paid"] else "free",
               "payment_method_id": body.payment_method_id,
               "razorpay_payment_id": rzp_payment_id, "razorpay_order_id": body.razorpay_order_id if rzp_payment_id else None,
               "invoice_id": (invoice or {}).get("id"), "invoice_number": (invoice or {}).get("invoice_number"),
               "ticket_count": len(tickets), "earned_points": q["earn_points"], "created_at": now_iso()}
    await db.bookings.insert_one(dict(booking))
    await audit_log(user["id"], "booking.created", "booking", booking_id, {"total": q["total"], "mode": mode})
    await notify(user["id"], "inapp", "booking", "Booking confirmed",
                 f"Your booking for {event['title']} ({occ_label}) is confirmed. {len(tickets)} ticket(s).",
                 {"booking_id": booking_id, "event_id": event["id"]})
    # Generate branded PDF ticket, email it (Resend) + WhatsApp notify — off the request path.
    background.add_task(deliver_tickets, booking_id)
    booking["tickets"] = clean(tickets)
    booking["invoice"] = clean(invoice) if invoice else None
    return booking


def _wh_entity(payload: dict) -> dict:
    p = payload.get("payload") or {}
    for k in ("payment", "refund", "order"):
        if isinstance(p.get(k), dict):
            return p[k].get("entity", {}) or {}
    return {}


async def _handle_webhook(event: str, entity: dict):
    if event == "payment.captured":
        oid, pid = entity.get("order_id"), entity.get("id")
        if oid:
            await db.payment_orders.update_one({"order_id": oid}, {"$set": {"webhook_status": "captured", "payment_id": pid, "captured_at": now_iso()}})
            await db.bookings.update_one({"razorpay_order_id": oid}, {"$set": {"payment_status": "paid"}})
    elif event == "payment.failed":
        oid = entity.get("order_id")
        if oid:
            await db.payment_orders.update_one({"order_id": oid}, {"$set": {"webhook_status": "failed", "updated_at": now_iso()}})
    elif event in ("refund.created", "refund.processed"):
        pid = entity.get("payment_id")
        if pid:
            b = await db.bookings.find_one({"razorpay_payment_id": pid}, {"_id": 0})
            if b and b.get("status") != "refunded":
                await db.bookings.update_one({"id": b["id"]}, {"$set": {"status": "refunded", "payment_status": "refunded", "refunded_at": now_iso()}})
                await notify(b["user_id"], "inapp", "booking", "Refund processed", f"Your payment for {b.get('event_title', 'your booking')} has been refunded.")


@router.post("/payments/webhook")
async def razorpay_webhook(request: Request):
    """Razorpay webhook for out-of-band reconciliation (payment.captured/failed, refunds).
    Verifies X-Razorpay-Signature with RAZORPAY_WEBHOOK_SECRET; idempotent."""
    raw = await request.body()
    if not payments.webhook_enabled():
        raise HTTPException(503, "Webhook is not configured.")
    if not payments.verify_webhook_signature(raw, request.headers.get("X-Razorpay-Signature", "")):
        raise HTTPException(400, "Invalid webhook signature.")
    try:
        payload = json.loads(raw)
    except Exception:
        raise HTTPException(400, "Invalid webhook payload.")
    event = payload.get("event", "")
    entity = _wh_entity(payload)
    dedupe = f"{event}:{entity.get('id', '')}"
    if await db.razorpay_webhooks.find_one({"key": dedupe}):
        return {"status": "duplicate"}
    await db.razorpay_webhooks.insert_one({"key": dedupe, "event": event, "created_at": now_iso()})
    await _handle_webhook(event, entity)
    return {"status": "ok"}


@router.get("/bookings")
async def my_bookings(status: Optional[str] = None, user=Depends(get_current_user)):
    bookings = await db.bookings.find({"user_id": user["id"]}, {"_id": 0}).sort("created_at", -1).to_list(200)
    await _add_booking_event_status(bookings)
    for b in bookings:
        if b["status"] in ("cancelled", "refunded"):
            b["group"] = b["status"]
        elif b.get("event_lifecycle_status") == "cancelled":
            b["group"] = "cancelled"
        elif b.get("event_lifecycle_status") == "completed":
            b["group"] = "completed"
        else:
            b["group"] = "upcoming"
    if status:
        bookings = [b for b in bookings if b["group"] == status]
    return {"bookings": bookings}


@router.get("/bookings/{booking_id}/ticket.pdf")
async def booking_ticket_pdf(booking_id: str, user=Depends(get_current_user)):
    b = await db.bookings.find_one({"id": booking_id, "user_id": user["id"]}, {"_id": 0})
    if not b:
        raise HTTPException(404, "Booking not found")
    tickets = await db.tickets.find({"booking_id": booking_id}, {"_id": 0}).to_list(50)
    pdf = build_ticket_pdf(b, tickets)
    fn = f"EventVexa-Ticket-{(b.get('event_title') or 'event')[:24]}.pdf".replace(" ", "_")
    return Response(content=pdf, media_type="application/pdf",
                    headers={"Content-Disposition": f'attachment; filename="{fn}"'})


@router.get("/bookings/{booking_id}")
async def booking_detail(booking_id: str, user=Depends(get_current_user)):
    b = await db.bookings.find_one({"id": booking_id, "user_id": user["id"]}, {"_id": 0})
    if not b:
        raise HTTPException(404, "Booking not found")
    b["tickets"] = await db.tickets.find({"booking_id": booking_id}, {"_id": 0}).to_list(50)
    b["invoice"] = await db.invoices.find_one({"id": b.get("invoice_id")}, {"_id": 0}) if b.get("invoice_id") else None
    await _add_booking_event_status([b])
    return b


async def _add_booking_event_status(bookings):
    event_ids = list({b.get("event_id") for b in bookings if b.get("event_id")})
    events = await db.events.find({"id": {"$in": event_ids}}, {"_id": 0}).to_list(len(event_ids))
    event_map = {event["id"]: event for event in events}
    for booking in bookings:
        event = event_map.get(booking.get("event_id"))
        occurrence = find_occ(event, booking.get("occurrence_id")) if event else None
        lifecycle = "upcoming"
        if event and event.get("status") == "cancelled":
            lifecycle = "cancelled"
        elif occurrence and occurrence.get("status") == "cancelled":
            lifecycle = "cancelled"
        elif occurrence and occurrence_has_ended(occurrence):
            lifecycle = "completed"
        elif occurrence_has_ended(booking):
            lifecycle = "completed"
        booking["event_lifecycle_status"] = lifecycle
        booking["event_status_label"] = {
            "cancelled": "Event Cancelled",
            "completed": "Event Completed",
        }.get(lifecycle)


@router.post("/bookings/{booking_id}/cancel")
async def cancel_booking(booking_id: str, user=Depends(get_current_user)):
    b = await db.bookings.find_one({"id": booking_id, "user_id": user["id"]})
    if not b:
        raise HTTPException(404, "Booking not found")
    if b["status"] != "confirmed":
        raise HTTPException(400, "This booking cannot be cancelled.")
    for li in b["line_items"]:
        await db.events.update_one(
            {"id": b["event_id"]},
            {"$inc": {"occurrences.$[o].ticket_categories.$[c].sold": -li["qty"]}},
            array_filters=[{"o.id": b.get("occurrence_id")}, {"c.id": li["category_id"]}])
    await db.tickets.update_many({"booking_id": booking_id}, {"$set": {"status": "cancelled"}})
    if b.get("earned_points"):
        await db.users.update_one({"id": user["id"]}, {"$inc": {"rewards_balance": -b["earned_points"]}})
        await db.rewards_transactions.insert_one({"id": gen_id(), "user_id": user["id"], "type": "reversal",
                                                  "reason": "Booking cancelled", "points": -b["earned_points"],
                                                  "status": "reversed", "booking_id": booking_id, "created_at": now_iso()})
    if b.get("credits_amount", 0) > 0:
        cfg = await get_config()
        pts = int(b["credits_amount"] / cfg["rewards"]["point_value"])
        await db.users.update_one({"id": user["id"]}, {"$inc": {"rewards_balance": pts}})
        await db.rewards_transactions.insert_one({"id": gen_id(), "user_id": user["id"], "type": "refund",
                                                  "reason": "Credits refunded on cancellation", "points": pts,
                                                  "status": "available", "booking_id": booking_id, "created_at": now_iso()})
    refund_no = None
    if b.get("paid") and b.get("total", 0) > 0:
        refund = {"id": gen_id("inv_"), "invoice_number": _inv_no(), "type": "refund", "booking_id": booking_id,
                  "buyer": {"id": user["id"], "name": user.get("name"), "email": user["email"]},
                  "line_items": b["line_items"], "subtotal": b["subtotal"], "total": -b["total"], "status": "refunded",
                  "txn_ref": gen_id("rfn_").upper()[:14], "created_at": now_iso()}
        await db.invoices.insert_one(dict(refund))
        refund_no = refund["invoice_number"]
    rzp_refund_id = None
    if b.get("paid") and b.get("razorpay_payment_id") and payments.enabled():
        try:
            rf = await asyncio.to_thread(payments.refund, b["razorpay_payment_id"], int(round(b.get("total", 0) * 100)))
            rzp_refund_id = rf.get("id")
        except Exception as e:
            logger.error(f"Razorpay refund failed for {booking_id}: {e}")
    await db.bookings.update_one({"id": booking_id}, {"$set": {"status": "refunded", "payment_status": "refunded",
                                                               "refund_invoice": refund_no, "razorpay_refund_id": rzp_refund_id}})
    await notify(user["id"], "whatsapp", "refund", "Booking cancelled",
                 f"Your booking for {b['event_title']} was cancelled.")
    return {"message": "Booking cancelled and refund initiated.", "refund_invoice": refund_no}


@router.get("/tickets")
async def my_tickets(user=Depends(get_current_user)):
    return {"tickets": await db.tickets.find({"user_id": user["id"]}, {"_id": 0}).sort("created_at", -1).to_list(200)}


@router.get("/tickets/{ticket_id}")
async def ticket_detail(ticket_id: str, user=Depends(get_current_user)):
    t = await db.tickets.find_one({"id": ticket_id, "user_id": user["id"]}, {"_id": 0})
    if not t:
        raise HTTPException(404, "Ticket not found")
    return t


@router.get("/t/{share_token}")
async def public_ticket(share_token: str):
    t = await db.tickets.find_one({"share_token": share_token}, {"_id": 0})
    if not t:
        raise HTTPException(404, "Ticket not found or link expired.")
    return {"event_title": t.get("event_title"), "occurrence_label": t.get("occurrence_label"),
            "category": t.get("category"), "code": t.get("code"), "qr": t.get("qr"),
            "status": t.get("status"), "checked_in": t.get("checked_in"), "venue": t.get("venue"),
            "city": t.get("city"), "show_date": t.get("show_date"), "show_time": t.get("show_time"),
            "access_checkpoints": t.get("access_checkpoints", []), "holder_name": t.get("holder_name")}


# ---------------- Waitlist ----------------
class WaitlistBody(BaseModel):
    event_id: str
    occurrence_id: str
    category_id: str
    qty: int = 1


@router.post("/waitlist")
async def join_waitlist(body: WaitlistBody, user=Depends(require_roles("customer"))):
    event = await db.events.find_one({"id": body.event_id}, {"_id": 0})
    if not event:
        raise HTTPException(404, "Event not found")
    occ = find_occ(event, body.occurrence_id)
    _assert_bookable(event, occ)
    cat = find_cat(occ, body.category_id) if occ else None
    if not cat or not cat.get("waitlist_enabled"):
        raise HTTPException(400, "Waitlist is not available for this ticket.")
    existing = await db.waitlists.find_one({"user_id": user["id"], "occurrence_id": occ["id"],
                                            "category_id": cat["id"], "status": "waiting"})
    if existing:
        return {"message": "You're already on the waitlist. We'll notify you if a spot opens up."}
    await db.waitlists.insert_one({"id": gen_id("wl_"), "user_id": user["id"], "user_name": user.get("name"),
                                   "user_email": user["email"], "event_id": event["id"], "event_title": event["title"],
                                   "occurrence_id": occ["id"], "occurrence_label": occ.get("label") or occ.get("date"),
                                   "category_id": cat["id"], "category_name": cat["name"], "qty": body.qty,
                                   "status": "waiting", "created_at": now_iso()})
    await notify(user["id"], "email", "waitlist", "You're on the waitlist",
                 f"You joined the waitlist for {cat['name']} · {event['title']}. We'll email you if a spot opens.")
    return {"message": "Added to the waitlist. We'll notify you if a spot opens up."}


# ---------------- Invite (public link) ----------------
@router.get("/invite/{token}")
async def invite_info(token: str):
    inv = await db.invites.find_one({"token": token}, {"_id": 0})
    if not inv:
        raise HTTPException(404, "Invite not found.")
    event = await db.events.find_one({"id": inv["event_id"], "status": "published"}, {"_id": 0})
    if not event:
        raise HTTPException(404, "Event no longer available.")
    occ = find_occ(event, inv["occurrence_id"])
    if not occ:
        raise HTTPException(404, "Show no longer available.")
    valid = True
    reason = None
    if inv.get("expires_at") and inv["expires_at"] < now_iso():
        valid, reason = False, "This invite link has expired."
    elif inv.get("max_uses") and inv.get("used_count", 0) >= inv["max_uses"]:
        valid, reason = False, "This invite link has been fully used."
    out = public_event(event)
    return {"event": out, "occurrence": occ, "requires_payment": occ_paid(occ),
            "valid": valid, "reason": reason, "token": token}


# ---------------- Approval requests (customer) ----------------
class ApprovalBody(BaseModel):
    event_id: str
    occurrence_id: str
    qty: int = 1
    note: Optional[str] = None


@router.post("/approval-request")
async def request_approval(body: ApprovalBody, user=Depends(require_roles("customer"))):
    event = await db.events.find_one({"id": body.event_id}, {"_id": 0})
    if not event:
        raise HTTPException(404, "Event not found")
    occ = find_occ(event, body.occurrence_id)
    _assert_bookable(event, occ)
    if not occ or occ.get("mode") != "approval":
        raise HTTPException(400, "This show does not require approval.")
    existing = await db.approval_requests.find_one({"event_id": event["id"], "occurrence_id": occ["id"],
                                                    "user_id": user["id"], "status": {"$in": ["pending", "approved"]}})
    if existing:
        return {"message": "Your request is already submitted.", "status": existing["status"]}
    doc = {"id": gen_id("apr_"), "event_id": event["id"], "event_title": event["title"],
           "occurrence_id": occ["id"], "occurrence_label": occ.get("label") or occ.get("date"),
           "organizer_id": event["organizer_id"], "user_id": user["id"], "user_name": user.get("name"),
           "user_email": user["email"], "qty": body.qty, "note": body.note, "status": "pending",
           "created_at": now_iso(), "updated_at": now_iso()}
    await db.approval_requests.insert_one(dict(doc))
    await notify(event["organizer_id"], "inapp", "approval", "New attendance request",
                 f"{user.get('name')} requested to attend {event['title']}.")
    return {"message": "Request submitted. You'll be notified once the organizer approves.", "status": "pending"}


@router.get("/approval-request")
async def my_approval(event_id: str, occurrence_id: str, user=Depends(require_roles("customer"))):
    r = await db.approval_requests.find_one({"event_id": event_id, "occurrence_id": occurrence_id,
                                             "user_id": user["id"]}, {"_id": 0}, sort=[("created_at", -1)])
    return {"request": r}


@router.get("/rewards")
async def rewards(user=Depends(get_current_user)):
    txns = await db.rewards_transactions.find({"user_id": user["id"]}, {"_id": 0}).sort("created_at", -1).to_list(200)
    earned = sum(t["points"] for t in txns if t["type"] == "earn")
    redeemed = sum(-t["points"] for t in txns if t["type"] == "redeem")
    cfg = await get_config()
    return {"balance": user.get("rewards_balance", 0), "earned": earned, "redeemed": redeemed,
            "point_value": cfg["rewards"]["point_value"], "config": cfg["rewards"], "transactions": txns}


@router.get("/invoices")
async def my_invoices(user=Depends(get_current_user)):
    q = {"buyer.id": user["id"]} if user["role"] == "customer" else {"seller.id": user["id"]}
    return {"invoices": await db.invoices.find(q, {"_id": 0}).sort("created_at", -1).to_list(300)}


@router.get("/invoices/{invoice_id}")
async def invoice_detail(invoice_id: str, user=Depends(get_current_user)):
    inv = await db.invoices.find_one({"id": invoice_id}, {"_id": 0})
    if not inv:
        raise HTTPException(404, "Invoice not found")
    if user["role"] != "admin" and not has_full_access(user) and inv.get("buyer", {}).get("id") != user["id"] and inv.get("seller", {}).get("id") != user["id"]:
        raise HTTPException(403, "Not allowed")
    return inv


class CouponValidate(BaseModel):
    code: str
    amount: float


@router.post("/coupons/validate")
async def coupon_validate_endpoint(body: CouponValidate, user=Depends(get_current_user)):
    disc, c = await _validate_coupon(body.code, body.amount)
    return {"valid": True, "discount": disc, "code": c["code"], "description": c.get("description")}
