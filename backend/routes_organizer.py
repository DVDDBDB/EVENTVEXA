from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from typing import Optional, List

from core import (db, gen_id, now_iso, require_roles, get_config, audit_log, notify, clean)

router = APIRouter()


# ---------------- KYC ----------------
class KYCBody(BaseModel):
    personal_name: Optional[str] = None
    company_name: Optional[str] = None
    business_type: Optional[str] = None
    registered_address: Optional[str] = None
    contact_email: Optional[str] = None
    contact_phone: Optional[str] = None
    gst_number: Optional[str] = None
    gst_certificate: Optional[str] = None
    pan_number: Optional[str] = None
    pan_document: Optional[str] = None
    authorized_signatory: Optional[str] = None


class PayoutBody(BaseModel):
    account_holder: str
    account_number: str
    ifsc: str
    bank_name: str
    proof_document: Optional[str] = None


async def _get_profile(user):
    prof = await db.organizer_profiles.find_one({"user_id": user["id"]}, {"_id": 0})
    if not prof:
        prof = {"id": gen_id(), "user_id": user["id"], "status": "incomplete",
                "created_at": now_iso(), "updated_at": now_iso()}
        await db.organizer_profiles.insert_one(dict(prof))
    return prof


@router.get("/organizer/profile")
async def organizer_profile(user=Depends(require_roles("organizer"))):
    prof = await _get_profile(user)
    signed = await db.agreements_signed.find_one({"user_id": user["id"]}, {"_id": 0})
    prof["agreement_signed"] = bool(signed)
    return prof


@router.put("/organizer/kyc")
async def update_kyc(body: KYCBody, user=Depends(require_roles("organizer"))):
    prof = await _get_profile(user)
    if prof["status"] in ("approved",):
        raise HTTPException(400, "Approved KYC requires admin review to change. Contact support.")
    updates = {k: v for k, v in body.model_dump().items() if v is not None}
    updates["updated_at"] = now_iso()
    await db.organizer_profiles.update_one({"user_id": user["id"]}, {"$set": updates})
    return await _get_profile(user)


@router.post("/organizer/kyc/submit")
async def submit_kyc(user=Depends(require_roles("organizer"))):
    prof = await _get_profile(user)
    required = ["company_name", "business_type", "gst_number", "pan_number", "authorized_signatory"]
    missing = [f for f in required if not prof.get(f)]
    if missing:
        raise HTTPException(400, f"Please complete: {', '.join(missing)}")
    # Simulated compliant verification of GST/PAN/business
    await db.organizer_profiles.update_one({"user_id": user["id"]}, {"$set": {
        "gst_verified": True, "pan_verified": True, "business_verified": True,
        "verification_note": "Verified via compliant API (simulated)",
        "status": "agreement_pending", "kyc_submitted_at": now_iso(), "updated_at": now_iso()}})
    await audit_log(user["id"], "kyc.submitted", "organizer_profile", prof["id"])
    return {"message": "KYC submitted and verified. Please review and sign the agreement.", "status": "agreement_pending"}


@router.get("/organizer/agreement")
async def get_agreement(user=Depends(require_roles("organizer"))):
    tpl = await db.agreement_templates.find_one({"active": True}, {"_id": 0})
    signed = await db.agreements_signed.find_one({"user_id": user["id"]}, {"_id": 0})
    return {"template": tpl, "signed": signed}


class SignBody(BaseModel):
    signature: str
    accepted: bool


@router.post("/organizer/agreement/sign")
async def sign_agreement(body: SignBody, user=Depends(require_roles("organizer"))):
    if not body.accepted or not body.signature.strip():
        raise HTTPException(400, "You must accept and sign the agreement.")
    tpl = await db.agreement_templates.find_one({"active": True}, {"_id": 0})
    signed = {"id": gen_id(), "user_id": user["id"], "version": (tpl or {}).get("version", "1.0"),
              "signature": body.signature.strip(), "accepted": True, "signed_at": now_iso(),
              "signatory": user.get("name"), "audit": {"ip_recorded": True}}
    await db.agreements_signed.delete_many({"user_id": user["id"]})
    await db.agreements_signed.insert_one(dict(signed))
    await db.organizer_profiles.update_one({"user_id": user["id"]},
                                           {"$set": {"status": "admin_approval_pending", "updated_at": now_iso()}})
    await audit_log(user["id"], "agreement.signed", "agreement", signed["id"])
    return {"message": "Agreement signed. Your application is now pending admin approval.", "status": "admin_approval_pending"}


