"""Public Events workspace (lives under Guests & RSVP → Public Events).
Reuses bookings, tickets, Services Wallet, messaging and AI. No duplicate modules."""
import os
import asyncio

from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.responses import Response
from pydantic import BaseModel
from typing import Optional, List

from core import db, gen_id, now_iso, require_roles, get_config, audit_log, notify, clean
from email_service import send_generic_email
from whatsapp_service import send_whatsapp
import wallet_service
import export_service
import ai_service

router = APIRouter()
APP_BASE_URL = os.environ.get("APP_BASE_URL", "").rstrip("/")

CHANNEL_UNIT = {"whatsapp": "whatsapp_message", "sms": "sms", "email": None}

MSG_TEMPLATES = {
    "cancellation": {"label": "Event Cancelled", "notify": True,
        "body": "Hi {name}, we're sorry — {event} has been cancelled. {refund_info} Ref: {booking_id}."},
    "event_rescheduled": {"label": "Event Rescheduled", "notify": True,
        "body": "Hi {name}, {event} has been rescheduled from {old_date} {old_time} to {new_date} {new_time} at {new_venue}. Your ticket stays valid — details: {ticket_link}"},
    "datetime_change": {"label": "Date / Time Changed", "notify": True,
        "body": "Hi {name}, the timing for {event} has changed to {new_date} at {new_time} (venue: {venue}). Your ticket remains valid: {ticket_link}"},
    "venue_change": {"label": "Venue Changed", "notify": True,
        "body": "Hi {name}, the venue for {event} has changed to {new_venue}. Date/time unchanged: {date} {time}. Map: {map_link}"},
    "important_update": {"label": "Important Update", "notify": True,
        "body": "Hi {name}, an important update about {event}: "},
    "custom_announcement": {"label": "Custom Announcement", "notify": True,
        "body": "Hi {name}, an update about {event}: "},
    "event_reminder": {"label": "Event reminder",
        "body": "Reminder: {event} is on {date} at {time}, {venue}. See you there! {ticket_link}"},
    "checkin_reminder": {"label": "Check-in reminder",
        "body": "Hi {name}, gates for {event} open soon at {venue}. Keep your QR ready: {ticket_link}"},
    "booking_confirmation": {"label": "Booking confirmation",
        "body": "Hi {name}, your booking for {event} is confirmed! {ticket_type} × {quantity}. Booking {booking_id}. Ticket: {ticket_link}"},
    "ticket_qr": {"label": "Ticket / QR link",
        "body": "Hi {name}, here's your entry QR for {event}. Show it at the gate: {ticket_link}"},
    "payment_reminder": {"label": "Payment confirmation / reminder",
        "body": "Hi {name}, we're awaiting payment for your {event} booking {booking_id}. Complete it here: {ticket_link}"},
    "refund": {"label": "Refund",
        "body": "Hi {name}, your refund for {event} (booking {booking_id}) has been initiated. Thank you."},
}
TEMPLATE_VARS = ["name", "event", "organizer", "date", "time", "venue", "old_date", "old_time", "old_venue",
                 "new_date", "new_time", "new_venue", "ticket_type", "quantity", "booking_id",
                 "ticket_link", "map_link", "refund_info"]


async def _own_public_event(eid, user):
    e = await db.events.find_one({"id": eid, "organizer_id": user["id"]}, {"_id": 0})
    if not e:
        raise HTTPException(404, "Event not found")
    return e


def _is_public(e):
    return any((o.get("mode", "public") == "public") for o in e.get("occurrences", []))


@router.get("/organizer/public-events")
async def list_public_events(user=Depends(require_roles("organizer"))):
    events = await db.events.find({"organizer_id": user["id"]}, {"_id": 0}).sort("created_at", -1).to_list(500)
    out = []
    for e in events:
        if not _is_public(e):
            continue
        n = await db.bookings.count_documents({"event_id": e["id"], "status": "confirmed"})
        out.append({"id": e["id"], "title": e["title"], "status": e["status"], "bookings": n,
                    "banner": e.get("banner")})
    return {"events": out}


