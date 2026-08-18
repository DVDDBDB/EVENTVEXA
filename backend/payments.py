"""Razorpay payments. Falls back to simulated payments when keys are absent."""
import os
import logging

logger = logging.getLogger("eventra.payments")

KEY_ID = os.environ.get("RAZORPAY_KEY_ID", "")
KEY_SECRET = os.environ.get("RAZORPAY_KEY_SECRET", "")
WEBHOOK_SECRET = os.environ.get("RAZORPAY_WEBHOOK_SECRET", "")

_client = None
if KEY_ID and KEY_SECRET:
    try:
        import razorpay
        _client = razorpay.Client(auth=(KEY_ID, KEY_SECRET))
    except Exception as e:  # pragma: no cover
        logger.error(f"Razorpay init failed: {e}")


def enabled() -> bool:
    return _client is not None


def key_id() -> str:
    return KEY_ID


def create_order(amount_paise: int, receipt: str, notes: dict | None = None) -> dict:
    return _client.order.create({
        "amount": int(amount_paise), "currency": "INR",
        "receipt": receipt[:40], "payment_capture": 1, "notes": notes or {},
    })


def verify_signature(order_id: str, payment_id: str, signature: str) -> bool:
    try:
        _client.utility.verify_payment_signature({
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
    return _client.payment.refund(payment_id, data)
