import io
import base64
import qrcode
from datetime import datetime
from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from typing import List, Optional

from core import (db, gen_id, now_iso, get_current_user, require_roles, get_config, notify, clean, audit_log)
from email_service import send_generic_email

router = APIRouter()


class QuoteItem(BaseModel):
    category_id: str
    qty: int


class QuoteBody(BaseModel):
    event_id: str
    show_id: Optional[str] = None
    items: List[QuoteItem]
    coupon_code: Optional[str] = None
    use_credits: bool = False


class BookBody(QuoteBody):
    payment_method_id: Optional[str] = None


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
    if not event or event["status"] != "published":
        raise HTTPException(404, "Event not available for booking.")
    cat_map = {c["id"]: c for c in event.get("ticket_categories", [])}
    line_items, subtotal = [], 0.0
    for it in body.items:
        if it.qty <= 0:
            continue
        cat = cat_map.get(it.category_id)
        if not cat:
            raise HTTPException(400, "Invalid ticket category.")
        avail = cat.get("quantity", 0) - cat.get("sold", 0)
        if it.qty > avail:
            raise HTTPException(400, f"Only {avail} '{cat['name']}' tickets left.")
        limit = cat.get("per_user_limit") or 10
        if it.qty > limit:
            raise HTTPException(400, f"Max {limit} '{cat['name']}' tickets per booking.")
        price = 0 if event.get("is_free") else cat.get("price", 0)
        line = price * it.qty
        subtotal += line
        line_items.append({"category_id": it.category_id, "name": cat["name"], "type": cat.get("type"),
                           "unit_price": price, "qty": it.qty, "line_total": line})
    if not line_items:
        raise HTTPException(400, "Select at least one ticket.")
    discount, coupon = await _validate_coupon(body.coupon_code, subtotal)
    base = subtotal - discount
    conv_fee = 0.0 if event.get("is_free") else round(base * cfg["convenience_fee_percent"] / 100.0 + cfg["convenience_fee_flat"], 2)
    gst = round(conv_fee * cfg["gst_percent"] / 100.0, 2)
    credits_amount = 0.0
    credits_points = 0
    if body.use_credits and cfg["rewards"].get("enabled", True) and not event.get("is_free"):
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
    return {
        "event": event, "line_items": line_items, "subtotal": round(subtotal, 2),
        "discount": discount, "coupon": coupon, "convenience_fee": conv_fee, "gst": gst,
        "credits_amount": credits_amount, "credits_points": credits_points, "total": total,
        "earn_points": earn, "currency_symbol": cfg["currency_symbol"],
    }


@router.post("/bookings/quote")
async def quote(body: QuoteBody, user=Depends(require_roles("customer"))):
    cfg = await get_config()
    q = await _compute(body, user, cfg)
    q.pop("event")
    q.pop("coupon", None)
    return q


@router.post("/bookings")
async def create_booking(body: BookBody, user=Depends(require_roles("customer"))):
    cfg = await get_config()
    q = await _compute(body, user, cfg)
    event = q["event"]
    # decrement stock
    for li in q["line_items"]:
        res = await db.events.update_one(
            {"id": event["id"], "ticket_categories.id": li["category_id"]},
            {"$inc": {"ticket_categories.$.sold": li["qty"]}})
        if res.modified_count == 0:
            raise HTTPException(400, "Could not reserve tickets, please retry.")
    booking_id = gen_id("bkg_")
    # tickets
    tickets = []
    show = (event.get("shows") or [{}])[0]
    for li in q["line_items"]:
        for _ in range(li["qty"]):
            code = gen_id("TKT").upper()[:16]
            payload = f"EVENTRA|{booking_id}|{code}"
            t = {"id": gen_id("tkt_"), "booking_id": booking_id, "user_id": user["id"],
                 "event_id": event["id"], "event_title": event["title"], "venue": event.get("venue"),
                 "city": event.get("city"), "show_date": show.get("date"), "show_time": show.get("time"),
                 "category": li["name"], "code": code, "qr": make_qr(payload), "status": "valid",
                 "checked_in": False, "created_at": now_iso()}
            tickets.append(t)
    if tickets:
        await db.tickets.insert_many([dict(t) for t in tickets])
    # rewards: redeem then earn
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
        await db.coupons.update_one({"code": q["coupon"]["code"]}, {"$inc": {"used_count": 1}})
    # invoice
    invoice = {"id": gen_id("inv_"), "invoice_number": _inv_no(), "type": "ticket", "booking_id": booking_id,
               "buyer": {"id": user["id"], "name": user.get("name"), "email": user["email"]},
               "seller": {"id": event.get("organizer_id"), "name": "Eventra (on behalf of organizer)"},
               "line_items": q["line_items"], "subtotal": q["subtotal"], "discount": q["discount"],
               "convenience_fee": q["convenience_fee"], "tax": q["gst"], "credits": q["credits_amount"],
               "total": q["total"], "status": "paid", "txn_ref": gen_id("txn_").upper()[:14],
               "created_at": now_iso()}
    await db.invoices.insert_one(dict(invoice))
    booking = {"id": booking_id, "user_id": user["id"], "event_id": event["id"], "event_title": event["title"],
               "event_banner": event.get("banner"), "city": event.get("city"), "venue": event.get("venue"),
               "show_date": show.get("date"), "show_time": show.get("time"),
               "line_items": q["line_items"], "subtotal": q["subtotal"], "discount": q["discount"],
               "convenience_fee": q["convenience_fee"], "gst": q["gst"], "credits_amount": q["credits_amount"],
               "total": q["total"], "status": "confirmed", "payment_status": "paid",
               "payment_method_id": body.payment_method_id, "invoice_id": invoice["id"],
               "invoice_number": invoice["invoice_number"], "ticket_count": len(tickets),
               "earned_points": q["earn_points"], "created_at": now_iso()}
    await db.bookings.insert_one(dict(booking))
    await audit_log(user["id"], "booking.created", "booking", booking_id, {"total": q["total"]})
    await notify(user["id"], "whatsapp", "booking", "Booking confirmed",
                 f"Your booking for {event['title']} is confirmed. {len(tickets)} ticket(s).")
    await send_generic_email(user["email"], user.get("name"), "Your tickets are confirmed",
                             [f"Booking for {event['title']} is confirmed.",
                              f"Tickets: {len(tickets)}. Total paid: ₹{q['total']}.",
                              f"Invoice: {invoice['invoice_number']}. Show your QR ticket at the venue."])
    booking["tickets"] = clean(tickets)
    booking["invoice"] = clean(invoice)
    return booking


