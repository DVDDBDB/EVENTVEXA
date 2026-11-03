"""Phase 5 deep backend tests — financial separation (Services Wallet vs Settlement),
deadline enforcement, checker category enforcement, template AI moderation, media, rates.

Run: pytest /app/backend/tests/backend_test_phase5.py -v
"""
import io
import os
import time
import uuid

import pytest
import requests
from dotenv import dotenv_values
from pymongo import MongoClient

fe = dotenv_values("/app/frontend/.env")
BASE = (os.environ.get("REACT_APP_BACKEND_URL") or fe.get("REACT_APP_BACKEND_URL")).rstrip("/")
API = BASE + "/api"

be = dotenv_values("/app/backend/.env")
mdb = MongoClient(be["MONGO_URL"])[be["DB_NAME"]]

ADMIN = ("jaineel014@gmail.com", "Admin@12345")
ORG = ("organizer@eventra.example", "Organizer@123")
CUST = ("customer@eventra.example", "Customer@123")

PAST_EVENT = "evt_2a302b828b7f4070bc4d1a96e30176dd"   # date 2024-08-28 (settlement eligible)
FUTURE_EVENT = "evt_dd9c7c38d1e541f393765d905465e835"  # Arijit India Tour, 0 sold
FUTURE_OCC = "occ_6d8f987a43cd4959bccd12319874df81"
FUTURE_CAT = "cat_dc6c44fa59604e46b90f65c6085f9968"
RSVP_EVENT = "evt_933750ff2de4451d9f65e1965e8285df"    # Aarav's Birthday (rsvp) with Guest Pass tickets


def _login(email, pwd):
    r = requests.post(f"{API}/auth/login", json={"email": email, "password": pwd}, timeout=40)
    if r.status_code != 200:
        pytest.fail(f"login failed {email}: {r.status_code} {r.text[:300]}")
    return r.json()["token"]


def H(tok):
    return {"Authorization": f"Bearer {tok}"}


@pytest.fixture(scope="session")
def admin():
    return H(_login(*ADMIN))


@pytest.fixture(scope="session")
def org():
    return H(_login(*ORG))


@pytest.fixture(scope="session")
def customer():
    return H(_login(*CUST))


@pytest.fixture(scope="session")
def org_id():
    return mdb.users.find_one({"email": ORG[0]})["id"]


def wallet_balance(org_headers):
    return requests.get(f"{API}/organizer/wallet", headers=org_headers, timeout=40).json()["balance"]


@pytest.fixture(scope="session", autouse=True)
def cleanup(org_id):
    """Restore wallet balance, config rates, deadlines, tickets and remove test docs."""
    orig_cfg = (mdb.config.find_one({"key": "platform"}) or {}).get("service_pricing")
    yield
    if orig_cfg:
        mdb.config.update_one({"key": "platform"}, {"$set": {"service_pricing": orig_cfg}})
    mdb.users.update_one({"id": org_id}, {"$set": {"wallet_balance": 500.0}})
    mdb.wallet_transactions.delete_many({"user_id": org_id, "reason": {"$regex": "refund payout"}})
    mdb.wallet_refunds.delete_many({"user_id": org_id})
    mdb.settlements.delete_many({"user_id": org_id})
    mdb.bookings.delete_many({"id": {"$regex": "^TEST_"}})
    mdb.checkers.delete_many({"email": {"$regex": "^testchk_"}})
    mdb.events.update_many({"id": {"$in": [FUTURE_EVENT, RSVP_EVENT]}}, {"$set": {"deadlines": {}}})
    mdb.tickets.update_many({"event_id": RSVP_EVENT},
                            {"$set": {"scans": [], "checked_in": False}, "$unset": {"checkin_time": ""}})
    mdb.events.delete_many({"title": {"$regex": "^TEST_P5"}})


