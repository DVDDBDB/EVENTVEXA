"""E2E check for the Razorpay webhook: signature accept/reject, idempotency,
and refund reconciliation against a throwaway booking. Cleans up after itself."""
import os
import json
import hmac
import hashlib
import httpx
import pymongo
from dotenv import load_dotenv

load_dotenv(override=True)
SECRET = os.environ["RAZORPAY_WEBHOOK_SECRET"]
API = os.environ["API_URL"].rstrip("/")
DB_NAME = os.environ["DB_NAME"]
mc = pymongo.MongoClient(os.environ["MONGO_URL"])
db = mc[DB_NAME]

URL = f"{API}/api/payments/webhook"


def sign(body: str) -> str:
    return hmac.new(SECRET.encode(), body.encode(), hashlib.sha256).hexdigest()


def post(body: str, sig: str):
    return httpx.post(URL, content=body.encode(), timeout=15,
                      headers={"Content-Type": "application/json", "X-Razorpay-Signature": sig})


def main():
    ok = True

    # 1) signed payment.captured (unknown order → no-op but accepted)
    cap = json.dumps({"event": "payment.captured",
                      "payload": {"payment": {"entity": {"id": "pay_whtest1", "order_id": "order_whtest1"}}}})
    r = post(cap, sign(cap))
    print("captured (valid sig):", r.status_code, r.json())
    ok &= r.status_code == 200 and r.json().get("status") == "ok"

    # 2) duplicate → deduped
    r = post(cap, sign(cap))
    print("captured (duplicate):", r.status_code, r.json())
    ok &= r.json().get("status") == "duplicate"

    # 3) bad signature → 400
    r = post(cap, "deadbeef")
    print("captured (bad sig):", r.status_code)
    ok &= r.status_code == 400

    # 4) refund reconciliation on a throwaway booking
    db.bookings.insert_one({"id": "bkg_whtest", "user_id": "user_whtest", "event_title": "WH Test",
                            "razorpay_payment_id": "pay_whtest_refund", "status": "confirmed",
                            "payment_status": "paid", "created_at": "2026-06-01T00:00:00Z"})
    ref = json.dumps({"event": "refund.processed",
                      "payload": {"refund": {"entity": {"id": "rfnd_whtest", "payment_id": "pay_whtest_refund"}}}})
    r = post(ref, sign(ref))
    print("refund (valid sig):", r.status_code, r.json())
    b = db.bookings.find_one({"id": "bkg_whtest"}, {"_id": 0, "status": 1, "payment_status": 1})
    print("booking after refund:", b)
    ok &= r.status_code == 200 and b.get("status") == "refunded" and b.get("payment_status") == "refunded"

    # cleanup
    db.bookings.delete_one({"id": "bkg_whtest"})
    db.notifications.delete_many({"user_id": "user_whtest"})
    db.razorpay_webhooks.delete_many({"key": {"$in": ["payment.captured:pay_whtest1", "refund.processed:rfnd_whtest"]}})

    print("\nRESULT:", "ALL PASS ✅" if ok else "FAIL ❌")


if __name__ == "__main__":
    main()