async def _pub_attendees(user, eid):
    e = await _own_public_event(eid, user)
    incl = {}
    for o in e.get("occurrences", []):
        for c in o.get("ticket_categories", []):
            incl[(o["id"], c.get("id"))] = c.get("inclusions") or []
            incl.setdefault(c.get("name"), c.get("inclusions") or [])
    tickets = await db.tickets.find({"event_id": eid, "source": {"$ne": "guest"}}, {"_id": 0}).to_list(20000)
    b_ids = list({t["booking_id"] for t in tickets if t.get("booking_id")})
    bookings = await db.bookings.find({"id": {"$in": b_ids}}, {"_id": 0}).to_list(20000)
    bmap = {b["id"]: b for b in bookings}
    u_ids = list({t["user_id"] for t in tickets if t.get("user_id")})
    users = await db.users.find({"id": {"$in": u_ids}}, {"_id": 0, "id": 1, "email": 1, "mobile": 1, "name": 1}).to_list(20000)
    umap = {u["id"]: u for u in users}
    rows = []
    for t in tickets:
        if t.get("status") == "cancelled":
            continue
        b = bmap.get(t.get("booking_id")) or {}
        u = umap.get(t.get("user_id")) or {}
        qty = 1
        for li in b.get("line_items", []):
            if li.get("category_id") == t.get("category_id") or li.get("name") == t.get("category"):
                qty = li.get("qty", 1)
                break
        rows.append({
            "id": t["id"], "ticket_id": t["id"], "name": t.get("holder_name") or u.get("name") or "Guest",
            "mobile": u.get("mobile") or "", "email": u.get("email") or "",
            "booking_id": b.get("invoice_number") or t.get("booking_id") or "",
            "raw_booking_id": t.get("booking_id"),
            "ticket_number": t.get("code"), "category": t.get("category"), "quantity": qty,
            "inclusions": incl.get((t.get("occurrence_id"), t.get("category_id"))) or incl.get(t.get("category")) or [],
            "payment_status": b.get("payment_status") or ("paid" if t.get("booking_id") else "free"),
            "booking_status": b.get("status") or "confirmed",
            "checked_in": bool(t.get("checked_in")), "qr_code": t.get("code"),
            "show": t.get("occurrence_label") or "", "occurrence_id": t.get("occurrence_id"),
            "seat": t.get("seat") or "", "zone": t.get("zone") or "",
            "map_link": t.get("map_link") or "", "show_date": t.get("show_date"), "show_time": t.get("show_time"),
            "venue": t.get("venue"),
        })
    rows.sort(key=lambda r: r.get("name") or "")
    return e, rows


def _apply(rows, q=None, category=None, payment=None, checkin=None, show=None, ticket_ids=None):
    out = rows
    if ticket_ids:
        s = set(ticket_ids)
        return [r for r in out if r["ticket_id"] in s]
    if q:
        ql = q.lower()
        out = [r for r in out if ql in (r["name"] or "").lower() or ql in (r["email"] or "").lower() or ql in (r["mobile"] or "").lower() or ql in (r["booking_id"] or "").lower()]
    if category and category != "all":
        out = [r for r in out if r["category"] == category]
    if payment and payment != "all":
        out = [r for r in out if r["payment_status"] == payment]
    if checkin and checkin != "all":
        want = checkin == "checked_in"
        out = [r for r in out if bool(r["checked_in"]) == want]
    if show and show != "all":
        out = [r for r in out if r["show"] == show]
    return out