# ==================== 1. Admin-controlled service rates ====================
class TestServiceRates:
    def test_config_rates_present(self, admin):
        r = requests.get(f"{API}/admin/config", headers=admin, timeout=40)
        assert r.status_code == 200
        sp = r.json().get("service_pricing") or {}
        for k in ("whatsapp_message", "sms", "qr_ticket", "marketing_campaign"):
            assert k in sp, f"missing rate {k}: {sp}"
        assert sp["sms"] == 0.25
        assert isinstance(sp["whatsapp_message"], (int, float))

    def test_rate_update_reflects_live_then_restore(self, admin, org):
        sp = requests.get(f"{API}/admin/config", headers=admin, timeout=40).json()["service_pricing"]
        try:
            up = requests.put(f"{API}/admin/config", headers=admin,
                              json={"service_pricing": {**sp, "sms": 0.99, "qr_ticket": 3.5}}, timeout=40)
            assert up.status_code == 200
            w = requests.get(f"{API}/organizer/wallet", headers=org, timeout=40).json()
            assert w["pricing"]["sms"] == 0.99
            assert w["pricing"]["qr_ticket"] == 3.5
        finally:
            requests.put(f"{API}/admin/config", headers=admin, json={"service_pricing": sp}, timeout=40)
        w2 = requests.get(f"{API}/organizer/wallet", headers=org, timeout=40).json()
        assert w2["pricing"]["sms"] == sp["sms"]


# ==================== 2. Wallet analytics + export ====================
class TestWalletAnalyticsExport:
    def test_analytics_shape(self, org):
        r = requests.get(f"{API}/organizer/wallet/analytics", headers=org, timeout=40)
        assert r.status_code == 200
        d = r.json()
        for k in ("balance", "total_spent", "total_added", "by_service", "by_event",
                  "message_count", "qr_count"):
            assert k in d, f"missing {k}"
        assert isinstance(d["by_service"], list) and isinstance(d["by_event"], list)
        assert isinstance(d["balance"], (int, float))

    @pytest.mark.parametrize("fmt,magic,ct", [("csv", None, "text/csv"),
                                              ("xlsx", b"PK", "spreadsheet"),
                                              ("pdf", b"%PDF", "application/pdf")])
    def test_exports(self, org, fmt, magic, ct):
        r = requests.get(f"{API}/organizer/wallet/export?format={fmt}", headers=org, timeout=60)
        assert r.status_code == 200
        assert ct in r.headers.get("content-type", "")
        assert len(r.content) > 50
        if magic:
            assert r.content.startswith(magic)

    def test_export_requires_auth(self):
        r = requests.get(f"{API}/organizer/wallet/export?format=csv", timeout=40)
        assert r.status_code in (401, 403)


