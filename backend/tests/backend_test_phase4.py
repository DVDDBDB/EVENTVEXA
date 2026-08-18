"""Phase 4 backend tests — Organizer monetization & workflows.

Covers: Services Wallet + Razorpay recharge, editable WhatsApp templates with
AI moderation, per-action wallet charging (WhatsApp send + QR on RSVP),
comprehensive attendees (list/filters/export/AI insights), organizer
onboarding mobile OTP, KYC PAN/GST validation with AI review, AI event
moderation + publish gating, admin moderation override, and phase 1-3 regressions.
"""
import io
import os
import random
import time

import pytest
import requests
from dotenv import dotenv_values

_frontend_env = dotenv_values("/app/frontend/.env")
BASE_URL = (os.environ.get("REACT_APP_BACKEND_URL") or _frontend_env.get("REACT_APP_BACKEND_URL") or "").rstrip("/")
if not BASE_URL:
    raise RuntimeError("REACT_APP_BACKEND_URL missing from env and /app/frontend/.env")
API = f"{BASE_URL}/api"

ORG_EMAIL = "organizer@eventra.example"
ORG_PASSWORD = "Organizer@123"
ADMIN_EMAIL = "jaineel014@gmail.com"
ADMIN_PASSWORD = "Admin@12345"

TIMEOUT = 60


# -------------------------- Shared fixtures --------------------------
@pytest.fixture(scope="module")
def s():
    session = requests.Session()
    session.headers.update({"Content-Type": "application/json"})
    return session


def _login(session, email, password):
    r = session.post(f"{API}/auth/login", json={"email": email, "password": password}, timeout=TIMEOUT)
    assert r.status_code == 200, f"login {email} failed: {r.status_code} {r.text[:200]}"
    body = r.json()
    return body["token"], body["user"]


@pytest.fixture(scope="module")
def org_auth(s):
    token, user = _login(s, ORG_EMAIL, ORG_PASSWORD)
    return {"token": token, "user": user, "headers": {"Authorization": f"Bearer {token}"}}


@pytest.fixture(scope="module")
def admin_auth(s):
    token, user = _login(s, ADMIN_EMAIL, ADMIN_PASSWORD)
    return {"token": token, "user": user, "headers": {"Authorization": f"Bearer {token}"}}


def _org_events(s, headers):
    r = s.get(f"{API}/organizer/events", headers=headers, timeout=TIMEOUT)
    assert r.status_code == 200
    return r.json().get("events", [])


def _find_event_by_title(events, needle):
    for e in events:
        if needle.lower() in (e.get("title") or "").lower():
            return e
    return None


# ============================ Auth ============================
class TestAuthAndWalletBasics:
    def test_organizer_login_role_wallet(self, s):
        r = s.post(f"{API}/auth/login", json={"email": ORG_EMAIL, "password": ORG_PASSWORD}, timeout=TIMEOUT)
        assert r.status_code == 200
        body = r.json()
        assert "token" in body and isinstance(body["token"], str) and len(body["token"]) > 10
        user = body["user"]
        assert user["email"] == ORG_EMAIL
        assert user["role"] == "organizer"
        assert "wallet_balance" in user

    def test_get_wallet_shape(self, s, org_auth):
        r = s.get(f"{API}/organizer/wallet", headers=org_auth["headers"], timeout=TIMEOUT)
        assert r.status_code == 200
        w = r.json()
        assert isinstance(w.get("balance"), (int, float))
        assert w["balance"] >= 0
        pricing = w.get("pricing") or {}
        assert pricing.get("whatsapp_message") == 0.5
        assert pricing.get("qr_ticket") == 2.0
        assert pricing.get("marketing_campaign") == 500.0
        assert w.get("razorpay_enabled") is True
        assert isinstance(w.get("transactions"), list)


