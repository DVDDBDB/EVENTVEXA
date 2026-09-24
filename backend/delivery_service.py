"""Ticket delivery: build branded PDF, email it (Resend) with a download link,
and send a WhatsApp notification (simulated unless Twilio is configured)."""
import os
import logging

from core import db, now_iso
from email_service import send_ticket_email
from whatsapp_service import send_whatsapp, wa_share_link
from pdf_service import build_ticket_pdf

logger = logging.getLogger("eventra.delivery")
APP_BASE_URL = os.environ.get("APP_BASE_URL", "").rstrip("/")


async def deliver_tickets(booking_id: str):
    b = await db.bookings.find_one({"id": booking_id}, {"_id": 0})
    if not b:
        return
    user = await db.users.find_one({"id": b["user_id"]}, {"_id": 0})
    tickets = await db.tickets.find({"booking_id": booking_id}, {"_id": 0}).to_list(50)

    email_id = None
    try:
        pdf = build_ticket_pdf(b, tickets)
    except Exception as e:
        logger.error(f"PDF build failed for {booking_id}: {e}")
        pdf = None

    if user and user.get("email") and pdf:
        try:
            email_id = await send_ticket_email(to=user["email"], name=user.get("name"),
                                               booking=b, tickets=tickets, app_url=APP_BASE_URL, pdf_bytes=pdf)
        except Exception as e:
            logger.error(f"Ticket email failed for {booking_id}: {e}")

    first = tickets[0] if tickets else None
    tlink = f"{APP_BASE_URL}/t/{first['share_token']}" if (first and APP_BASE_URL) else (f"{APP_BASE_URL}/bookings/{booking_id}" if APP_BASE_URL else "")
    msg = (f"Your EventVexa ticket for {b['event_title']} ({b.get('occurrence_label','')}) is confirmed. "
           f"{b.get('ticket_count', len(tickets))} ticket(s)." + (f" View: {tlink}" if tlink else ""))
    wa = await send_whatsapp(user.get("mobile") if user else None, msg)

    await db.bookings.update_one({"id": booking_id}, {"$set": {
        "delivery": {"email_id": email_id, "whatsapp": wa.get("status"), "pdf_ready": bool(pdf), "at": now_iso()},
        "whatsapp_link": wa_share_link(msg),
    }})

    if user:
        try:
            from push_service import push_to_user
            await push_to_user(b["user_id"], "Tickets confirmed 🎟️",
                               f"{b.get('ticket_count', len(tickets))} ticket(s) for {b['event_title']}",
                               {"type": "booking", "booking_id": booking_id})
        except Exception as e:
            logger.error(f"push failed for {booking_id}: {e}")