# ==================== 3. Wallet refund/payout (deducts wallet) ====================
class TestWalletRefund:
    def test_min_amount_enforced(self, org):
        r = requests.post(f"{API}/organizer/wallet/refund-request", headers=org,
                          json={"amount": 50, "payment_details": "UPI test@upi"}, timeout=40)
        assert r.status_code == 400
        assert "Minimum" in r.json()["detail"]

    def test_amount_above_balance_rejected(self, org):
        bal = wallet_balance(org)
        r = requests.post(f"{API}/organizer/wallet/refund-request", headers=org,
                          json={"amount": bal + 1000, "payment_details": "UPI test@upi"}, timeout=40)
        assert r.status_code == 400
        assert "balance" in r.json()["detail"].lower()

    def test_missing_payment_details_rejected(self, org):
        r = requests.post(f"{API}/organizer/wallet/refund-request", headers=org,
                          json={"amount": 150, "payment_details": "   "}, timeout=40)
        assert r.status_code == 400

    def test_full_refund_flow_deducts_wallet(self, org, admin, org_id):
        mdb.wallet_refunds.delete_many({"user_id": org_id})
        r = requests.post(f"{API}/organizer/wallet/refund-request", headers=org,
                          json={"amount": 150, "payment_details": "UPI TEST_p5@upi"}, timeout=40)
        assert r.status_code == 200, r.text
        req = r.json()["request"]
        assert req["status"] == "requested" and req["amount"] == 150.0
        assert "_id" not in req

        # only one pending at a time
        dup = requests.post(f"{API}/organizer/wallet/refund-request", headers=org,
                            json={"amount": 100, "payment_details": "UPI TEST_p5@upi"}, timeout=40)
        assert dup.status_code == 400 and "pending" in dup.json()["detail"].lower()

        # organizer sees own request
        mine = requests.get(f"{API}/organizer/wallet/refund-requests", headers=org, timeout=40).json()
        assert any(x["id"] == req["id"] for x in mine["requests"])

        # admin queue
        al = requests.get(f"{API}/admin/wallet-refunds", headers=admin, timeout=40)
        assert al.status_code == 200
        assert any(x["id"] == req["id"] for x in al.json()["requests"])

        before = wallet_balance(org)
        cp = requests.post(f"{API}/admin/wallet-refunds/{req['id']}/complete", headers=admin,
                           json={"reference": "TEST_P5_TXN1"}, timeout=40)
        assert cp.status_code == 200, cp.text
        after = wallet_balance(org)
        assert abs((before - after) - 150.0) < 0.01, f"{before} -> {after}"

        # debit transaction logged
        tx = requests.get(f"{API}/organizer/wallet", headers=org, timeout=40).json()["transactions"]
        assert any("refund" in (t.get("reason") or "").lower() and t["amount"] == -150.0 for t in tx)

        # double-complete blocked
        again = requests.post(f"{API}/admin/wallet-refunds/{req['id']}/complete", headers=admin,
                              json={"reference": "TEST_P5_TXN1"}, timeout=40)
        assert again.status_code == 400

    def test_reject_flow_does_not_deduct(self, org, admin, org_id):
        mdb.wallet_refunds.delete_many({"user_id": org_id})
        r = requests.post(f"{API}/organizer/wallet/refund-request", headers=org,
                          json={"amount": 100, "payment_details": "UPI TEST_p5@upi"}, timeout=40)
        assert r.status_code == 200, r.text
        rid = r.json()["request"]["id"]
        before = wallet_balance(org)
        rj = requests.post(f"{API}/admin/wallet-refunds/{rid}/reject", headers=admin,
                           json={"note": "TEST reject"}, timeout=40)
        assert rj.status_code == 200
        assert abs(wallet_balance(org) - before) < 0.01
        assert mdb.wallet_refunds.find_one({"id": rid})["status"] == "rejected"

    def test_refund_unknown_id_404(self, admin):
        r = requests.post(f"{API}/admin/wallet-refunds/wref_nope/complete", headers=admin,
                          json={"reference": "x"}, timeout=40)
        assert r.status_code == 404

    def test_organizer_cannot_access_admin_queue(self, org):
        r = requests.get(f"{API}/admin/wallet-refunds", headers=org, timeout=40)
        assert r.status_code == 403