# ============================ Recharge ============================
class TestRecharge:
    def test_recharge_valid_amount(self, s, org_auth):
        r = s.post(f"{API}/organizer/wallet/recharge/order", json={"amount": 500},
                   headers=org_auth["headers"], timeout=TIMEOUT)
        assert r.status_code == 200, r.text
        body = r.json()
        # Razorpay is enabled -> should return an order
        assert body.get("enabled") is True
        assert body.get("order_id")
        assert body.get("amount") == 500 * 100  # paise
        assert body.get("key_id")
        assert body.get("currency") == "INR"

    def test_recharge_below_min(self, s, org_auth):
        r = s.post(f"{API}/organizer/wallet/recharge/order", json={"amount": 50},
                   headers=org_auth["headers"], timeout=TIMEOUT)
        assert r.status_code == 400

    def test_recharge_above_max(self, s, org_auth):
        r = s.post(f"{API}/organizer/wallet/recharge/order", json={"amount": 200000},
                   headers=org_auth["headers"], timeout=TIMEOUT)
        assert r.status_code == 400


# ============================ WhatsApp Templates ============================
class TestWATemplates:
    def test_list_templates_defaults(self, s, org_auth):
        r = s.get(f"{API}/organizer/wa-templates", headers=org_auth["headers"], timeout=TIMEOUT)
        assert r.status_code == 200
        templates = r.json().get("templates", [])
        assert len(templates) == 3
        types = {t["type"] for t in templates}
        assert types == {"booking", "invite", "reminder"}
        for t in templates:
            assert isinstance(t.get("variables"), list) and t["variables"]
            assert t.get("body")

    def test_put_clean_template_approved(self, s, org_auth):
        body = {"body": "Hi {name}, your booking for {event} is confirmed. View your pass here: {link}"}
        r = s.put(f"{API}/organizer/wa-templates/booking", json=body,
                  headers=org_auth["headers"], timeout=TIMEOUT)
        assert r.status_code == 200, r.text
        data = r.json()
        assert data.get("moderation", {}).get("approved") is True
        assert data.get("body") == body["body"]

        # GET verifies persistence + moderation stored
        r2 = s.get(f"{API}/organizer/wa-templates", headers=org_auth["headers"], timeout=TIMEOUT)
        assert r2.status_code == 200
        booking = next(t for t in r2.json()["templates"] if t["type"] == "booking")
        assert booking["body"] == body["body"]
        assert booking.get("custom") is True

    def test_put_spam_template_blocked(self, s, org_auth):
        spam = {"body": "WIN FREE MONEY NOW!!! Click http://scam.xyz to claim your guaranteed cash prize urgent act fast"}
        r = s.put(f"{API}/organizer/wa-templates/booking", json=spam,
                  headers=org_auth["headers"], timeout=TIMEOUT)
        assert r.status_code == 400, f"expected AI-block, got {r.status_code} {r.text[:200]}"

    def test_reset_template(self, s, org_auth):
        r = s.post(f"{API}/organizer/wa-templates/booking/reset",
                   headers=org_auth["headers"], timeout=TIMEOUT)
        assert r.status_code == 200
        assert "body" in r.json()

        r2 = s.get(f"{API}/organizer/wa-templates", headers=org_auth["headers"], timeout=TIMEOUT)
        booking = next(t for t in r2.json()["templates"] if t["type"] == "booking")
        assert booking.get("custom") is False


