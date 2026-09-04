"""Expo push notifications via the Expo Push API (no native SDK needed)."""
import logging
import httpx

logger = logging.getLogger("eventra.push")
EXPO_PUSH_URL = "https://exp.host/--/api/v2/push/send"


def _valid(t):
    return isinstance(t, str) and t.startswith("ExponentPushToken")


async def send_push(tokens, title, body, data=None):
    toks = [t for t in (tokens or []) if _valid(t)]
    if not toks:
        return 0
    messages = [{"to": t, "title": title, "body": body, "sound": "default", "data": data or {}} for t in toks]
    sent = 0
    try:
        async with httpx.AsyncClient(timeout=15) as c:
            for i in range(0, len(messages), 100):
                chunk = messages[i:i + 100]
                r = await c.post(EXPO_PUSH_URL, json=chunk,
                                 headers={"Content-Type": "application/json", "Accept": "application/json"})
                if 200 <= r.status_code < 300:
                    sent += len(chunk)
                else:
                    logger.error(f"Expo push HTTP {r.status_code}: {(r.text or '')[:200]}")
    except Exception as e:
        logger.error(f"Expo push send error: {e}")
    return sent


async def push_to_user(user_id, title, body, data=None):
    from core import db
    u = await db.users.find_one({"id": user_id}, {"_id": 0, "expo_push_token": 1})
    tok = (u or {}).get("expo_push_token")
    return await send_push([tok] if tok else [], title, body, data)
