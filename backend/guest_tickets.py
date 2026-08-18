"""Complimentary guest tickets for RSVP events (free QR pass, no payment).

Invite-only events are PAID and go through the normal booking/checkout flow, so
this module is used for free RSVP attendees. Tickets are stored in the same
`tickets` collection so the existing check-in scanner validates them normally.
"""
import os
import logging
import secrets

from core import db, gen_id, now_iso
from event_utils import maps_link
from pdf_service import build_ticket_pdf
from email_service import send_ticket_email
from whatsapp_service import send_whatsapp, wa_share_link
import wallet_service

logger = logging.getLogger("eventra.guest_tickets")
APP_BASE_URL = os.environ.get("APP_BASE_URL", "").rstrip("/")


def _make_qr(data: str) -> str:
    from routes_booking import make_qr
    return make_qr(data)


async def issue_guest_ticket(guest: dict, event: dict, occ: dict, deliver: bool = True) -> dict:
    """Idempotently create a complimentary QR pass for a guest and (optionally) deliver it."""
    if guest.get("ticket_id"):
        existing = await db.tickets.find_one({"id": guest["ticket_id"]}, {"_id": 0})
        if existing:
            if deliver:
                await deliver_guest_ticket(guest, event, existing)
            return existing

    cp_ids = [c["id"] for c in event.get("checkpoints", [])]
    access = [c["name"] for c in event.get("checkpoints", [])]
    code = gen_id("TKT").upper()[:16]
    occ_label = occ.get("label") or f"{occ.get('city')} · {occ.get('date')}"
    ticket = {
        "id": gen_id("tkt_"), "booking_id": None, "user_id": None, "guest_id": guest["id"],
        "source": "guest", "event_id": event["id"], "event_title": event["title"],
        "occurrence_id": occ["id"], "occurrence_label": occ_label,
        "venue": occ.get("venue"), "city": occ.get("city"), "map_link": maps_link(occ),
        "show_date": occ.get("date"), "show_time": occ.get("time"),
        "category": "Guest Pass", "category_id": None, "code": code,
        "qr": _make_qr(f"EVENTRA|guest|{code}"), "status": "valid", "checked_in": False,
        "checkpoint_ids": cp_ids, "access_checkpoints": access, "scans": [],
        "mode": occ.get("mode"), "holder_name": guest["name"],
        "share_token": secrets.token_urlsafe(9), "created_at": now_iso(),
    }
    await db.tickets.insert_one(dict(ticket))
    await db.guests.update_one({"id": guest["id"]},
                               {"$set": {"ticket_id": ticket["id"], "ticket_issued": True, "updated_at": now_iso()}})
    if event.get("organizer_id"):
        try:
            await wallet_service.charge(event["organizer_id"], "qr_ticket", 1, f"QR pass · {event['title']}",
                                        {"ticket_id": ticket["id"], "event_id": event["id"]}, enforce=False)
        except Exception as e:
            logger.error(f"Wallet QR charge failed: {e}")
    if deliver:
        await deliver_guest_ticket(guest, event, ticket)
    return ticket


async def deliver_guest_ticket(guest: dict, event: dict, ticket: dict):
    pseudo = {"id": ticket["id"], "event_title": event["title"], "occurrence_label": ticket["occurrence_label"],
              "show_date": ticket["show_date"], "show_time": ticket["show_time"], "venue": ticket["venue"],
              "city": ticket["city"], "ticket_count": 1, "paid": False, "map_link": ticket.get("map_link")}
    try:
        pdf = build_ticket_pdf(pseudo, [ticket])
    except Exception as e:
        logger.error(f"Guest PDF build failed for {guest.get('id')}: {e}")
        pdf = None
    if guest.get("email") and pdf:
        try:
            await send_ticket_email(to=guest["email"], name=guest.get("name"), booking=pseudo,
                                    tickets=[ticket], app_url=APP_BASE_URL, pdf_bytes=pdf)
        except Exception as e:
            logger.error(f"Guest ticket email failed for {guest.get('email')}: {e}")
    link = f"{APP_BASE_URL}/t/{ticket['share_token']}" if APP_BASE_URL else ""
    msg = (f"Your pass for {event['title']} is confirmed! Show the QR at entry."
           + (f" View: {link}" if link else ""))
    await send_whatsapp(guest.get("mobile"), msg)
    return {"wa_link": wa_share_link(msg)}