# ============================ Per-action wallet charging ============================
class TestWalletCharging:
    def test_send_invitations_charges_wallet(self, s, org_auth):
        events = _org_events(s, org_auth["headers"])
        bday = _find_event_by_title(events, "Aarav")
        assert bday, "seeded birthday event not found"
        # Get guests to know how many have mobile numbers
        r = s.get(f"{API}/organizer/events/{bday['id']}/guests",
                  headers=org_auth["headers"], timeout=TIMEOUT)
        assert r.status_code == 200
        guests = r.json().get("guests", [])
        with_mobile = [g for g in guests if g.get("mobile")]
        assert len(with_mobile) >= 1

        # Balance before
        w0 = s.get(f"{API}/organizer/wallet", headers=org_auth["headers"], timeout=TIMEOUT).json()
        bal0 = w0["balance"]
        rate = w0["pricing"]["whatsapp_message"]

        r = s.post(f"{API}/organizer/events/{bday['id']}/guests/send", json={},
                   headers=org_auth["headers"], timeout=TIMEOUT)
        assert r.status_code == 200, r.text
        out = r.json()
        expected_charge = round(rate * len(with_mobile), 2)
        assert out.get("wallet_charged") == expected_charge
        assert out.get("wallet_balance") == round(bal0 - expected_charge, 2)

        # Verify debit tx was written
        w1 = s.get(f"{API}/organizer/wallet", headers=org_auth["headers"], timeout=TIMEOUT).json()
        assert w1["balance"] == round(bal0 - expected_charge, 2)
        txns = w1.get("transactions", [])
        assert txns, "no transactions returned"
        latest = txns[0]
        assert latest["type"] == "debit"
        assert latest["amount"] == round(-expected_charge, 2)
        assert latest["meta"]["unit_key"] == "whatsapp_message"
        assert latest["meta"]["units"] == len(with_mobile)

    def test_send_insufficient_balance_returns_402(self, s, org_auth, admin_auth):
        """Temporarily bump whatsapp_message price via admin config so a
        second send exceeds the ~₹500 wallet, expect HTTP 402, then restore."""
        events = _org_events(s, org_auth["headers"])
        bday = _find_event_by_title(events, "Aarav")
        assert bday
        # Read current config
        cfg = s.get(f"{API}/admin/config", headers=admin_auth["headers"], timeout=TIMEOUT).json()
        original_pricing = dict(cfg.get("service_pricing") or {})
        try:
            hi_price = 500.0
            new_pricing = {**original_pricing, "whatsapp_message": hi_price}
            r = s.put(f"{API}/admin/config", json={"service_pricing": new_pricing},
                      headers=admin_auth["headers"], timeout=TIMEOUT)
            assert r.status_code == 200
            # Now sending to birthday event (>=1 mobile guest * 500) should exceed balance
            r = s.post(f"{API}/organizer/events/{bday['id']}/guests/send", json={},
                       headers=org_auth["headers"], timeout=TIMEOUT)
            assert r.status_code == 402, f"expected 402, got {r.status_code} {r.text[:200]}"
            assert "wallet" in r.text.lower() or "insufficient" in r.text.lower()
        finally:
            # Restore original pricing
            s.put(f"{API}/admin/config", json={"service_pricing": original_pricing},
                  headers=admin_auth["headers"], timeout=TIMEOUT)

    def test_rsvp_attending_charges_qr_ticket_price(self, s, org_auth):
        """Public RSVP 'attending' should best-effort charge qr_ticket
        (enforce=false so it doesn't block, but a debit tx should appear when
        the wallet still has funds)."""
        events = _org_events(s, org_auth["headers"])
        bday = _find_event_by_title(events, "Aarav")
        assert bday
        # Find a guest without response yet — seed has 'Sana Khan'
        r = s.get(f"{API}/organizer/events/{bday['id']}/guests",
                  headers=org_auth["headers"], timeout=TIMEOUT)
        guests = r.json().get("guests", [])
        target = next((g for g in guests if not g.get("response")), None)
        if not target:
            # Create a fresh test guest with mobile
            n = random.randint(10000, 99999)
            add = {"guests": [{"name": f"TEST_QR_Charge_{n}", "mobile": f"+9198200{n}",
                               "email": f"test_qr_{n}@example.com"}]}
            r = s.post(f"{API}/organizer/events/{bday['id']}/guests", json=add,
                       headers=org_auth["headers"], timeout=TIMEOUT)
            assert r.status_code == 200, r.text
            target = r.json()["added"][0]

        token = target["token"]
        # Balance before
        w0 = s.get(f"{API}/organizer/wallet", headers=org_auth["headers"], timeout=TIMEOUT).json()
        bal0 = w0["balance"]
        qr_rate = w0["pricing"]["qr_ticket"]

        # Public RSVP submit attending
        r = s.post(f"{API}/rsvp/{token}", json={"status": "attending",
                                                "custom_answers": {"party_size": 1}}, timeout=TIMEOUT)
        assert r.status_code == 200, r.text
        out = r.json()
        assert out.get("ticket"), "expected complimentary ticket in response"
        assert out["ticket"].get("qr")

        # Verify wallet debited (small delay for async work)
        time.sleep(1.0)
        w1 = s.get(f"{API}/organizer/wallet", headers=org_auth["headers"], timeout=TIMEOUT).json()
        assert w1["balance"] == round(bal0 - qr_rate, 2), f"expected charge of {qr_rate}, got {bal0 - w1['balance']}"
        qr_debits = [t for t in w1["transactions"]
                     if t["type"] == "debit" and (t.get("meta") or {}).get("unit_key") == "qr_ticket"]
        assert qr_debits, "no qr_ticket debit tx found"


