"""Guest-list management + public RSVP / invitation responses.

Shared by Private-RSVP events (attendance only) and Invite-Only events
(secure per-guest link; may lead to a ticket claim). Each guest gets a unique
token that resolves to a public response page at /rsvp/{token}.
"""
from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from typing import Optional, List, Any
import secrets

from core import db, gen_id, now_iso, require_roles, notify, clean
from email_service import send_generic_email
from event_utils import find_occ, public_event
import ai_service

router = APIRouter()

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
    tmpl = e.get("invitation_template") or {}
    subject = tmpl.get("subject") or f"You're invited: {e['title']}"
    sent = 0
    for g in guests:
        link = f"/rsvp/{g['token']}"
        msg = (tmpl.get("message") or f"Hi {g['name']}, you're invited to {e['title']}. Please respond.").replace("{name}", g["name"])
        if g.get("email"):
            await send_generic_email(g["email"], g["name"], subject, [msg, f"Respond here: {link}"])
        if g.get("mobile"):
            await notify(g["id"], "sms", "invitation", subject, f"{msg} {link}")
        await db.guests.update_one({"id": g["id"]}, {"$set": {"invite_status": "sent" if g["invite_status"] == "pending" else g["invite_status"], "sent_at": now_iso()}})
        sent += 1
    return {"message": f"Invitations sent to {sent} guest(s).", "sent": sent}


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
    return {"guest": {"name": g["name"], "response": g.get("response")}, "event": public_event(e),
            "occurrence": occ, "mode": mode, "questions": e.get("rsvp_questions", []),
            "template": e.get("invitation_template", {}), "statuses": INVITE_STATUSES if mode == "invite_only" else RSVP_STATUSES,
            "has_tickets": has_tickets, "invite_token": g["token"] if has_tickets else None}


class RSVPResponse(BaseModel):
    status: str
    custom_answers: Optional[dict] = None


@router.post("/rsvp/{token}")
async def submit_rsvp(token: str, body: RSVPResponse):
    g = await db.guests.find_one({"token": token})
    if not g:
        raise HTTPException(404, "Invitation not found.")
    resp = {"status": body.status, "custom_answers": body.custom_answers or {}, "responded_at": now_iso()}
    await db.guests.update_one({"id": g["id"]}, {"$set": {"response": resp, "invite_status": "responded", "updated_at": now_iso()}})
    await notify(g["organizer_id"], "inapp", "rsvp", "New RSVP response", f"{g['name']} responded: {body.status}")
    e = await db.events.find_one({"id": g["event_id"]}, {"_id": 0})
    occ = find_occ(e, g["occurrence_id"]) or {}
    allow_ticket = occ.get("mode") == "invite_only" and body.status == "confirmed" and bool(occ.get("ticket_categories"))
    return {"message": "Thank you! Your response has been recorded.",
            "allow_ticket": allow_ticket, "invite_token": g["token"] if allow_ticket else None,
            "event_id": g["event_id"], "occurrence_id": g["occurrence_id"]}