@router.get("/organizer/payout")
async def get_payout(user=Depends(require_roles("organizer"))):
    return await db.payout_accounts.find_one({"user_id": user["id"]}, {"_id": 0}) or {}


@router.put("/organizer/payout")
async def set_payout(body: PayoutBody, user=Depends(require_roles("organizer"))):
    doc = body.model_dump()
    doc.update({"user_id": user["id"], "account_number_masked": "••••" + body.account_number[-4:],
                "status": "verification_pending", "updated_at": now_iso()})
    doc["account_number"] = "stored_securely"
    await db.payout_accounts.update_one({"user_id": user["id"]}, {"$set": doc}, upsert=True)
    # simulate verification
    await db.payout_accounts.update_one({"user_id": user["id"]}, {"$set": {"status": "verified"}})
    await audit_log(user["id"], "payout.updated", "payout", user["id"])
    return {"message": "Payout account saved and verified.", "status": "verified"}


# ---------------- Events ----------------
def _norm_event(data, organizer_id, existing=None):
    cats = []
    for c in data.get("ticket_categories", []) or []:
        cats.append({"id": c.get("id") or gen_id("cat_"), "name": c.get("name", "General"),
                     "type": c.get("type", "Regular"), "price": float(c.get("price", 0) or 0),
                     "quantity": int(c.get("quantity", 0) or 0), "sold": int(c.get("sold", 0) or 0),
                     "per_user_limit": int(c.get("per_user_limit", 10) or 10)})
    shows = []
    for s in data.get("shows", []) or []:
        shows.append({"id": s.get("id") or gen_id("show_"), "date": s.get("date"),
                      "time": s.get("time"), "capacity": s.get("capacity")})
    ev = {
        "title": data.get("title", "Untitled Event"), "description": data.get("description", ""),
        "highlights": data.get("highlights", []), "banner": data.get("banner"),
        "images": data.get("images", []), "video": data.get("video"),
        "venue": data.get("venue"), "address": data.get("address"), "city": data.get("city"),
        "lat": data.get("lat"), "lng": data.get("lng"), "genre": data.get("genre"),
        "category": data.get("category"), "age_restriction": data.get("age_restriction"),
        "terms": data.get("terms"), "faqs": data.get("faqs", []),
        "refund_policy": data.get("refund_policy"), "cancellation_policy": data.get("cancellation_policy"),
        "is_free": bool(data.get("is_free", False)), "tags": data.get("tags", []),
        "ticket_categories": cats, "shows": shows, "seo": data.get("seo"), "promo_copy": data.get("promo_copy"),
        "updated_at": now_iso(),
    }
    return ev


@router.get("/organizer/events")
async def my_events(user=Depends(require_roles("organizer"))):
    evs = await db.events.find({"organizer_id": user["id"]}, {"_id": 0}).sort("updated_at", -1).to_list(200)
    for e in evs:
        e["sold"] = sum(c.get("sold", 0) for c in e.get("ticket_categories", []))
        e["capacity"] = sum(c.get("quantity", 0) for c in e.get("ticket_categories", []))
    return {"events": evs}


@router.post("/organizer/events")
async def create_event(data: dict, user=Depends(require_roles("organizer"))):
    ev = _norm_event(data, user["id"])
    ev.update({"id": gen_id("evt_"), "organizer_id": user["id"], "status": "draft",
               "is_featured": False, "created_at": now_iso()})
    await db.events.insert_one(dict(ev))
    await audit_log(user["id"], "event.created", "event", ev["id"])
    return clean(ev)