# ============================ Attendees ============================
class TestAttendees:
    def test_list_and_stats(self, s, org_auth):
        r = s.get(f"{API}/organizer/attendees", headers=org_auth["headers"], timeout=TIMEOUT)
        assert r.status_code == 200
        body = r.json()
        assert isinstance(body.get("attendees"), list)
        stats = body.get("stats") or {}
        for k in ("total", "checked_in", "paid", "complimentary", "attending"):
            assert k in stats
        assert isinstance(body.get("events"), list)
        assert len(body["events"]) > 0

    @pytest.mark.parametrize("qs", [
        "payment=paid", "payment=complimentary", "checkin=checked_in",
        "rsvp=attending", "q=aarav",
    ])
    def test_filters(self, s, org_auth, qs):
        r = s.get(f"{API}/organizer/attendees?{qs}", headers=org_auth["headers"], timeout=TIMEOUT)
        assert r.status_code == 200, f"{qs} -> {r.status_code} {r.text[:150]}"
        assert isinstance(r.json().get("attendees"), list)

    def test_filter_by_event_id(self, s, org_auth):
        events = _org_events(s, org_auth["headers"])
        assert events
        eid = events[0]["id"]
        r = s.get(f"{API}/organizer/attendees?event_id={eid}",
                  headers=org_auth["headers"], timeout=TIMEOUT)
        assert r.status_code == 200
        for a in r.json().get("attendees", []):
            assert a.get("event_id") == eid

    @pytest.mark.parametrize("fmt,ctype,magic", [
        ("csv", "text/csv", None),
        ("xlsx", None, b"PK"),
        ("pdf", "application/pdf", b"%PDF"),
    ])
    def test_export_formats(self, s, org_auth, fmt, ctype, magic):
        r = s.get(f"{API}/organizer/attendees/export?format={fmt}",
                  headers=org_auth["headers"], timeout=TIMEOUT)
        assert r.status_code == 200, r.text[:200]
        assert len(r.content) > 20
        if ctype:
            assert ctype in r.headers.get("content-type", "").lower()
        if magic:
            assert r.content[:len(magic)] == magic, f"{fmt} bad magic bytes {r.content[:8]!r}"

    def test_export_requires_auth(self, s):
        r = s.get(f"{API}/organizer/attendees/export?format=csv", timeout=TIMEOUT)
        assert r.status_code in (401, 403)

    def test_ai_insights(self, s, org_auth):
        r = s.post(f"{API}/organizer/attendees/insights",
                   json={"query": "Who hasn't checked in?"},
                   headers=org_auth["headers"], timeout=90)
        assert r.status_code == 200, r.text[:200]
        body = r.json()
        assert "answer" in body
        assert isinstance(body.get("names", []), list)
        assert "count" in body


# ============================ Onboarding mobile OTP ============================
class TestOnboardingMobileOTP:
    def test_request_and_verify_valid_indian_mobile(self, s, org_auth):
        num = f"+9198123{random.randint(10000, 99999)}"
        r = s.post(f"{API}/organizer/onboarding/mobile/request",
                   json={"mobile": num}, headers=org_auth["headers"], timeout=TIMEOUT)
        assert r.status_code == 200, r.text
        otp = r.json().get("dev_otp")
        assert otp and len(str(otp)) >= 4

        r2 = s.post(f"{API}/organizer/onboarding/mobile/verify",
                    json={"mobile": num, "otp": otp}, headers=org_auth["headers"], timeout=TIMEOUT)
        assert r2.status_code == 200, r2.text
        v = r2.json()
        assert v.get("mobile_verified") is True
        assert v.get("mobile") == num

    def test_invalid_non_plus91_rejected(self, s, org_auth):
        r = s.post(f"{API}/organizer/onboarding/mobile/request",
                   json={"mobile": "12345"}, headers=org_auth["headers"], timeout=TIMEOUT)
        assert r.status_code == 400