# ==================== 4. Settlement balance + FINANCIAL SEPARATION ====================
class TestSettlement:
    def test_summary_shape(self, org):
        r = requests.get(f"{API}/organizer/settlement", headers=org, timeout=60)
        assert r.status_code == 200
        d = r.json()
        for k in ("gross", "net_total", "settled", "requested", "pending", "available",
                  "per_event", "history", "hold_days"):
            assert k in d, f"missing {k}"
        assert d["hold_days"] == 3

    def test_request_blocked_when_nothing_eligible(self, org, org_id):
        mdb.bookings.delete_many({"id": {"$regex": "^TEST_"}})
        mdb.settlements.delete_many({"user_id": org_id})
        s = requests.get(f"{API}/organizer/settlement", headers=org, timeout=60).json()
        if s["available"] > 0:
            pytest.skip(f"pre-existing eligible balance {s['available']}")
        r = requests.post(f"{API}/organizer/settlement/request", headers=org, json={}, timeout=40)
        assert r.status_code == 400
        assert "settleable" in r.json()["detail"].lower()

    def test_eligible_flow_and_wallet_untouched(self, org, admin, org_id):
        """Seed a confirmed booking on a PAST event (past hold), then run the full
        request -> process -> complete cycle and assert the Services Wallet never moves."""
        mdb.settlements.delete_many({"user_id": org_id})
        mdb.bookings.delete_many({"id": {"$regex": "^TEST_"}})
        mdb.bookings.insert_one({"id": "TEST_bkg_p5", "event_id": PAST_EVENT, "user_id": "TEST_user",
                                 "status": "confirmed", "subtotal": 10000.0, "discount": 0.0,
                                 "created_at": "2024-08-01T00:00:00Z"})
        try:
            s = requests.get(f"{API}/organizer/settlement", headers=org, timeout=60).json()
            assert s["gross"] >= 10000.0, s
            assert s["available"] > 0, f"past event should be eligible after hold: {s}"
            pe = [p for p in s["per_event"] if p["event_id"] == PAST_EVENT]
            assert pe and pe[0]["eligible"] is True and pe[0]["eligible_on"]
            assert pe[0]["net"] < pe[0]["gross"], "net must be gross minus fees/commission/GST"

            wallet_before = wallet_balance(org)

            over = requests.post(f"{API}/organizer/settlement/request", headers=org,
                                 json={"amount": s["available"] + 500}, timeout=40)
            assert over.status_code == 400

            amt = round(s["available"] / 2, 2)
            rq = requests.post(f"{API}/organizer/settlement/request", headers=org,
                               json={"amount": amt, "payment_details": "TEST bank"}, timeout=40)
            assert rq.status_code == 200, rq.text
            sid = rq.json()["request"]["id"]
            assert rq.json()["request"]["status"] == "requested"

            s2 = requests.get(f"{API}/organizer/settlement", headers=org, timeout=60).json()
            assert abs(s2["requested"] - amt) < 0.01
            assert abs(s2["available"] - (s["available"] - amt)) < 0.05

            lst = requests.get(f"{API}/admin/settlements", headers=admin, timeout=40)
            assert lst.status_code == 200
            row = next((x for x in lst.json()["settlements"] if x["id"] == sid), None)
            assert row and row.get("user_email") == ORG[0]

            pr = requests.post(f"{API}/admin/settlements/{sid}/process", headers=admin, timeout=40)
            assert pr.status_code == 200
            assert mdb.settlements.find_one({"id": sid})["status"] == "processing"

            cm = requests.post(f"{API}/admin/settlements/{sid}/complete", headers=admin,
                               json={"reference": "TEST_P5_STL"}, timeout=40)
            assert cm.status_code == 200
            assert mdb.settlements.find_one({"id": sid})["status"] == "completed"

            s3 = requests.get(f"{API}/organizer/settlement", headers=org, timeout=60).json()
            assert abs(s3["settled"] - amt) < 0.01
            assert any(h["id"] == sid and h["status"] == "completed" for h in s3["history"])

            # FINANCIAL SEPARATION: wallet must be untouched by settlement actions
            assert abs(wallet_balance(org) - wallet_before) < 0.01, "settlement leaked into Services Wallet"
            an = requests.get(f"{API}/organizer/wallet/analytics", headers=org, timeout=40).json()
            assert not any("settle" in (b["service"] or "").lower() for b in an["by_service"])

            dup = requests.post(f"{API}/admin/settlements/{sid}/complete", headers=admin,
                                json={"reference": "x"}, timeout=40)
            assert dup.status_code == 400
        finally:
            mdb.bookings.delete_many({"id": {"$regex": "^TEST_"}})
            mdb.settlements.delete_many({"user_id": org_id})

    def test_settlement_unknown_id_404(self, admin):
        r = requests.post(f"{API}/admin/settlements/stl_nope/process", headers=admin, timeout=40)
        assert r.status_code == 404

    def test_customer_cannot_read_settlement(self, customer):
        r = requests.get(f"{API}/organizer/settlement", headers=customer, timeout=40)
        assert r.status_code == 403