@router.get("/organizer/events/{event_id}")
async def get_my_event(event_id: str, user=Depends(require_roles("organizer"))):
    e = await db.events.find_one({"id": event_id, "organizer_id": user["id"]}, {"_id": 0})
    if not e:
        raise HTTPException(404, "Event not found")
    return e


@router.put("/organizer/events/{event_id}")
async def update_event(event_id: str, data: dict, user=Depends(require_roles("organizer"))):
    e = await db.events.find_one({"id": event_id, "organizer_id": user["id"]})
    if not e:
        raise HTTPException(404, "Event not found")
    if e["status"] == "cancelled":
        raise HTTPException(400, "Cancelled events cannot be edited.")
    updates = _norm_event(data, user["id"], e)
    await db.events.update_one({"id": event_id}, {"$set": updates})
    return await db.events.find_one({"id": event_id}, {"_id": 0})


@router.post("/organizer/events/{event_id}/publish")
async def publish_event(event_id: str, user=Depends(require_roles("organizer"))):
    prof = await _get_profile(user)
    if prof.get("status") != "approved":
        raise HTTPException(403, "Your organizer account must be approved by admin before publishing events.")
    e = await db.events.find_one({"id": event_id, "organizer_id": user["id"]}, {"_id": 0})
    if not e:
        raise HTTPException(404, "Event not found")
    if not e.get("ticket_categories") or not e.get("shows"):
        raise HTTPException(400, "Add at least one ticket category and one show/date before publishing.")
    if not e.get("banner"):
        raise HTTPException(400, "Add a banner image before publishing.")
    await db.events.update_one({"id": event_id}, {"$set": {"status": "published", "published_at": now_iso()}})
    await audit_log(user["id"], "event.published", "event", event_id)
    return {"message": "Event published and live!", "status": "published"}


@router.post("/organizer/events/{event_id}/unpublish")
async def unpublish_event(event_id: str, user=Depends(require_roles("organizer"))):
    e = await db.events.find_one({"id": event_id, "organizer_id": user["id"]})
    if not e:
        raise HTTPException(404, "Event not found")
    await db.events.update_one({"id": event_id}, {"$set": {"status": "unpublished"}})
    return {"message": "Event unpublished.", "status": "unpublished"}


@router.post("/organizer/events/{event_id}/duplicate")
async def duplicate_event(event_id: str, user=Depends(require_roles("organizer"))):
    e = await db.events.find_one({"id": event_id, "organizer_id": user["id"]}, {"_id": 0})
    if not e:
        raise HTTPException(404, "Event not found")
    new = _norm_event(e, user["id"])
    for c in new["ticket_categories"]:
        c["sold"] = 0
    new.update({"id": gen_id("evt_"), "organizer_id": user["id"], "status": "draft",
                "title": e["title"] + " (Copy)", "is_featured": False, "created_at": now_iso()})
    await db.events.insert_one(dict(new))
    return clean(new)


@router.post("/organizer/events/{event_id}/cancel")
async def cancel_event(event_id: str, user=Depends(require_roles("organizer"))):
    e = await db.events.find_one({"id": event_id, "organizer_id": user["id"]})
    if not e:
        raise HTTPException(404, "Event not found")
    await db.events.update_one({"id": event_id}, {"$set": {"status": "cancelled"}})
    return {"message": "Event cancelled.", "status": "cancelled"}


# ---------------- Services purchase ----------------
class ServiceOrderBody(BaseModel):
    service_ids: List[str]
    event_id: Optional[str] = None
    quantities: Optional[dict] = None


@router.get("/organizer/service-orders")
async def service_orders(user=Depends(require_roles("organizer"))):
    return {"orders": await db.service_orders.find({"user_id": user["id"]}, {"_id": 0}).sort("created_at", -1).to_list(200)}