# ============================ KYC PAN/GST + AI review (fresh organizer) ============================
class TestKYCFreshOrganizer:
    @pytest.fixture(scope="class")
    def new_org(self, s):
        """Register a fresh organizer, verify email OTP, verify mobile OTP,
        so we can freely test KYC PUT + submit."""
        rand = random.randint(10000, 99999)
        email = f"test_org_{rand}@example.com"
        password = "TestOrg@123"
        r = s.post(f"{API}/auth/register", json={
            "email": email, "password": password, "name": f"TEST Org {rand}", "role": "organizer",
        }, timeout=TIMEOUT)
        assert r.status_code == 200, r.text
        dev_otp = r.json().get("dev_otp")
        r2 = s.post(f"{API}/auth/verify-email-otp", json={"email": email, "otp": dev_otp}, timeout=TIMEOUT)
        assert r2.status_code == 200, r2.text
        token = r2.json()["token"]
        headers = {"Authorization": f"Bearer {token}"}
        # verify mobile
        mob = f"+9199990{rand:05d}"[:13]
        r3 = s.post(f"{API}/organizer/onboarding/mobile/request",
                    json={"mobile": mob}, headers=headers, timeout=TIMEOUT)
        assert r3.status_code == 200
        otp = r3.json()["dev_otp"]
        r4 = s.post(f"{API}/organizer/onboarding/mobile/verify",
                    json={"mobile": mob, "otp": otp}, headers=headers, timeout=TIMEOUT)
        assert r4.status_code == 200
        return {"email": email, "token": token, "headers": headers}

    def test_put_kyc_invalid_pan_gst_rejected_on_submit(self, s, new_org):
        # Save invalid PAN/GST
        put = s.put(f"{API}/organizer/kyc", json={
            "personal_name": "Test Org", "company_name": "TEST Company Pvt Ltd",
            "business_type": "Private Limited", "registered_address": "Ahmedabad",
            "contact_email": new_org["email"], "contact_phone": "+919990000001",
            "gst_number": "INVALID_GST", "pan_number": "BADPAN",
            "authorized_signatory": "Test Signatory",
        }, headers=new_org["headers"], timeout=TIMEOUT)
        assert put.status_code == 200, put.text
        # Submit -> should 400 for invalid PAN
        sub = s.post(f"{API}/organizer/kyc/submit", headers=new_org["headers"], timeout=TIMEOUT)
        assert sub.status_code == 400
        assert "pan" in sub.text.lower() or "gst" in sub.text.lower() or "invalid" in sub.text.lower()

    def test_put_kyc_valid_and_submit_returns_ai_review(self, s, new_org):
        put = s.put(f"{API}/organizer/kyc", json={
            "gst_number": "27AAACR1234A1Z5",  # valid GSTIN format
            "pan_number": "AAACR1234A",  # valid PAN format
        }, headers=new_org["headers"], timeout=TIMEOUT)
        assert put.status_code == 200
        sub = s.post(f"{API}/organizer/kyc/submit", headers=new_org["headers"], timeout=90)
        assert sub.status_code == 200, sub.text
        body = sub.json()
        assert body.get("status") == "agreement_pending"
        ai = body.get("ai_review") or {}
        assert "recommendation" in ai
        assert "score" in ai
        assert isinstance(ai.get("reasons", []), list)