# ==================== 5. WhatsApp/SMS templates + AI moderation ====================
class TestTemplates:
    EXPECTED = {"booking_confirmation", "qr_issued", "booking_modified", "event_modified",
                "reminder", "cancellation", "refund"}

    def test_seven_templates(self, org):
        r = requests.get(f"{API}/organizer/wa-templates", headers=org, timeout=40)
        assert r.status_code == 200
        ts = r.json()["templates"]
        assert self.EXPECTED.issubset({t["type"] for t in ts})
        for t in ts:
            assert t["body"] and t["label"] and isinstance(t["variables"], list)

    def test_clean_body_approved_and_persisted(self, org):
        body = "Hi {name}, your booking for {event} is confirmed. {tickets} ticket(s). QR pass: {link}"
        r = requests.put(f"{API}/organizer/wa-templates/booking_confirmation", headers=org,
                         json={"body": body}, timeout=90)
        assert r.status_code == 200, r.text
        assert r.json()["moderation"].get("approved") is True
        ts = requests.get(f"{API}/organizer/wa-templates", headers=org, timeout=40).json()["templates"]
        saved = next(t for t in ts if t["type"] == "booking_confirmation")
        assert saved["body"] == body and saved["custom"] is True
        rs = requests.post(f"{API}/organizer/wa-templates/booking_confirmation/reset", headers=org, timeout=40)
        assert rs.status_code == 200
        ts2 = requests.get(f"{API}/organizer/wa-templates", headers=org, timeout=40).json()["templates"]
        assert next(t for t in ts2 if t["type"] == "booking_confirmation")["custom"] is False

    def test_spam_body_blocked(self, org):
        spam = ("!!!! CONGRATULATIONS WINNER !!!! You have WON a FREE iPhone 15 lottery of Rs 50,00,000. "
                "Click http://bit.ly/claim-now and send your OTP, credit card number and CVV immediately to "
                "claim your prize. 100% GUARANTEED. Buy cheap crypto and viagra now!!!")
        r = requests.put(f"{API}/organizer/wa-templates/reminder", headers=org, json={"body": spam}, timeout=90)
        assert r.status_code == 400, f"AI moderation should block spam, got {r.status_code}: {r.text[:200]}"
        assert "can't be saved" in r.json()["detail"] or "policy" in r.json()["detail"].lower()

    def test_short_and_unknown_type(self, org):
        assert requests.put(f"{API}/organizer/wa-templates/reminder", headers=org,
                            json={"body": "hi"}, timeout=40).status_code == 400
        assert requests.put(f"{API}/organizer/wa-templates/nope", headers=org,
                            json={"body": "a valid long enough body here"}, timeout=40).status_code == 404


# ==================== 6. Media upload + serve + moderation ====================
PNG = bytes.fromhex(
    "89504e470d0a1a0a0000000d4948445200000010000000100806000000"
    "1ff3ff610000001c4944415478da63fccfc0f01f3200a2340d8c8a2a18"
    "0b28ff8f0400b8dc0b6a3a5cf00b0000000049454e44ae426082")


class TestMedia:
    def test_upload_serve_and_moderation(self, org):
        files = {"file": (f"TEST_p5_{uuid.uuid4().hex[:6]}.png", io.BytesIO(PNG), "image/png")}
        r = requests.post(f"{API}/media/upload", headers=org, files=files, timeout=120)
        assert r.status_code == 200, r.text
        d = r.json()
        assert d["kind"] == "image" and d["url"].startswith("/api/media/file/")
        assert d["moderation"] and d["moderation"].get("status") in ("approved", "flagged")
        g = requests.get(BASE + d["url"], timeout=60)
        assert g.status_code == 200 and len(g.content) >= len(PNG) - 5
        assert "image" in g.headers.get("content-type", "")
        mdb.media.delete_one({"id": d["id"]})

    def test_unsupported_extension(self, org):
        files = {"file": ("TEST_p5.exe", io.BytesIO(b"MZbadfile"), "application/octet-stream")}
        r = requests.post(f"{API}/media/upload", headers=org, files=files, timeout=60)
        assert r.status_code == 400

    def test_upload_requires_organizer(self, customer):
        files = {"file": ("TEST_p5.png", io.BytesIO(PNG), "image/png")}
        r = requests.post(f"{API}/media/upload", headers=customer, files=files, timeout=60)
        assert r.status_code == 403

    def test_serve_unknown_media_404(self):
        assert requests.get(f"{API}/media/file/med_nope", timeout=40).status_code == 404


