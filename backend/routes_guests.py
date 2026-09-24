"""Guest-list management + public RSVP / invitation responses.

Shared by Private-RSVP events (attendance only) and Invite-Only events
(secure per-guest link; may lead to a ticket claim). Each guest gets a unique
token that resolves to a public response page at /rsvp/{token}.
"""
from fastapi import APIRouter, Depends, HTTPException, BackgroundTasks
from fastapi.responses import Response
from pydantic import BaseModel
from typing import Optional, List, Any
import secrets
import os

from core import db, gen_id, now_iso, require_roles, notify, clean
from email_service import send_generic_email
from event_utils import find_occ, public_event, maps_link
from pdf_service import build_ticket_pdf
from whatsapp_service import send_whatsapp
import guest_tickets
import ai_service
import wallet_service

APP_BASE_URL = os.environ.get("APP_BASE_URL", "").rstrip("/")

router = APIRouter()


def _rsvp_deadline_past(deadline):
    if not deadline:
        return False
    try:
        from datetime import datetime, timezone
        d = datetime.fromisoformat(str(deadline).replace("Z", "+00:00"))
        if d.tzinfo is None:
            d = d.replace(tzinfo=timezone.utc)
        return datetime.now(timezone.utc) > d
    except Exception:
        return False

RSVP_STATUSES = ["attending", "maybe", "not_sure", "not_attending"]
INVITE_STATUSES = ["confirmed", "declined"]


async def _own_event(event_id, user):
    e = await db.events.find_one({"id": event_id, "organizer_id": user["id"]}, {"_id": 0})
    if not e:
        raise HTTPException(404, "Event not found")
    return e


class GuestIn(BaseModel):
    name: str
    mobile: Optional[str] = None
    email: Optional[str] = None
    occurrence_id: Optional[str] = None


class GuestBulk(BaseModel):
    guests: List[GuestIn]


@router.get("/organizer/events/{event_id}/guests")
async def list_guests(event_id: str, user=Depends(require_roles("organizer"))):
    await _own_event(event_id, user)
    guests = await db.guests.find({"event_id": event_id}, {"_id": 0}).sort("created_at", -1).to_list(2000)
    return {"guests": guests}


@router.post("/organizer/events/{event_id}/guests")
async def add_guests(event_id: str, body: GuestBulk, user=Depends(require_roles("organizer"))):
    e = await _own_event(event_id, user)
    occ_default = (e.get("occurrences") or [{}])[0].get("id")
    added, skipped = [], 0
    existing = await db.guests.find({"event_id": event_id}, {"_id": 0}).to_list(5000)
    seen_email = {(g.get("email") or "").lower() for g in existing if g.get("email")}
    seen_mobile = {g.get("mobile") for g in existing if g.get("mobile")}
    for g in body.guests:
        em = (g.email or "").lower().strip()
        mob = (g.mobile or "").strip()
        if (em and em in seen_email) or (mob and mob in seen_mobile):
            skipped += 1
            continue
        doc = {"id": gen_id("gst_"), "organizer_id": user["id"], "event_id": event_id,
               "occurrence_id": g.occurrence_id or occ_default, "name": g.name.strip(),
               "mobile": mob or None, "email": em or None, "token": secrets.token_urlsafe(10),
               "invite_status": "pending", "response": None, "sent_at": None,
               "created_at": now_iso(), "updated_at": now_iso()}
        await db.guests.insert_one(dict(doc))
        added.append(clean(doc))
        if em:
            seen_email.add(em)
        if mob:
            seen_mobile.add(mob)
    return {"added": added, "added_count": len(added), "skipped_duplicates": skipped}


@router.put("/organizer/guests/{gid}")
async def update_guest(gid: str, body: dict, user=Depends(require_roles("organizer"))):
    g = await db.guests.find_one({"id": gid, "organizer_id": user["id"]})
    if not g:
        raise HTTPException(404, "Guest not found")
    for k in ("id", "organizer_id", "token", "response"):
        body.pop(k, None)
    body["updated_at"] = now_iso()
    await db.guests.update_one({"id": gid}, {"$set": body})
    return await db.guests.find_one({"id": gid}, {"_id": 0})


@router.delete("/organizer/guests/{gid}")
async def delete_guest(gid: str, user=Depends(require_roles("organizer"))):
    await db.guests.delete_one({"id": gid, "organizer_id": user["id"]})
    return {"message": "Guest removed."}