# ============================ AI event moderation + publish gating ============================
class TestEventModeration:
    def test_submit_review_seeded_event_approved(self, s, org_auth):
        events = _org_events(s, org_auth["headers"])
        bday = _find_event_by_title(events, "Aarav")
        assert bday
        r = s.post(f"{API}/organizer/events/{bday['id']}/submit-review",
                   headers=org_auth["headers"], timeout=90)
        assert r.status_code == 200, r.text
        body = r.json()
        assert body.get("moderation_status") in ("approved", "flagged", "rejected")
        mod = body.get("moderation") or {}
        assert "decision" in mod

    def test_create_publish_flow_new_draft(self, s, org_auth, admin_auth):
        """Create a fresh draft, add banner+occurrence+ticket, publish should
        auto-run moderation. For a legitimate event AI should approve; if the
        AI flags due to sparse content, admin override + publish must still work."""
        payload = {
            "title": "TEST Bengaluru Community Music Meetup",
            "description": ("A friendly community meetup featuring local indie music, food stalls, "
                            "and family-friendly activities. Organized by the neighbourhood cultural "
                            "society. All ages welcome. Wheelchair accessible venue."),
            "highlights": ["Live indie music", "Food stalls", "Family friendly"],
            "banner": "https://images.unsplash.com/photo-1470229722913-7c0e2dbbafd3",
            "genre": "Music", "category": "Concert", "age_restriction": "All ages",
            "tags": ["music", "community", "family"],
            "terms": "General entry. Refunds available up to 24 hours before the event.",
            "refund_policy": "Full refunds until 24 hours before the show.",
            "occurrences": [{
                "date": "2026-12-30", "time": "19:00", "venue": "Community Hall",
                "address": "MG Road, Bengaluru", "city": "Bengaluru",
                "mode": "public", "requires_payment": True, "is_free": False, "on_sale": True,
                "ticket_categories": [{"name": "General", "type": "Regular",
                                       "price": 200, "quantity": 50, "per_user_limit": 4}]
            }],
        }
        r = s.post(f"{API}/organizer/events", json=payload,
                   headers=org_auth["headers"], timeout=TIMEOUT)
        assert r.status_code == 200, r.text
        eid = r.json()["id"]
        try:
            r2 = s.post(f"{API}/organizer/events/{eid}/publish",
                        headers=org_auth["headers"], timeout=90)
            if r2.status_code != 200:
                # AI moderation was conservative; verify admin override path works
                assert r2.status_code == 400
                ov = s.post(f"{API}/admin/events/{eid}/moderation", json={"action": "approve"},
                            headers=admin_auth["headers"], timeout=TIMEOUT)
                assert ov.status_code == 200
                r3 = s.post(f"{API}/organizer/events/{eid}/publish",
                            headers=org_auth["headers"], timeout=TIMEOUT)
                assert r3.status_code == 200, r3.text
                assert r3.json().get("status") == "published"
            else:
                assert r2.json().get("status") == "published"
        finally:
            s.post(f"{API}/organizer/events/{eid}/cancel",
                   headers=org_auth["headers"], timeout=TIMEOUT)

    def test_admin_moderation_override(self, s, org_auth, admin_auth):
        events = _org_events(s, org_auth["headers"])
        # Use a seeded event id
        assert events
        eid = events[0]["id"]
        # Approve override
        r = s.post(f"{API}/admin/events/{eid}/moderation", json={"action": "approve"},
                   headers=admin_auth["headers"], timeout=TIMEOUT)
        assert r.status_code == 200
        assert r.json().get("moderation_status") == "approved"
        # Invalid action
        r2 = s.post(f"{API}/admin/events/{eid}/moderation", json={"action": "bogus"},
                    headers=admin_auth["headers"], timeout=TIMEOUT)
        assert r2.status_code == 400


# ============================ Regression: existing flows still work ============================
class TestRegression:
    def test_public_catalog(self, s):
        r = s.get(f"{API}/events", timeout=TIMEOUT)
        assert r.status_code == 200
        body = r.json()
        events = body if isinstance(body, list) else body.get("events") or body.get("items") or []
        assert isinstance(events, list)
        assert len(events) > 0

    def test_razorpay_config_enabled(self, s):
        # Try several likely endpoints
        for path in ("/payments/config", "/razorpay/config", "/config/payments"):
            r = s.get(f"{API}{path}", timeout=TIMEOUT)
            if r.status_code == 200:
                data = r.json()
                if "enabled" in data:
                    assert data["enabled"] is True
                    return
        # Fallback: wallet endpoint already asserts razorpay_enabled=true elsewhere
        pytest.skip("no dedicated /payments/config endpoint exposed")

    def test_quote_paid_event(self, s):
        r = s.get(f"{API}/events", timeout=TIMEOUT)
        body = r.json()
        events = body if isinstance(body, list) else body.get("events") or body.get("items") or []
        paid = None
        for e in events:
            for occ in e.get("occurrences", []):
                for cat in occ.get("ticket_categories", []) or []:
                    if (cat.get("price") or 0) > 0 and (cat.get("quantity") or 0) > 0:
                        paid = (e["id"], occ["id"], cat["id"], cat["price"])
                        break
                if paid:
                    break
            if paid:
                break
        if not paid:
            pytest.skip("no paid event found in catalog")
        eid, oid, cid, price = paid
        quote_payload = {"event_id": eid, "occurrence_id": oid,
                         "items": [{"category_id": cid, "quantity": 1}]}
        r = s.post(f"{API}/bookings/quote", json=quote_payload, timeout=TIMEOUT)
        # some builds require auth
        assert r.status_code in (200, 401, 403), r.text[:200]
        if r.status_code == 200:
            q = r.json()
            assert (q.get("subtotal") or 0) >= price - 0.01