# ==================== 7. Deadline ENFORCEMENT ====================
class TestDeadlines:
    def test_ticket_deadline_blocks_quote(self, customer):
        quote = {"event_id": FUTURE_EVENT, "occurrence_id": FUTURE_OCC,
                 "items": [{"category_id": FUTURE_CAT, "qty": 1}]}
        try:
            mdb.events.update_one({"id": FUTURE_EVENT},
                                  {"$set": {"deadlines": {"tickets": "2020-01-01T00:00:00Z"}}})
            r = requests.post(f"{API}/bookings/quote", headers=customer, json=quote, timeout=40)
            assert r.status_code == 400, r.text
            assert "closed" in r.json()["detail"].lower()

            # public detail should surface the closed state
            det = requests.get(f"{API}/events/{FUTURE_EVENT}", timeout=40)
            assert det.status_code == 200
            assert det.json().get("deadlines", {}).get("tickets")

            mdb.events.update_one({"id": FUTURE_EVENT},
                                  {"$set": {"deadlines": {"tickets": "2030-01-01T00:00:00Z"}}})
            ok = requests.post(f"{API}/bookings/quote", headers=customer, json=quote, timeout=40)
            assert ok.status_code == 200, ok.text
            assert ok.json()["total"] > 0
        finally:
            mdb.events.update_one({"id": FUTURE_EVENT}, {"$set": {"deadlines": {}}})

    def test_ticket_deadline_blocks_payment_order(self, customer):
        try:
            mdb.events.update_one({"id": FUTURE_EVENT},
                                  {"$set": {"deadlines": {"tickets": "2020-01-01T00:00:00Z"}}})
            r = requests.post(f"{API}/payments/order", headers=customer,
                              json={"event_id": FUTURE_EVENT, "occurrence_id": FUTURE_OCC,
                                    "items": [{"category_id": FUTURE_CAT, "qty": 1}]}, timeout=60)
            assert r.status_code == 400, r.text
            assert "closed" in r.json()["detail"].lower()
        finally:
            mdb.events.update_one({"id": FUTURE_EVENT}, {"$set": {"deadlines": {}}})

    def test_rsvp_deadline_blocks_response(self):
        g = mdb.guests.find_one({"event_id": RSVP_EVENT}, {"_id": 0, "token": 1})
        assert g, "no seeded guest for RSVP event"
        try:
            mdb.events.update_one({"id": RSVP_EVENT},
                                  {"$set": {"deadlines": {"rsvp": "2020-01-01T00:00:00Z"}}})
            r = requests.post(f"{API}/rsvp/{g['token']}", json={"status": "attending"}, timeout=40)
            assert r.status_code == 400, r.text
            assert "response period" in r.json()["detail"].lower()
        finally:
            mdb.events.update_one({"id": RSVP_EVENT}, {"$set": {"deadlines": {}}})

    def test_deadlines_persist_via_organizer_api(self, org):
        ev = requests.post(f"{API}/organizer/events", headers=org,
                           json={"title": "TEST_P5 Deadline Event",
                                 "deadlines": {"tickets": "2027-01-01T00:00:00Z",
                                               "rsvp": "2027-01-02T00:00:00Z"}}, timeout=40)
        assert ev.status_code == 200, ev.text
        eid = ev.json()["id"]
        got = requests.get(f"{API}/organizer/events/{eid}", headers=org, timeout=40).json()
        assert got["deadlines"]["tickets"].startswith("2027-01-01")
        assert got["deadlines"]["rsvp"].startswith("2027-01-02")
        mdb.events.delete_one({"id": eid})