class SendBody(BaseModel):
    guest_ids: Optional[List[str]] = None  # None = all


@router.post("/organizer/events/{event_id}/guests/send")
async def send_invitations(event_id: str, body: SendBody, request_base: Optional[str] = None,
                           user=Depends(require_roles("organizer"))):
    e = await _own_event(event_id, user)
    q = {"event_id": event_id}
    if body.guest_ids:
        q["id"] = {"$in": body.guest_ids}
    guests = await db.guests.find(q, {"_id": 0}).to_list(5000)
    wa_recipients = [g for g in guests if g.get("mobile")]
    charge_amount = 0.0
    if wa_recipients:
        res = await wallet_service.charge(user["id"], "whatsapp_message", len(wa_recipients),
                                          f"WhatsApp invitations · {e['title']}",
                                          {"event_id": event_id, "count": len(wa_recipients)}, enforce=True)
        charge_amount = res.get("amount", 0.0)
    tmpl = e.get("invitation_template") or {}
    subject = tmpl.get("subject") or f"You're invited: {e['title']}"
    sent = 0
    for g in guests:
        link = f"{APP_BASE_URL}/rsvp/{g['token']}"
        msg = (tmpl.get("message") or f"Hi {g['name']}, you're invited to {e['title']}. Please respond.").replace("{name}", g["name"])
        if g.get("email"):
            await send_generic_email(g["email"], g["name"], subject, [msg, f"Respond here: {link}"])
        if g.get("mobile"):
            await notify(g["id"], "sms", "invitation", subject, f"{msg} {link}")
            await send_whatsapp(g["mobile"], f"{msg} {link}")
        await db.guests.update_one({"id": g["id"]}, {"$set": {"invite_status": "sent" if g["invite_status"] == "pending" else g["invite_status"], "sent_at": now_iso()}})
        sent += 1
    return {"message": f"Invitations sent to {sent} guest(s).", "sent": sent,
            "wallet_charged": round(charge_amount, 2),
            "wallet_balance": await wallet_service.get_balance(user["id"])}


class RSVPConfig(BaseModel):
    rsvp_questions: Optional[List[dict]] = None
    invitation_template: Optional[dict] = None


@router.put("/organizer/events/{event_id}/rsvp-config")
async def rsvp_config(event_id: str, body: RSVPConfig, user=Depends(require_roles("organizer"))):
    await _own_event(event_id, user)
    updates = {"updated_at": now_iso()}
    if body.rsvp_questions is not None:
        for qn in body.rsvp_questions:
            qn.setdefault("id", gen_id("q_"))
        updates["rsvp_questions"] = body.rsvp_questions
    if body.invitation_template is not None:
        updates["invitation_template"] = body.invitation_template
    await db.events.update_one({"id": event_id}, {"$set": updates})
    e = await db.events.find_one({"id": event_id}, {"_id": 0})
    return {"rsvp_questions": e.get("rsvp_questions", []), "invitation_template": e.get("invitation_template", {})}


@router.get("/organizer/events/{event_id}/rsvp-analytics")
async def rsvp_analytics(event_id: str, user=Depends(require_roles("organizer"))):
    e = await _own_event(event_id, user)
    guests = await db.guests.find({"event_id": event_id}, {"_id": 0}).to_list(5000)
    invited = len(guests)
    sent = sum(1 for g in guests if g.get("invite_status") in ("sent", "responded"))
    responded = sum(1 for g in guests if g.get("response"))
    counts = {s: 0 for s in RSVP_STATUSES + INVITE_STATUSES}
    expected = 0
    custom_agg = {}
    for g in guests:
        r = g.get("response")
        if not r:
            continue
        st = r.get("status")
        if st in counts:
            counts[st] += 1
        if st in ("attending", "confirmed"):
            expected += int(r.get("custom_answers", {}).get("party_size", 1) or 1)
        for k, v in (r.get("custom_answers") or {}).items():
            custom_agg.setdefault(k, {})
            key = str(v)
            custom_agg[k][key] = custom_agg[k].get(key, 0) + 1
    return {"invited": invited, "sent": sent, "responded": responded, "no_response": invited - responded,
            "by_status": counts, "expected_attendance": expected, "custom_answers": custom_agg,
            "mode": (e.get("occurrences") or [{}])[0].get("mode")}


class AIInvite(BaseModel):
    tone: Optional[str] = "warm"


