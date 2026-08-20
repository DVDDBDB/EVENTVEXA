"""Razorpay payments. Falls back to simulated payments when keys are absent.

A fresh Razorpay client is created per call: the SDK client wraps a
`requests.Session` that is NOT thread-safe, and we call it from a thread pool
(`asyncio.to_thread`). Reusing one global client across threads caused
intermittent "Authentication failed" errors under load.
"""
import os
import time
import hmac
import hashlib
import logging

logger = logging.getLogger("eventra.payments")

KEY_ID = os.environ.get("RAZORPAY_KEY_ID", "")
KEY_SECRET = os.environ.get("RAZORPAY_KEY_SECRET", "")
WEBHOOK_SECRET = os.environ.get("RAZORPAY_WEBHOOK_SECRET", "")

try:
    import razorpay
    _HAS_SDK = True
except Exception as e:  # pragma: no cover
    _HAS_SDK = False
    logger.error(f"Razorpay SDK import failed: {e}")


def enabled() -> bool:
    return bool(_HAS_SDK and KEY_ID and KEY_SECRET)


def key_id() -> str:
    return KEY_ID


def _new_client():
    return razorpay.Client(auth=(KEY_ID, KEY_SECRET))


def create_order(amount_paise: int, receipt: str, notes: dict | None = None) -> dict:
    # Razorpay TEST mode intermittently returns "Authentication failed" under
    # rate limiting; retry a couple of times with backoff before giving up.
    last_err = None
    for attempt in range(3):
        try:
            return _new_client().order.create({
                "amount": int(amount_paise), "currency": "INR",
                "receipt": receipt[:40], "payment_capture": 1, "notes": notes or {},
            })
        except Exception as e:
            last_err = e
            if "authentication failed" in str(e).lower() and attempt < 2:
                logger.warning(f"Razorpay order throttled (attempt {attempt + 1}), retrying…")
                time.sleep(0.8 * (attempt + 1))
                continue
            raise
    raise last_err


def verify_signature(order_id: str, payment_id: str, signature: str) -> bool:
    try:
        _new_client().utility.verify_payment_signature({
            "razorpay_order_id": order_id,
            "razorpay_payment_id": payment_id,
            "razorpay_signature": signature,
        })
        return True
    except Exception as e:
        logger.warning(f"Razorpay signature verification failed: {e}")
        return False


def refund(payment_id: str, amount_paise: int | None = None) -> dict:
    data = {"amount": int(amount_paise)} if amount_paise else {}
    return _new_client().payment.refund(payment_id, data)


def webhook_enabled() -> bool:
    return bool(WEBHOOK_SECRET)


def verify_webhook_signature(raw_body: bytes, signature: str) -> bool:
    if not WEBHOOK_SECRET or not signature:
        return False
    expected = hmac.new(WEBHOOK_SECRET.encode(), raw_body, hashlib.sha256).hexdigest()
    return hmac.compare_digest(expected, signature)