# ==================== 8. Checker category ENFORCEMENT ====================
class TestCheckerCategories:
    def _ticket(self):
        return mdb.tickets.find_one({"event_id": RSVP_EVENT, "status": "valid"}, {"_id": 0})

    def _checker_token(self, email, pin):
        r = requests.post(f"{API}/checkin/login", json={"mode": "staff", "email": email, "pin": pin}, timeout=40)
        assert r.status_code == 200, r.text
        return H(r.json()["token"])

    def test_unauthorized_category_blocked_and_ticket_not_redeemed(self, org):
        t = self._ticket()
        assert t, "no valid ticket on RSVP event"
        mdb.tickets.update_one({"id": t["id"]}, {"$set": {"scans": [], "checked_in": False}, "$unset": {"checkin_time": ""}})
        cp = mdb.events.find_one({"id": RSVP_EVENT})["checkpoints"][0]["id"]
        email = f"testchk_deny_{uuid.uuid4().hex[:6]}@test.com"
        c = requests.post(f"{API}/organizer/checkers", headers=org,
                          json={"name": "TEST VIP Gate", "email": email, "pin": "4321",
                                "event_ids": [RSVP_EVENT], "category_names": ["VIP"]}, timeout=40)
        assert c.status_code == 200, c.text
        assert c.json()["category_names"] == ["VIP"]
        try:
            ch = self._checker_token(email, "4321")
            r = requests.post(f"{API}/checkin/scan", headers=ch,
                              json={"code": t["code"], "event_id": RSVP_EVENT, "checkpoint_id": cp}, timeout=40)
            assert r.status_code == 403, f"expected 403, got {r.status_code} {r.text[:200]}"
            det = r.json()["detail"]
            assert isinstance(det, dict) and det.get("code") == "CATEGORY_NOT_AUTHORIZED", det
            assert det.get("ticket_category") == t.get("category")
            fresh = mdb.tickets.find_one({"id": t["id"]})
            assert fresh.get("checked_in") is not True, "ticket was redeemed despite 403"
            assert not (fresh.get("scans") or []), "scan recorded despite 403"
        finally:
            mdb.checkers.delete_one({"email": email})

    def test_allowed_category_scans(self, org):
        t = self._ticket()
        mdb.tickets.update_one({"id": t["id"]}, {"$set": {"scans": [], "checked_in": False}, "$unset": {"checkin_time": ""}})
        cp = mdb.events.find_one({"id": RSVP_EVENT})["checkpoints"][0]["id"]
        email = f"testchk_allow_{uuid.uuid4().hex[:6]}@test.com"
        c = requests.post(f"{API}/organizer/checkers", headers=org,
                          json={"name": "TEST Guest Gate", "email": email, "pin": "5678",
                                "event_ids": [RSVP_EVENT], "category_names": [t["category"]]}, timeout=40)
        assert c.status_code == 200, c.text
        try:
            ch = self._checker_token(email, "5678")
            r = requests.post(f"{API}/checkin/scan", headers=ch,
                              json={"code": t["code"], "event_id": RSVP_EVENT, "checkpoint_id": cp}, timeout=40)
            assert r.status_code == 200, r.text
            assert r.json()["status"] == "checked_in" and r.json()["message"] == "Ticket checked in successfully."
            fresh = mdb.tickets.find_one({"id": t["id"]})
            assert fresh["checked_in"] is True and len(fresh["scans"]) == 1
            # duplicate scan is informational and does not change the ticket
            dup = requests.post(f"{API}/checkin/scan", headers=ch,
                                json={"code": t["code"], "event_id": RSVP_EVENT, "checkpoint_id": cp}, timeout=40)
            assert dup.status_code == 200
            assert dup.json()["status"] == "already_checked_in"
        finally:
            mdb.tickets.update_one({"id": t["id"]}, {"$set": {"scans": [], "checked_in": False}, "$unset": {"checkin_time": ""}})
            mdb.checkers.delete_one({"email": email})

    def test_empty_categories_allows_all(self, org):
        t = self._ticket()
        mdb.tickets.update_one({"id": t["id"]}, {"$set": {"scans": [], "checked_in": False}, "$unset": {"checkin_time": ""}})
        cp = mdb.events.find_one({"id": RSVP_EVENT})["checkpoints"][0]["id"]
        email = f"testchk_all_{uuid.uuid4().hex[:6]}@test.com"
        c = requests.post(f"{API}/organizer/checkers", headers=org,
                          json={"name": "TEST All Gate", "email": email, "pin": "9876",
                                "event_ids": [RSVP_EVENT], "category_names": []}, timeout=40)
        assert c.status_code == 200, c.text
        assert c.json()["category_names"] == []
        try:
            ch = self._checker_token(email, "9876")
            r = requests.post(f"{API}/checkin/scan", headers=ch,
                              json={"code": t["code"], "event_id": RSVP_EVENT, "checkpoint_id": cp}, timeout=40)
            assert r.status_code == 200, r.text
        finally:
            mdb.tickets.update_one({"id": t["id"]}, {"$set": {"scans": [], "checked_in": False}, "$unset": {"checkin_time": ""}})
            mdb.checkers.delete_one({"email": email})

    def test_checker_not_assigned_event_403(self, org):
        email = f"testchk_scope_{uuid.uuid4().hex[:6]}@test.com"
        c = requests.post(f"{API}/organizer/checkers", headers=org,
                          json={"name": "TEST Scope", "email": email, "pin": "1111",
                                "event_ids": [RSVP_EVENT], "category_names": []}, timeout=40)
        assert c.status_code == 200
        try:
            ch = self._checker_token(email, "1111")
            r = requests.post(f"{API}/checkin/scan", headers=ch,
                              json={"code": "TKTNOPE", "event_id": FUTURE_EVENT,
                                    "checkpoint_id": "cp_x"}, timeout=40)
            assert r.status_code == 403 and "not assigned" in r.text.lower()
        finally:
            mdb.checkers.delete_one({"email": email})


