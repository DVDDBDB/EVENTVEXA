"""Platform cron endpoints. Auth via WEBHOOK_CRON_SECRET (Bearer).
Endpoints ACK 2xx immediately and background the real work."""
import os
import hmac
import logging
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

from fastapi import APIRouter, Request, HTTPException, BackgroundTasks

from core import db, now_iso, notify
from email_service import send_reminder_email, record_email_event
from whatsapp_service import send_whatsapp

router = APIRouter()
logger = logging.getLogger("eventra.cron")

SECRET = os.environ.get("WEBHOOK_CRON_SECRET", "")
APP_BASE_URL = os.environ.get("APP_BASE_URL", "").rstrip("/")
IST = ZoneInfo("Asia/Kolkata")
ATTENDING = {"attending", "confirmed"}


def _auth(request: Request):
    auth = request.headers.get("Authorization", "")
    token = auth[7:] if auth.startswith("Bearer ") else ""
    if not SECRET or not hmac.compare_digest(token, SECRET):
        raise HTTPException(status_code=401, detail="Unauthorized")


@router.post("/cron/reminders")
async def cron_reminders(request: Request, background: BackgroundTasks):
    # Cron endpoints must ack 2xx immediately; enqueue/background the actual work.
    _auth(request)
    try:
        env = await request.json()
    except Exception:
        env = {}
    run_id = request.headers.get("X-Webhook-Id") or env.get("run_id") or now_iso()
    if await db.cron_runs.find_one({"run_id": run_id}):
        return {"status": "duplicate"}
    await db.cron_runs.insert_one({"run_id": run_id, "job": "reminders", "created_at": now_iso()})
    background.add_task(run_event_reminders, run_id)
    return {"status": "accepted", "run_id": run_id}


async def run_event_reminders(run_id: str) -> dict:
    tomorrow = (datetime.now(IST) + timedelta(days=1)).strftime("%Y-%m-%d")
    events = await db.events.find({"status": "published"}, {"_id": 0}).to_list(1000)
    sent = 0
    for ev in events:
        for occ in ev.get("occurrences", []):
            if (occ.get("date") or "")[:10] != tomorrow:
                continue
            when = f"{occ.get('date','')[:10]} · {occ.get('time') or 'TBA'} at {occ.get('venue','')}, {occ.get('city','')}"
            # paid / confirmed ticket holders
            bookings = await db.bookings.find(
                {"occurrence_id": occ["id"], "status": "confirmed", "reminded_on": {"$ne": tomorrow}},
                {"_id": 0}).to_list(2000)
            for b in bookings:
                user = await db.users.find_one({"id": b["user_id"]}, {"_id": 0})
                if not user:
                    continue
                link = f"{APP_BASE_URL}/bookings/{b['id']}" if APP_BASE_URL else ""
                await _remind(user.get("email"), user.get("mobile"), user.get("name"),
                              ev["title"], when, "Your event is tomorrow", link, "ticket", user["id"])
                await db.bookings.update_one({"id": b["id"]}, {"$set": {"reminded_on": tomorrow}})
                sent += 1
            # RSVP / invite guests who said attending / confirmed
            guests = await db.guests.find(
                {"event_id": ev["id"], "occurrence_id": occ["id"],
                 "response.status": {"$in": list(ATTENDING)}, "reminded_on": {"$ne": tomorrow}},
                {"_id": 0}).to_list(5000)
            for g in guests:
                link = f"{APP_BASE_URL}/rsvp/{g['token']}" if APP_BASE_URL else ""
                await _remind(g.get("email"), g.get("mobile"), g.get("name"),
                              ev["title"], when, "See you tomorrow!", link, "rsvp")
                await db.guests.update_one({"id": g["id"]}, {"$set": {"reminded_on": tomorrow}})
                sent += 1
    logger.info(f"[reminders {run_id}] tomorrow={tomorrow} sent={sent}")
    return {"tomorrow": tomorrow, "sent": sent}


async def _remind(email, mobile, name, title, when, heading, link, kind, user_id=None):
    if email:
        try:
            await send_reminder_email(to=email, name=name, event_title=title, when=when,
                                      heading=heading, app_link=link, kind=kind)
        except Exception as e:
            logger.error(f"reminder email failed to {email}: {e}")
    body = f"Reminder: {title} is tomorrow — {when}." + (f" Details: {link}" if link else "")
    await send_whatsapp(mobile, body)
    if user_id:
        try:
            from push_service import push_to_user
            await push_to_user(user_id, f"{title} is tomorrow", when, {"type": "reminder"})
            await notify(user_id, "push", "reminder", f"{title} is tomorrow", when)
        except Exception as e:
            logger.error(f"reminder push failed for {user_id}: {e}")


@router.post("/cron/auto-settle")
async def cron_auto_settle(request: Request, background: BackgroundTasks):
    # Cron endpoints must ack 2xx immediately; enqueue/background the actual work.
    _auth(request)
    try:
        env = await request.json()
    except Exception:
        env = {}
    run_id = request.headers.get("X-Webhook-Id") or env.get("run_id") or now_iso()
    if await db.cron_runs.find_one({"run_id": run_id}):
        return {"status": "duplicate"}
    await db.cron_runs.insert_one({"run_id": run_id, "job": "auto-settle", "created_at": now_iso()})
    background.add_task(run_auto_settlement, run_id)
    return {"status": "accepted", "run_id": run_id}


async def run_auto_settlement(run_id: str):
    import routes_finance
    res = await routes_finance.auto_settle_eligible()
    logger.info(f"[auto-settle {run_id}] {res}")
    return res



# ---------------- Resend delivery webhook (delivered / bounced / complained) ----------------
RESEND_WEBHOOK_SECRET = os.environ.get("RESEND_WEBHOOK_SECRET", "")


@router.post("/webhooks/resend")
async def resend_webhook(request: Request):
    raw = await request.body()
    if RESEND_WEBHOOK_SECRET:
        try:
            from svix.webhooks import Webhook
            Webhook(RESEND_WEBHOOK_SECRET).verify(raw, dict(request.headers))
        except ImportError:
            logger.warning("svix not installed; accepting Resend webhook without signature verification")
        except Exception:
            raise HTTPException(status_code=400, detail="Invalid signature")
    try:
        payload = await request.json()
    except Exception:
        payload = {}
    etype = payload.get("type")
    data = payload.get("data") or {}
    email_id = data.get("email_id") or data.get("id")
    matched = await record_email_event(email_id, etype)
    return {"ok": True, "matched": matched}
