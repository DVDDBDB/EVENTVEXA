"""WhatsApp delivery — real via Twilio when configured, simulated (logged) otherwise.
To enable real delivery, set TWILIO_ACCOUNT_SID, TWILIO_AUTH_TOKEN and
TWILIO_WHATSAPP_FROM (e.g. 'whatsapp:+14155238886') in backend/.env."""
import os
import logging
from urllib.parse import quote

import httpx

logger = logging.getLogger("eventra.whatsapp")

SID = os.environ.get("TWILIO_ACCOUNT_SID", "")
TOKEN = os.environ.get("TWILIO_AUTH_TOKEN", "")
FROM = os.environ.get("TWILIO_WHATSAPP_FROM", "")


def enabled() -> bool:
    return bool(SID and TOKEN and FROM)


def wa_share_link(text: str) -> str:
    """A tappable wa.me link that opens WhatsApp with the message pre-filled."""
    return "https://wa.me/?text=" + quote(text)


async def send_whatsapp(to_mobile: str, body: str) -> dict:
    if not enabled() or not to_mobile:
        logger.info(f"[SIMULATED WHATSAPP] to={to_mobile}: {body[:100]}")
        return {"status": "simulated"}
    to = to_mobile if str(to_mobile).startswith("whatsapp:") else f"whatsapp:{to_mobile}"
    try:
        async with httpx.AsyncClient(timeout=30) as c:
            r = await c.post(
                f"https://api.twilio.com/2010-04-01/Accounts/{SID}/Messages.json",
                data={"From": FROM, "To": to, "Body": body},
                auth=(SID, TOKEN),
            )
        r.raise_for_status()
        return {"status": "sent", "sid": r.json().get("sid")}
    except Exception as e:
        logger.error(f"WhatsApp send failed to {to_mobile}: {e}")
        return {"status": "failed"}