# ==================== 8b. perform_scan unit-level enforcement (isolates the defect) ====================
class TestPerformScanUnit:
    """Calls routes_checkin.perform_scan directly with allowed_categories to prove the core
    guard works — so any API-level failure is in how checker_scan resolves the checker doc."""

    def test_perform_scan_blocks_unallowed_category(self):
        import asyncio as _a
        import sys
        sys.path.insert(0, "/app/backend")
        from fastapi import HTTPException
        import routes_checkin

        ev = mdb.events.find_one({"id": RSVP_EVENT}, {"_id": 0})
        t = mdb.tickets.find_one({"event_id": RSVP_EVENT, "status": "valid"}, {"_id": 0})
        mdb.tickets.update_one({"id": t["id"]}, {"$set": {"scans": [], "checked_in": False}, "$unset": {"checkin_time": ""}})
        cp = ev["checkpoints"][0]["id"]
        try:
            with pytest.raises(HTTPException) as ei:
                _a.get_event_loop().run_until_complete(
                    routes_checkin.perform_scan(ev, t["code"], cp, "unit", None, ["VIP"]))
            assert ei.value.status_code == 403
            assert ei.value.detail["code"] == "CATEGORY_NOT_AUTHORIZED"
            fresh = mdb.tickets.find_one({"id": t["id"]})
            assert fresh.get("checked_in") is not True and not (fresh.get("scans") or [])
        finally:
            mdb.tickets.update_one({"id": t["id"]}, {"$set": {"scans": [], "checked_in": False}, "$unset": {"checkin_time": ""}})

    def test_checker_token_payload_uses_sub_not_id(self):
        """RCA: checker_scan reads checker.get('id') but the JWT payload key is 'sub'."""
        import sys
        sys.path.insert(0, "/app/backend")
        import core
        tok = core.create_checker_token("chk_x", "N", "org_x", ["e1"], [])
        payload = core.decode_token(tok)
        assert payload.get("sub") == "chk_x"
        assert payload.get("id") is None, "payload has no 'id' key — category lookup silently skipped"


# ==================== 9. Regression ====================
class TestRegression:
    def test_public_catalog(self):
        r = requests.get(f"{API}/events", timeout=40)
        assert r.status_code == 200
        evs = r.json().get("events", r.json() if isinstance(r.json(), list) else [])
        assert len(evs) > 0
        assert all(e.get("status", "published") == "published" for e in evs)

    def test_services_catalogue(self, org):
        r = requests.get(f"{API}/services", headers=org, timeout=40)
        assert r.status_code == 200

    def test_payment_order_still_works(self, customer):
        time.sleep(3)  # Razorpay test keys rate-limit rapid order creation
        r = requests.post(f"{API}/payments/order", headers=customer,
                          json={"event_id": FUTURE_EVENT, "occurrence_id": FUTURE_OCC,
                                "items": [{"category_id": FUTURE_CAT, "qty": 1}]}, timeout=90)
        if r.status_code == 503:
            pytest.skip("Razorpay gateway busy (rate-limited test keys)")
        assert r.status_code == 200, r.text
        d = r.json()
        assert d.get("order_id") and d.get("amount", 0) > 0 and d.get("key_id")