@router.get("/organizer/public-events/{eid}/attendees")
async def public_attendees(eid: str, q: Optional[str] = None, category: Optional[str] = None,
                           payment: Optional[str] = None, checkin: Optional[str] = None,
                           show: Optional[str] = None, user=Depends(require_roles("organizer"))):
    e, rows = await _pub_attendees(user, eid)
    filtered = _apply(rows, q, category, payment, checkin, show)
    cats = sorted({r["category"] for r in rows if r["category"]})
    shows = sorted({r["show"] for r in rows if r["show"]})
    stats = {"total": len(filtered), "checked_in": sum(1 for r in filtered if r["checked_in"]),
             "paid": sum(1 for r in filtered if r["payment_status"] == "paid"),
             "pending": sum(1 for r in filtered if r["payment_status"] == "pending")}
    return {"attendees": filtered, "categories": cats, "shows": shows, "stats": stats, "event_title": e["title"]}


PUB_COLS = ["Name", "Mobile", "Email", "Booking ID", "Ticket #", "Category", "Qty", "Inclusions",
            "Payment", "Booking status", "Checked in", "Show", "Seat/Zone"]


@router.get("/organizer/public-events/{eid}/attendees/export")
async def export_public_attendees(eid: str, format: str = Query("csv"), q: Optional[str] = None,
                                  category: Optional[str] = None, payment: Optional[str] = None,
                                  checkin: Optional[str] = None, show: Optional[str] = None,
                                  user=Depends(require_roles("organizer"))):
    e, rows = await _pub_attendees(user, eid)
    filtered = _apply(rows, q, category, payment, checkin, show)
    data_rows = [[r["name"], r["mobile"], r["email"], r["booking_id"], r["ticket_number"], r["category"],
                  str(r["quantity"]), ", ".join(r["inclusions"]), r["payment_status"], r["booking_status"],
                  "Yes" if r["checked_in"] else "No", r["show"], (r["seat"] or r["zone"] or "")] for r in filtered]
    fmt = (format or "csv").lower()
    title = f"{e['title']} — Attendees"
    mt = {"csv": "text/csv", "xlsx": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
          "excel": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet", "pdf": "application/pdf"}.get(fmt, "text/csv")
    ext = "xlsx" if fmt in ("xlsx", "excel") else ("pdf" if fmt == "pdf" else "csv")
    payload = export_service.export_table(PUB_COLS, data_rows, ext, title)
    return Response(content=payload, media_type=mt, headers={"Content-Disposition": f'attachment; filename="attendees.{ext}"'})


@router.get("/organizer/public-events/{eid}/analytics")
async def public_analytics(eid: str, user=Depends(require_roles("organizer"))):
    e = await _own_public_event(eid, user)
    bookings = await db.bookings.find({"event_id": eid}, {"_id": 0}).to_list(20000)
    confirmed = [b for b in bookings if b["status"] == "confirmed"]
    cat = {}
    for b in confirmed:
        for li in b.get("line_items", []):
            cat.setdefault(li["name"], {"qty": 0, "revenue": 0.0})
            cat[li["name"]]["qty"] += li.get("qty", 0)
            cat[li["name"]]["revenue"] = round(cat[li["name"]]["revenue"] + li.get("line_total", 0), 2)
    tickets_sold = sum(b.get("ticket_count", 0) for b in confirmed)
    checked_in = await db.tickets.count_documents({"event_id": eid, "source": {"$ne": "guest"}, "checked_in": True})
    logs = await db.message_logs.find({"event_id": eid}, {"_id": 0}).to_list(20000)
    msg_stats = {}
    for m in logs:
        ch = m.get("channel", "?")
        msg_stats.setdefault(ch, {"sent": 0, "failed": 0})
        msg_stats[ch]["sent" if m.get("status") in ("sent", "simulated", "delivered") else "failed"] += 1
    return {"event_title": e["title"], "total_bookings": len(confirmed), "tickets_sold": tickets_sold,
            "revenue": round(sum(b["subtotal"] - b.get("discount", 0) for b in confirmed), 2),
            "by_category": [{"name": k, **v} for k, v in cat.items()],
            "paid": sum(1 for b in bookings if b.get("payment_status") == "paid"),
            "pending": sum(1 for b in bookings if b.get("payment_status") == "pending"),
            "refunded": sum(1 for b in bookings if b["status"] == "refunded"),
            "checked_in": checked_in, "not_checked_in": max(0, tickets_sold - checked_in),
            "messages": msg_stats}


# ---------------- Messaging ----------------
@router.get("/organizer/public-events/{eid}/msg-templates")
async def get_templates(eid: str, user=Depends(require_roles("organizer"))):
    await _own_public_event(eid, user)
    saved = await db.wa_templates.find({"user_id": user["id"], "event_id": eid}, {"_id": 0}).to_list(30)
    smap = {s["type"]: s for s in saved}
    out = []
    for t, d in MSG_TEMPLATES.items():
        s = smap.get(t)
        out.append({"type": t, "label": d["label"], "variables": TEMPLATE_VARS,
                    "body": (s or {}).get("body", d["body"]), "moderation": (s or {}).get("moderation"),
                    "custom": bool(s)})
    return {"templates": out}


class SaveTemplate(BaseModel):
    body: str


@router.put("/organizer/public-events/{eid}/msg-templates/{ttype}")
async def save_template(eid: str, ttype: str, body: SaveTemplate, user=Depends(require_roles("organizer"))):
    await _own_public_event(eid, user)
    if ttype not in MSG_TEMPLATES:
        raise HTTPException(404, "Unknown template type.")
    text = (body.body or "").strip()
    if len(text) < 5:
        raise HTTPException(400, "The message is too short.")
    mod = await ai_service.moderate_template(text, ttype, f"pmsg_{user['id']}")
    status = "approved" if mod.get("approved") else "rejected"
    existing = await db.wa_templates.find_one({"user_id": user["id"], "event_id": eid, "type": ttype})
    versions = (existing or {}).get("versions", [])
    versions = (versions + [{"body": text, "status": status, "at": now_iso()}])[-10:]
    doc = {"user_id": user["id"], "event_id": eid, "type": ttype, "body": text,
           "moderation": {**mod, "status": status}, "versions": versions, "updated_at": now_iso()}
    await db.wa_templates.update_one({"user_id": user["id"], "event_id": eid, "type": ttype}, {"$set": doc}, upsert=True)
    await audit_log(user["id"], f"msg_template.{status}", "wa_template", f"{eid}:{ttype}")
    if status != "approved":
        raise HTTPException(400, "AI Policy Review: " + (mod.get("reason") or "message may violate provider policy.") +
                            (" Suggestion: " + "; ".join(mod.get("suggestions", [])) if mod.get("suggestions") else ""))
    return {"message": "Template saved (AI approved).", "status": status, "moderation": mod, "body": text}


class AITemplate(BaseModel):
    mode: str = "create"  # create | rewrite | improve
    instruction: Optional[str] = None
    current: Optional[str] = None
    type: Optional[str] = None
    event_id: Optional[str] = None
    overrides: Optional[dict] = None


@router.post("/organizer/msg-templates/ai")
async def ai_template(body: AITemplate, user=Depends(require_roles("organizer"))):
    ctx = {"template_type": body.type, "variables": TEMPLATE_VARS}
    if body.overrides:
        ctx["details"] = body.overrides
    if body.event_id:
        e = await db.events.find_one({"id": body.event_id, "organizer_id": user["id"]}, {"_id": 0, "title": 1, "genre": 1})
        if e:
            ctx["event"] = e.get("title")
    res = await ai_service.compose_message(body.mode, body.instruction, body.current, ctx, f"aic_{user['id']}")
    mod = await ai_service.moderate_template(res.get("body", ""), body.type or "custom", f"pmsg_{user['id']}")
    return {"body": res.get("body", ""), "note": res.get("note"), "moderation": {**mod, "status": "approved" if mod.get("approved") else "rejected"}}


def _render(body, r, event, organizer, extra=None):
    extra = extra or {}
    link = f"{APP_BASE_URL}/events/{event['id']}" if APP_BASE_URL else f"/events/{event['id']}"
    default_refund = "Refunds (if applicable) will be processed to your original payment method within 5-7 business days."
    repl = {"name": r["name"], "event": event["title"], "organizer": organizer, "date": r.get("show_date") or "",
            "time": r.get("show_time") or "", "venue": r.get("venue") or "", "ticket_type": r["category"],
            "quantity": str(r["quantity"]), "booking_id": r["booking_id"], "ticket_link": link,
            "map_link": r.get("map_link") or "",
            "old_date": r.get("show_date") or "", "old_time": r.get("show_time") or "", "old_venue": r.get("venue") or "",
            "new_date": extra.get("new_date") or "", "new_time": extra.get("new_time") or "",
            "new_venue": extra.get("new_venue") or "", "refund_info": extra.get("refund_info") or default_refund}
    out = body
    for k, v in repl.items():
        out = out.replace("{" + k + "}", str(v))
    return out


class MsgFilters(BaseModel):
    channel: str = "whatsapp"
    q: Optional[str] = None
    category: Optional[str] = None
    payment: Optional[str] = None
    checkin: Optional[str] = None
    show: Optional[str] = None
    ticket_ids: Optional[List[str]] = None
    overrides: Optional[dict] = None


@router.post("/organizer/public-events/{eid}/messages/estimate")
async def estimate_message(eid: str, body: MsgFilters, user=Depends(require_roles("organizer"))):
    e, rows = await _pub_attendees(user, eid)
    targets = _apply(rows, body.q, body.category, body.payment, body.checkin, body.show, body.ticket_ids)
    field = "email" if body.channel == "email" else "mobile"
    recipients = [r for r in targets if r.get(field)]
    pricing = await wallet_service.get_pricing()
    unit_key = CHANNEL_UNIT.get(body.channel)
    rate = float(pricing.get(unit_key, 0)) if unit_key else 0.0
    return {"recipients": len(recipients), "skipped_no_contact": len(targets) - len(recipients),
            "unit_cost": rate, "estimated_cost": round(rate * len(recipients), 2),
            "wallet_balance": await wallet_service.get_balance(user["id"]), "channel": body.channel}


class SendMessage(MsgFilters):
    template_type: Optional[str] = None
    body_text: Optional[str] = None


@router.post("/organizer/public-events/{eid}/messages/send")
async def send_message(eid: str, body: SendMessage, user=Depends(require_roles("organizer"))):
    e, rows = await _pub_attendees(user, eid)
    targets = _apply(rows, body.q, body.category, body.payment, body.checkin, body.show, body.ticket_ids)
    field = "email" if body.channel == "email" else "mobile"
    recipients = [r for r in targets if r.get(field)]
    if not recipients:
        raise HTTPException(400, "No recipients with a valid contact for this channel.")
    template = body.body_text
    if not template and body.template_type:
        saved = await db.wa_templates.find_one({"user_id": user["id"], "event_id": eid, "type": body.template_type}, {"_id": 0})
        template = (saved or {}).get("body") or MSG_TEMPLATES.get(body.template_type, {}).get("body")
    if not template:
        raise HTTPException(400, "Provide a message or select a template.")
    # AI policy review on the outgoing content
    mod = await ai_service.moderate_template(template, body.template_type or "custom", f"pmsg_{user['id']}")
    if not mod.get("approved"):
        raise HTTPException(400, "AI Policy Review blocked this message: " + (mod.get("reason") or "policy violation."))

    unit_key = CHANNEL_UNIT.get(body.channel)
    charge_amount = 0.0
    if unit_key:
        res = await wallet_service.charge(user["id"], unit_key, len(recipients),
                                          f"{body.channel.upper()} · {e['title']}",
                                          {"event_id": eid, "count": len(recipients), "template": body.template_type},
                                          enforce=True)
        charge_amount = res.get("amount", 0.0)

    pricing = await wallet_service.get_pricing()
    rate = float(pricing.get(unit_key, 0)) if unit_key else 0.0
    organizer = user.get("name") or "Organizer"
    sent = 0
    for r in recipients:
        text = _render(template, r, e, organizer, body.overrides)
        status = "sent"
        try:
            if body.channel == "email":
                await send_generic_email(r["email"], r["name"], f"{e['title']}", [text])
            elif body.channel == "whatsapp":
                await send_whatsapp(r["mobile"], text)
                status = "simulated"
            else:
                await notify(r.get("raw_booking_id") or user["id"], "sms", "message", e["title"], text)
                status = "simulated"
        except Exception:
            status = "failed"
        await db.message_logs.insert_one({"id": gen_id("msg_"), "organizer_id": user["id"], "event_id": eid,
                                          "channel": body.channel, "template_type": body.template_type,
                                          "recipient_name": r["name"], "recipient_contact": r.get(field),
                                          "ticket_id": r["ticket_id"], "cost": rate if unit_key else 0.0,
                                          "status": status, "created_at": now_iso()})
        sent += 1
    return {"message": f"Sent to {sent} recipient(s) via {body.channel}.", "sent": sent,
            "cost": round(charge_amount, 2), "wallet_balance": await wallet_service.get_balance(user["id"])}


class AICommand(BaseModel):
    query: str


@router.post("/organizer/public-events/{eid}/ai-command")
async def ai_command(eid: str, body: AICommand, user=Depends(require_roles("organizer"))):
    e, rows = await _pub_attendees(user, eid)
    result = await ai_service.public_event_command(body.query, rows, e, f"pcmd_{user['id']}")
    return result


# ---------------- Admin override for message templates ----------------
class AdminOverride(BaseModel):
    approved: bool
    note: Optional[str] = None


@router.post("/admin/msg-templates/{tid}/override")
async def admin_override_template(tid: str, body: AdminOverride, user=Depends(require_roles("admin"))):
    # tid format "<event_id>:<type>"
    try:
        eid, ttype = tid.split(":", 1)
    except ValueError:
        raise HTTPException(400, "Invalid template id.")
    t = await db.wa_templates.find_one({"event_id": eid, "type": ttype})
    if not t:
        raise HTTPException(404, "Template not found.")
    status = "approved" if body.approved else "rejected"
    await db.wa_templates.update_one({"event_id": eid, "type": ttype},
                                     {"$set": {"moderation.status": status, "moderation.admin_override": True,
                                               "moderation.admin_note": body.note, "updated_at": now_iso()}})
    await audit_log(user["id"], f"msg_template.admin_{status}", "wa_template", tid)
    return {"message": f"Template {status} by admin override.", "status": status}


@router.get("/admin/msg-templates")
async def admin_list_templates(user=Depends(require_roles("admin"))):
    docs = await db.wa_templates.find({}, {"_id": 0}).sort("updated_at", -1).to_list(500)
    ev_ids = list({d.get("event_id") for d in docs})
    us_ids = list({d.get("user_id") for d in docs})
    events = {e["id"]: e.get("title") for e in await db.events.find({"id": {"$in": ev_ids}}, {"_id": 0, "id": 1, "title": 1}).to_list(1000)}
    users = {u["id"]: u.get("name") for u in await db.users.find({"id": {"$in": us_ids}}, {"_id": 0, "id": 1, "name": 1}).to_list(1000)}
    out = []
    for d in docs:
        mod = d.get("moderation") or {}
        out.append({"tid": f"{d.get('event_id')}:{d.get('type')}", "type": d.get("type"),
                    "label": MSG_TEMPLATES.get(d.get("type"), {}).get("label", d.get("type")),
                    "event": events.get(d.get("event_id"), "—"), "organizer": users.get(d.get("user_id"), "—"),
                    "body": d.get("body"), "moderation": mod, "updated_at": d.get("updated_at")})
    return {"templates": out}