@router.post("/organizer/events/{event_id}/ai/invitation")
async def ai_invitation(event_id: str, body: AIInvite, user=Depends(require_roles("organizer"))):
    e = await _own_event(event_id, user)
    occ = (e.get("occurrences") or [{}])[0]
    result = await ai_service.invitation_message(e["title"], occ, body.tone, f"inv_{user['id']}")
    return result


@router.post("/organizer/events/{event_id}/ai/rsvp-questions")
async def ai_rsvp_questions(event_id: str, user=Depends(require_roles("organizer"))):
    e = await _own_event(event_id, user)
    qs = await ai_service.rsvp_questions(e["title"], e.get("genre"), f"q_{user['id']}")
    return {"questions": qs}


# ---------------- public guest response ----------------
@router.get("/rsvp/{token}")
async def get_rsvp(token: str):
    g = await db.guests.find_one({"token": token}, {"_id": 0})
    if not g:
        raise HTTPException(404, "Invitation not found or has been revoked.")
    e = await db.events.find_one({"id": g["event_id"]}, {"_id": 0})
    if not e:
        raise HTTPException(404, "Event no longer available.")
    occ = find_occ(e, g["occurrence_id"]) or (e.get("occurrences") or [{}])[0]
    mode = occ.get("mode", "rsvp")
    has_tickets = mode == "invite_only" and bool(occ.get("ticket_categories"))
    ticket = None
    if g.get("ticket_id"):
        t = await db.tickets.find_one({"id": g["ticket_id"]}, {"_id": 0})
        if t:
            ticket = {"code": t["code"], "qr": t["qr"], "share_token": t["share_token"],
                      "category": t.get("category"), "access": t.get("access_checkpoints", []),
                      "map_link": t.get("map_link"), "checked_in": t.get("checked_in", False)}
    return {"guest": {"name": g["name"], "response": g.get("response")}, "event": public_event(e),
            "occurrence": occ, "mode": mode, "questions": e.get("rsvp_questions", []),
            "template": e.get("invitation_template", {}),
            "statuses": INVITE_STATUSES if mode == "invite_only" else RSVP_STATUSES,
            "has_tickets": has_tickets, "invite_token": g["token"] if has_tickets else None,
            "map_link": maps_link(occ), "ticket": ticket}


class RSVPResponse(BaseModel):
    status: str
    custom_answers: Optional[dict] = None


@router.post("/rsvp/{token}")
async def submit_rsvp(token: str, body: RSVPResponse, background: BackgroundTasks):
    g = await db.guests.find_one({"token": token}, {"_id": 0})
    if not g:
        raise HTTPException(404, "Invitation not found.")
    e = await db.events.find_one({"id": g["event_id"]}, {"_id": 0})
    occ = find_occ(e, g["occurrence_id"]) or {}
    mode = occ.get("mode", "rsvp")
    dl = (e or {}).get("deadlines") or {}
    dkey = "invite" if mode == "invite_only" else "rsvp"
    if _rsvp_deadline_past(dl.get(dkey)):
        raise HTTPException(400, "The response period for this event has ended.")
    resp = {"status": body.status, "custom_answers": body.custom_answers or {}, "responded_at": now_iso()}
    await db.guests.update_one({"id": g["id"]}, {"$set": {"response": resp, "invite_status": "responded", "updated_at": now_iso()}})
    await notify(g["organizer_id"], "inapp", "rsvp", "New RSVP response", f"{g['name']} responded: {body.status}")

    ticket_info = None
    # RSVP = free: issue a complimentary QR pass immediately, deliver in the background.
    if mode == "rsvp" and body.status == "attending" and e:
        g = await db.guests.find_one({"id": g["id"]}, {"_id": 0})
        t = await guest_tickets.issue_guest_ticket(g, e, occ, deliver=False)
        background.add_task(guest_tickets.deliver_guest_ticket, g, e, t)
        ticket_info = {"code": t["code"], "qr": t["qr"], "share_token": t["share_token"],
                       "category": t.get("category"), "access": t.get("access_checkpoints", []),
                       "map_link": t.get("map_link")}

    # Invite-only = paid: send them to checkout to pay, then their ticket is issued.
    allow_ticket = mode == "invite_only" and body.status == "confirmed" and bool(occ.get("ticket_categories"))
    msg = ("You're all set — your entry pass is ready below." if ticket_info
           else "Thank you! Your response has been recorded.")
    return {"message": msg, "mode": mode, "ticket": ticket_info,
            "allow_ticket": allow_ticket, "invite_token": g["token"] if allow_ticket else None,
            "event_id": g["event_id"], "occurrence_id": g["occurrence_id"]}