@router.post("/organizer/service-orders")
async def buy_services(body: ServiceOrderBody, user=Depends(require_roles("organizer"))):
    cfg = await get_config()
    items, subtotal, gst_total = [], 0.0, 0.0
    for sid in body.service_ids:
        s = await db.services.find_one({"id": sid, "active": True}, {"_id": 0})
        if not s:
            continue
        qty = int((body.quantities or {}).get(sid, 1))
        line = float(s.get("price", 0)) * qty
        gst = line * float(s.get("gst_percent", cfg["gst_percent"])) / 100.0
        subtotal += line
        gst_total += gst
        items.append({"service_id": sid, "name": s["name"], "category": s["category"],
                      "pricing_model": s.get("pricing_model"), "unit_price": s.get("price", 0),
                      "quantity": qty, "line_total": round(line, 2),
                      "activation": "auto" if s.get("category") in ("Ticketing", "Marketing") else "scheduling",
                      "status": "active" if s.get("category") in ("Ticketing", "Marketing") else "pending"})
    if not items:
        raise HTTPException(400, "No valid services selected.")
    total = round(subtotal + gst_total, 2)
    order = {"id": gen_id("so_"), "user_id": user["id"], "event_id": body.event_id, "items": items,
             "subtotal": round(subtotal, 2), "gst": round(gst_total, 2), "total": total,
             "status": "active", "payment_status": "paid", "created_at": now_iso()}
    await db.service_orders.insert_one(dict(order))
    invoice = {"id": gen_id("inv_"), "invoice_number": f"SRV-{gen_id()[:6].upper()}", "type": "service",
               "order_id": order["id"], "buyer": {"id": user["id"], "name": user.get("name"), "email": user["email"]},
               "seller": {"id": "eventra", "name": "Eventra"}, "line_items": items, "subtotal": round(subtotal, 2),
               "tax": round(gst_total, 2), "total": total, "status": "paid",
               "txn_ref": gen_id("txn_").upper()[:14], "created_at": now_iso()}
    await db.invoices.insert_one(dict(invoice))
    await notify(user["id"], "email", "service", "Services activated",
                 f"Your service order of ₹{total} is confirmed.")
    order["invoice"] = clean(invoice)
    return clean(order)


# ---------------- Analytics ----------------
async def compute_analytics(user, event_id=None):
    q = {"organizer_id": user["id"]}
    if event_id:
        q["id"] = event_id
    events = await db.events.find(q, {"_id": 0}).to_list(200)
    ev_ids = [e["id"] for e in events]
    bookings = await db.bookings.find({"event_id": {"$in": ev_ids}}, {"_id": 0}).to_list(2000)
    confirmed = [b for b in bookings if b["status"] == "confirmed"]
    revenue = sum(b["subtotal"] - b.get("discount", 0) for b in confirmed)
    tickets_sold = sum(b.get("ticket_count", 0) for b in confirmed)
    refunds = sum(1 for b in bookings if b["status"] == "refunded")
    capacity = sum(sum(c.get("quantity", 0) for c in e.get("ticket_categories", [])) for e in events)
    sold = sum(sum(c.get("sold", 0) for c in e.get("ticket_categories", [])) for e in events)
    checkins = await db.tickets.count_documents({"event_id": {"$in": ev_ids}, "checked_in": True})
    cat_perf = {}
    for b in confirmed:
        for li in b.get("line_items", []):
            cat_perf.setdefault(li["name"], {"qty": 0, "revenue": 0})
            cat_perf[li["name"]]["qty"] += li["qty"]
            cat_perf[li["name"]]["revenue"] += li["line_total"]
    return {
        "events": len(events), "revenue": round(revenue, 2), "tickets_sold": tickets_sold,
        "capacity": capacity, "sold": sold, "capacity_pct": round(sold / capacity * 100, 1) if capacity else 0,
        "refunds": refunds, "checkins": checkins,
        "category_performance": [{"name": k, **v} for k, v in cat_perf.items()],
        "event_summaries": [{"id": e["id"], "title": e["title"], "status": e["status"],
                             "sold": sum(c.get("sold", 0) for c in e.get("ticket_categories", [])),
                             "capacity": sum(c.get("quantity", 0) for c in e.get("ticket_categories", []))} for e in events],
    }