@router.get("/bookings")
async def my_bookings(status: Optional[str] = None, user=Depends(get_current_user)):
    q = {"user_id": user["id"]}
    bookings = await db.bookings.find(q, {"_id": 0}).sort("created_at", -1).to_list(200)
    today = now_iso()[:10]
    for b in bookings:
        if b["status"] in ("cancelled", "refunded"):
            b["group"] = b["status"]
        elif (b.get("show_date") or "9999") >= today:
            b["group"] = "upcoming"
        else:
            b["group"] = "completed"
    if status:
        bookings = [b for b in bookings if b["group"] == status]
    return {"bookings": bookings}


@router.get("/bookings/{booking_id}")
async def booking_detail(booking_id: str, user=Depends(get_current_user)):
    b = await db.bookings.find_one({"id": booking_id, "user_id": user["id"]}, {"_id": 0})
    if not b:
        raise HTTPException(404, "Booking not found")
    b["tickets"] = await db.tickets.find({"booking_id": booking_id}, {"_id": 0}).to_list(50)
    b["invoice"] = await db.invoices.find_one({"id": b.get("invoice_id")}, {"_id": 0})
    return b


@router.post("/bookings/{booking_id}/cancel")
async def cancel_booking(booking_id: str, user=Depends(get_current_user)):
    b = await db.bookings.find_one({"id": booking_id, "user_id": user["id"]})
    if not b:
        raise HTTPException(404, "Booking not found")
    if b["status"] != "confirmed":
        raise HTTPException(400, "This booking cannot be cancelled.")
    event = await db.events.find_one({"id": b["event_id"]}, {"_id": 0})
    if event:
        for li in b["line_items"]:
            await db.events.update_one({"id": event["id"], "ticket_categories.id": li["category_id"]},
                                       {"$inc": {"ticket_categories.$.sold": -li["qty"]}})
    await db.tickets.update_many({"booking_id": booking_id}, {"$set": {"status": "cancelled"}})
    # reverse rewards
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
    refund = {"id": gen_id("inv_"), "invoice_number": _inv_no(), "type": "refund", "booking_id": booking_id,
              "buyer": {"id": user["id"], "name": user.get("name"), "email": user["email"]},
              "line_items": b["line_items"], "subtotal": b["subtotal"], "total": -b["total"], "status": "refunded",
              "txn_ref": gen_id("rfn_").upper()[:14], "created_at": now_iso()}
    await db.invoices.insert_one(dict(refund))
    await db.bookings.update_one({"id": booking_id}, {"$set": {"status": "refunded", "payment_status": "refunded",
                                                               "refund_invoice": refund["invoice_number"]}})
    await notify(user["id"], "whatsapp", "refund", "Booking cancelled",
                 f"Your booking for {b['event_title']} was cancelled and refund initiated.")
    return {"message": "Booking cancelled and refund initiated.", "refund_invoice": refund["invoice_number"]}


@router.get("/tickets")
async def my_tickets(user=Depends(get_current_user)):
    return {"tickets": await db.tickets.find({"user_id": user["id"]}, {"_id": 0}).sort("created_at", -1).to_list(200)}


@router.get("/invoices")
async def my_invoices(user=Depends(get_current_user)):
    q = {"buyer.id": user["id"]} if user["role"] == "customer" else {"seller.id": user["id"]}
    return {"invoices": await db.invoices.find(q, {"_id": 0}).sort("created_at", -1).to_list(300)}


@router.get("/invoices/{invoice_id}")
async def invoice_detail(invoice_id: str, user=Depends(get_current_user)):
    inv = await db.invoices.find_one({"id": invoice_id}, {"_id": 0})
    if not inv:
        raise HTTPException(404, "Invoice not found")
    if user["role"] != "admin" and inv.get("buyer", {}).get("id") != user["id"] and inv.get("seller", {}).get("id") != user["id"]:
        raise HTTPException(403, "Not allowed")
    return inv


@router.get("/rewards")
async def rewards(user=Depends(get_current_user)):
    txns = await db.rewards_transactions.find({"user_id": user["id"]}, {"_id": 0}).sort("created_at", -1).to_list(200)
    earned = sum(t["points"] for t in txns if t["type"] == "earn")
    redeemed = sum(-t["points"] for t in txns if t["type"] == "redeem")
    cfg = await get_config()
    return {"balance": user.get("rewards_balance", 0), "earned": earned, "redeemed": redeemed,
            "point_value": cfg["rewards"]["point_value"], "config": cfg["rewards"], "transactions": txns}


class CouponValidate(BaseModel):
    code: str
    amount: float


@router.post("/coupons/validate")
async def validate_coupon(body: CouponValidate, user=Depends(get_current_user)):
    disc, c = await _validate_coupon(body.code, body.amount)
    return {"valid": True, "discount": disc, "code": c["code"], "description": c.get("description")}