@router.get("/rsvp/{token}/ticket.pdf")
async def rsvp_ticket_pdf(token: str):
    g = await db.guests.find_one({"token": token}, {"_id": 0})
    if not g or not g.get("ticket_id"):
        raise HTTPException(404, "No ticket issued for this guest yet.")
    t = await db.tickets.find_one({"id": g["ticket_id"]}, {"_id": 0})
    pseudo = {"id": t["id"], "event_title": t["event_title"], "occurrence_label": t["occurrence_label"],
              "show_date": t["show_date"], "show_time": t["show_time"], "venue": t["venue"],
              "city": t["city"], "ticket_count": 1, "paid": False, "map_link": t.get("map_link")}
    pdf = build_ticket_pdf(pseudo, [t])
    fn = f"EventVexa-Pass-{(t.get('event_title') or 'event')[:24]}.pdf".replace(" ", "_")
    return Response(content=pdf, media_type="application/pdf",
                    headers={"Content-Disposition": f'attachment; filename="{fn}"'})


@router.post("/organizer/guests/{gid}/resend-ticket")
async def resend_guest_ticket(gid: str, user=Depends(require_roles("organizer"))):
    g = await db.guests.find_one({"id": gid, "organizer_id": user["id"]}, {"_id": 0})
    if not g:
        raise HTTPException(404, "Guest not found")
    e = await db.events.find_one({"id": g["event_id"]}, {"_id": 0})
    occ = find_occ(e, g["occurrence_id"]) or {}
    if occ.get("mode") != "rsvp":
        raise HTTPException(400, "Complimentary tickets are only for RSVP events. Invite-only guests get tickets after payment.")
    if (g.get("response") or {}).get("status") != "attending":
        raise HTTPException(400, "This guest has not confirmed attendance yet.")
    if g.get("mobile"):
        await wallet_service.charge(user["id"], "whatsapp_message", 1, f"Resend ticket · {e['title']}",
                                    {"guest_id": gid}, enforce=True)
    t = await guest_tickets.issue_guest_ticket(g, e, occ, deliver=True)
    share = f"{APP_BASE_URL}/t/{t['share_token']}" if APP_BASE_URL else ""
    return {"message": f"Ticket sent to {g['name']}.", "share_link": share, "code": t["code"]}


class AIParseBody(BaseModel):
    text: str


@router.post("/organizer/events/{event_id}/guests/ai-parse")
async def ai_parse_guests(event_id: str, body: AIParseBody, user=Depends(require_roles("organizer"))):
    await _own_event(event_id, user)
    guests = await ai_service.parse_guest_list(body.text, f"gp_{user['id']}")
    return {"guests": guests}


@router.post("/organizer/events/{event_id}/ai/attendee-summary")
async def ai_attendee_summary(event_id: str, user=Depends(require_roles("organizer"))):
    e = await _own_event(event_id, user)
    guests = await db.guests.find({"event_id": event_id}, {"_id": 0}).to_list(5000)
    slim = [{"name": g["name"], "invite_status": g.get("invite_status"),
             "status": (g.get("response") or {}).get("status"),
             "answers": (g.get("response") or {}).get("custom_answers", {})} for g in guests]
    mode = (e.get("occurrences") or [{}])[0].get("mode")
    return await ai_service.attendee_summary(e["title"], mode, slim, f"as_{user['id']}")


@router.post("/organizer/events/{event_id}/ai/find-duplicates")
async def ai_find_duplicates(event_id: str, user=Depends(require_roles("organizer"))):
    await _own_event(event_id, user)
    guests = await db.guests.find({"event_id": event_id}, {"_id": 0}).to_list(5000)
    slim = [{"id": g["id"], "name": g["name"], "email": g.get("email"), "mobile": g.get("mobile")} for g in guests]
    result = await ai_service.find_duplicate_guests(slim, f"dup_{user['id']}")
    id2name = {g["id"]: g["name"] for g in guests}
    for grp in result.get("duplicates", []):
        grp["names"] = [id2name.get(i, "?") for i in grp.get("ids", [])]
    return result