@router.get("/organizer/dashboard")
async def organizer_dashboard(user=Depends(require_roles("organizer"))):
    prof = await _get_profile(user)
    analytics = await compute_analytics(user)
    return {"profile_status": prof.get("status"), "analytics": analytics}


@router.get("/organizer/analytics")
async def organizer_analytics(event_id: Optional[str] = None, user=Depends(require_roles("organizer"))):
    return await compute_analytics(user, event_id)


@router.get("/organizer/settlements")
async def settlements(user=Depends(require_roles("organizer"))):
    cfg = await get_config()
    events = await db.events.find({"organizer_id": user["id"]}, {"_id": 0}).to_list(200)
    rows = []
    for e in events:
        bookings = await db.bookings.find({"event_id": e["id"]}, {"_id": 0}).to_list(2000)
        gross = sum(b["subtotal"] - b.get("discount", 0) for b in bookings if b["status"] == "confirmed")
        refunds = sum(b["subtotal"] - b.get("discount", 0) for b in bookings if b["status"] == "refunded")
        net_sales = gross - refunds
        gateway = round(net_sales * cfg["gateway_charge_percent"] / 100.0, 2)
        platform = round(net_sales * cfg["platform_commission_percent"] / 100.0, 2)
        tax = round(platform * cfg["gst_percent"] / 100.0, 2)
        settlement = round(net_sales - gateway - platform - tax, 2)
        if gross > 0:
            rows.append({"event_id": e["id"], "event": e["title"], "gross": round(gross, 2),
                         "refunds": round(refunds, 2), "gateway_charges": gateway, "platform_charges": platform,
                         "taxes": tax, "settlement": settlement, "status": "pending" if e["status"] == "published" else "settled"})
    return {"settlements": rows, "total_settlement": round(sum(r["settlement"] for r in rows), 2)}


# ---------------- Check-in ----------------
class CheckinBody(BaseModel):
    code: str


@router.post("/organizer/checkin")
async def checkin(body: CheckinBody, user=Depends(require_roles("organizer"))):
    code = body.code.strip().upper()
    if "|" in code:
        parts = code.split("|")
        code = parts[-1]
    ticket = await db.tickets.find_one({"code": code}, {"_id": 0})
    if not ticket:
        raise HTTPException(404, "Ticket not found. Invalid QR code.")
    event = await db.events.find_one({"id": ticket["event_id"]}, {"_id": 0})
    if not event or event["organizer_id"] != user["id"]:
        raise HTTPException(403, "This ticket is not for your event.")
    if ticket["status"] != "valid":
        raise HTTPException(400, f"Ticket is {ticket['status']}. Entry denied.")
    if ticket["checked_in"]:
        raise HTTPException(400, f"Already checked in at {ticket.get('checkin_time', '')}. Duplicate entry blocked.")
    await db.tickets.update_one({"id": ticket["id"]}, {"$set": {"checked_in": True, "checkin_time": now_iso()}})
    return {"message": "Check-in successful!", "ticket": {"category": ticket["category"], "event": ticket["event_title"],
                                                          "code": ticket["code"], "holder": ticket.get("user_id")}}


@router.get("/organizer/events/{event_id}/live")
async def live_dashboard(event_id: str, user=Depends(require_roles("organizer"))):
    e = await db.events.find_one({"id": event_id, "organizer_id": user["id"]}, {"_id": 0})
    if not e:
        raise HTTPException(404, "Event not found")
    total = await db.tickets.count_documents({"event_id": event_id, "status": "valid"})
    checked = await db.tickets.count_documents({"event_id": event_id, "checked_in": True})
    return {"event": e["title"], "capacity": sum(c.get("quantity", 0) for c in e.get("ticket_categories", [])),
            "tickets_sold": total, "checked_in": checked, "remaining": total - checked}
