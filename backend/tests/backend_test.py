"""Eventra backend end-to-end tests using pytest.
Covers: auth, discovery, AI find, booking engine, rewards, payment methods,
organizer onboarding gating & KYC, AI event draft, events CRUD, package builder,
copilot, analytics/settlements, check-in, admin.
"""
import os
import re
import uuid
import time
from pathlib import Path

import pytest
import requests
from dotenv import dotenv_values

frontend_env = dotenv_values("/app/frontend/.env")
base_url = os.environ.get("REACT_APP_BACKEND_URL") or frontend_env.get("REACT_APP_BACKEND_URL")
if not base_url:
    raise RuntimeError("REACT_APP_BACKEND_URL missing")
BASE = base_url.rstrip("/") + "/api"


def _hdr(token):
    return {"Authorization": f"Bearer {token}", "Content-Type": "application/json"}


# ---------------- Fixtures ----------------
@pytest.fixture(scope="session")
def creds():
    p = Path("/app/memory/test_credentials.md").read_text()
    def find(label):
        m = re.search(rf"{label}.*?Email:\s*(\S+).*?Password:\s*(\S+)", p, re.S)
        return {"email": m.group(1), "password": m.group(2)}
    return {
        "admin": find("## Admin"),
        "organizer": find("## Demo Organizer"),
        "customer": find("## Demo Customer"),
    }


def _login(email, password):
    r = requests.post(f"{BASE}/auth/login", json={"email": email, "password": password}, timeout=30)
    assert r.status_code == 200, f"Login failed {email}: {r.status_code} {r.text[:300]}"
    j = r.json()
    return j["token"], j["user"]


@pytest.fixture(scope="session")
def customer_token(creds):
    tok, _ = _login(creds["customer"]["email"], creds["customer"]["password"])
    return tok


@pytest.fixture(scope="session")
def organizer_token(creds):
    tok, _ = _login(creds["organizer"]["email"], creds["organizer"]["password"])
    return tok


@pytest.fixture(scope="session")
def admin_token(creds):
    tok, _ = _login(creds["admin"]["email"], creds["admin"]["password"])
    return tok


# ---------------- Auth: register/verify/forgot ----------------
class TestAuthFlow:
    def test_register_verify_forgot_change_password(self):
        email = f"TEST_cust_{uuid.uuid4().hex[:8]}@example.com"
        password = "Passw0rd!"
        # register
        r = requests.post(f"{BASE}/auth/register", json={
            "email": email, "password": password, "role": "customer",
            "first_name": "T", "last_name": "User"
        }, timeout=30)
        assert r.status_code == 200, r.text
        dev_otp = r.json().get("dev_otp")
        assert dev_otp, "register missing dev_otp"

        # verify
        r = requests.post(f"{BASE}/auth/verify-email-otp", json={"email": email, "otp": dev_otp}, timeout=30)
        assert r.status_code == 200, r.text
        j = r.json()
        assert "token" in j and j["user"]["email"] == email.lower()
        assert j["user"]["email_verified"] is True
        token = j["token"]

        # rewards welcome bonus for customer
        r = requests.get(f"{BASE}/rewards", headers=_hdr(token), timeout=20)
        assert r.status_code == 200
        bal = r.json().get("balance", 0)
        assert bal > 0, f"Expected welcome bonus, got {bal}"

        # login
        r = requests.post(f"{BASE}/auth/login", json={"email": email, "password": password}, timeout=20)
        assert r.status_code == 200

        # forgot -> reset
        r = requests.post(f"{BASE}/auth/forgot-password", json={"email": email}, timeout=20)
        assert r.status_code == 200
        assert "dev_otp" not in r.json()
        r = requests.post(f"{BASE}/auth/reset-password",
                          json={"email": email, "otp": "000000", "new_password": "NewPass1!"}, timeout=20)
        assert r.status_code == 400
        assert "dev_otp" not in r.json()

        # change password
        tok, _ = _login(email, password)
        r = requests.post(f"{BASE}/auth/change-password", headers=_hdr(tok),
                          json={"old_password": password, "new_password": "Third123!"}, timeout=20)
        assert r.status_code == 200
        _login(email, "Third123!")


# ---------------- Discovery / catalog ----------------
class TestDiscovery:
    def test_discovery_and_events(self):
        r = requests.get(f"{BASE}/events/discovery?city=Ahmedabad", timeout=20)
        assert r.status_code == 200
        j = r.json()
        assert "featured" in j and "trending" in j
        assert isinstance(j["trending"], list)

        r = requests.get(f"{BASE}/events?date_filter=weekend", timeout=20)
        assert r.status_code == 200
        assert "events" in r.json()

    def test_event_detail(self):
        r = requests.get(f"{BASE}/events", timeout=20)
        events = r.json()["events"]
        assert events, "No published events found"
        eid = events[0]["id"]
        r = requests.get(f"{BASE}/events/{eid}", timeout=20)
        assert r.status_code == 200
        d = r.json()
        assert "ticket_categories" in d
        assert isinstance(d["ticket_categories"], list)


# ---------------- Customer AI find ----------------
class TestCustomerAI:
    def test_ai_find_returns_real_events(self, customer_token):
        r = requests.post(f"{BASE}/ai/customer/find",
                          headers=_hdr(customer_token),
                          json={"query": "comedy show this weekend under 1500", "city": "Ahmedabad"},
                          timeout=60)
        assert r.status_code == 200, r.text
        j = r.json()
        assert "reply" in j
        assert isinstance(j.get("events"), list)
        if j["events"]:
            # verify event ids exist
            for ev in j["events"][:3]:
                r2 = requests.get(f"{BASE}/events/{ev['id']}", timeout=15)
                assert r2.status_code == 200, f"AI returned non-existent event id {ev['id']}"


# ---------------- Booking engine ----------------
class TestBooking:
    @pytest.fixture(scope="class")
    def booking_ctx(self, customer_token):
        r = requests.get(f"{BASE}/events?city=Ahmedabad", timeout=20)
        events = r.json()["events"]
        # find a paid event with capacity
        chosen = None
        for e in events:
            r2 = requests.get(f"{BASE}/events/{e['id']}", timeout=15)
            d = r2.json()
            for c in d.get("ticket_categories", []):
                if c.get("price", 0) >= 500 and (c.get("quantity", 0) - c.get("sold", 0)) >= 2:
                    chosen = {"event_id": d["id"], "cat_id": c["id"], "price": c["price"]}
                    break
            if chosen:
                break
        assert chosen, "No suitable event/ticket for booking test"
        return chosen

    def test_quote_with_coupon(self, customer_token, booking_ctx):
        r = requests.post(f"{BASE}/bookings/quote", headers=_hdr(customer_token),
                          json={"event_id": booking_ctx["event_id"],
                                "items": [{"category_id": booking_ctx["cat_id"], "qty": 2}],
                                "coupon_code": "WELCOME10", "use_credits": False}, timeout=30)
        assert r.status_code == 200, r.text
        q = r.json()
        for k in ("subtotal", "discount", "convenience_fee", "gst", "total"):
            assert k in q
        assert q["subtotal"] == booking_ctx["price"] * 2
        assert q["discount"] > 0

    def test_create_booking_generates_qr_and_rewards(self, customer_token, booking_ctx):
        # rewards before
        r0 = requests.get(f"{BASE}/rewards", headers=_hdr(customer_token), timeout=20)
        bal_before = r0.json()["balance"]

        r = requests.post(f"{BASE}/bookings", headers=_hdr(customer_token),
                          json={"event_id": booking_ctx["event_id"],
                                "items": [{"category_id": booking_ctx["cat_id"], "qty": 1}],
                                "coupon_code": "WELCOME10"}, timeout=30)
        assert r.status_code == 200, r.text
        b = r.json()
        assert b["status"] == "confirmed"
        assert b["ticket_count"] == 1
        assert b.get("invoice_id") and b.get("invoice_number")
        assert b["tickets"] and b["tickets"][0]["qr"].startswith("data:image")
        pytest.booking_id = b["id"]  # share

        # list
        r = requests.get(f"{BASE}/bookings", headers=_hdr(customer_token), timeout=20)
        assert r.status_code == 200
        assert any(x["id"] == b["id"] for x in r.json()["bookings"])

        # detail
        r = requests.get(f"{BASE}/bookings/{b['id']}", headers=_hdr(customer_token), timeout=20)
        assert r.status_code == 200
        assert r.json()["tickets"]

        # rewards awarded
        r1 = requests.get(f"{BASE}/rewards", headers=_hdr(customer_token), timeout=20)
        assert r1.json()["balance"] >= bal_before  # awarded points

    def test_cancel_booking(self, customer_token):
        bid = pytest.booking_id
        r = requests.post(f"{BASE}/bookings/{bid}/cancel", headers=_hdr(customer_token), timeout=20)
        assert r.status_code == 200
        assert "refund_invoice" in r.json()
        r = requests.get(f"{BASE}/bookings/{bid}", headers=_hdr(customer_token), timeout=20)
        assert r.json()["status"] in ("refunded",)


# ---------------- Payment methods ----------------
class TestPaymentMethods:
    def test_add_verify_default_remove(self, customer_token):
        r = requests.post(f"{BASE}/account/payment-methods", headers=_hdr(customer_token),
                          json={"type": "card", "card_number": "4111 1111 1111 1234",
                                "card_holder": "Test", "expiry": "12/28"}, timeout=15)
        assert r.status_code == 200
        pm = r.json()
        assert pm["last4"] == "1234"
        assert pm["brand"] == "Visa"
        assert "card_number" not in pm  # raw not stored/returned
        pmid = pm["id"]

        r = requests.post(f"{BASE}/account/payment-methods/{pmid}/verify",
                          headers=_hdr(customer_token), timeout=15)
        assert r.status_code == 200

        r = requests.post(f"{BASE}/account/payment-methods/{pmid}/default",
                          headers=_hdr(customer_token), timeout=15)
        assert r.status_code == 200

        r = requests.delete(f"{BASE}/account/payment-methods/{pmid}",
                            headers=_hdr(customer_token), timeout=15)
        assert r.status_code == 200


# ---------------- Organizer onboarding gating ----------------
class TestOrganizerOnboarding:
    def test_new_organizer_cannot_publish_until_approved(self, admin_token):
        email = f"TEST_org_{uuid.uuid4().hex[:8]}@example.com"
        password = "Passw0rd!"
        r = requests.post(f"{BASE}/auth/register", json={
            "email": email, "password": password, "role": "organizer",
            "first_name": "Org", "last_name": "Test"
        }, timeout=20)
        assert r.status_code == 200
        otp = r.json()["dev_otp"]
        r = requests.post(f"{BASE}/auth/verify-email-otp",
                          json={"email": email, "otp": otp}, timeout=20)
        assert r.status_code == 200
        tok = r.json()["token"]
        uid = r.json()["user"]["id"]

        # create a draft event
        r = requests.post(f"{BASE}/organizer/events", headers=_hdr(tok),
                          json={"title": "TEST_gating", "city": "Ahmedabad", "venue": "V",
                                "banner": "https://x/y.jpg",
                                "ticket_categories": [{"name": "Gen", "price": 500, "quantity": 100}],
                                "shows": [{"date": "2027-01-01", "time": "18:00"}]}, timeout=15)
        assert r.status_code == 200
        eid = r.json()["id"]

        # publish should be 403
        r = requests.post(f"{BASE}/organizer/events/{eid}/publish", headers=_hdr(tok), timeout=15)
        assert r.status_code == 403, f"Expected 403 gating, got {r.status_code}: {r.text}"

        # KYC flow
        r = requests.put(f"{BASE}/organizer/kyc", headers=_hdr(tok), json={
            "company_name": "TEST Co", "business_type": "Pvt Ltd",
            "gst_number": "22AAAAA0000A1Z5", "pan_number": "ABCDE1234F",
            "authorized_signatory": "Test"
        }, timeout=15)
        assert r.status_code == 200
        r = requests.post(f"{BASE}/organizer/kyc/submit", headers=_hdr(tok), timeout=15)
        assert r.status_code == 200
        assert r.json()["status"] == "agreement_pending"

        r = requests.post(f"{BASE}/organizer/agreement/sign", headers=_hdr(tok),
                          json={"signature": "Test Org", "accepted": True}, timeout=15)
        assert r.status_code == 200
        assert r.json()["status"] == "admin_approval_pending"

        r = requests.put(f"{BASE}/organizer/payout", headers=_hdr(tok), json={
            "account_holder": "Test", "account_number": "123456789012",
            "ifsc": "HDFC0000001", "bank_name": "HDFC"}, timeout=15)
        assert r.status_code == 200

        # still cannot publish
        r = requests.post(f"{BASE}/organizer/events/{eid}/publish", headers=_hdr(tok), timeout=15)
        assert r.status_code == 403

        # admin approves
        r = requests.post(f"{BASE}/admin/organizers/{uid}/approve",
                          headers=_hdr(admin_token), timeout=15)
        assert r.status_code == 200

        # now can publish
        r = requests.post(f"{BASE}/organizer/events/{eid}/publish", headers=_hdr(tok), timeout=15)
        assert r.status_code == 200, r.text
        assert r.json()["status"] == "published"


# ---------------- Organizer AI event draft, CRUD ----------------
class TestOrganizerEvents:
    def test_ai_event_draft(self, organizer_token):
        r = requests.post(f"{BASE}/ai/organizer/event-draft", headers=_hdr(organizer_token),
                          json={"prompt": "Create a Gujarati comedy event in Ahmedabad for 800 people next Saturday"},
                          timeout=90)
        assert r.status_code == 200, r.text
        j = r.json()
        assert j["event"]["id"].startswith("evt_")
        assert j["event"]["status"] == "draft"

    def test_events_crud(self, organizer_token):
        r = requests.post(f"{BASE}/organizer/events", headers=_hdr(organizer_token), json={
            "title": "TEST_crud", "city": "Ahmedabad", "venue": "V", "banner": "https://x/y.jpg",
            "ticket_categories": [{"name": "Gen", "price": 300, "quantity": 50}],
            "shows": [{"date": "2027-02-01", "time": "18:00"}]
        }, timeout=15)
        assert r.status_code == 200
        eid = r.json()["id"]
        r = requests.put(f"{BASE}/organizer/events/{eid}", headers=_hdr(organizer_token),
                         json={"title": "TEST_crud edited", "banner": "https://x/y.jpg",
                               "ticket_categories": [{"name": "Gen", "price": 300, "quantity": 50}],
                               "shows": [{"date": "2027-02-01", "time": "18:00"}]}, timeout=15)
        assert r.status_code == 200
        r = requests.post(f"{BASE}/organizer/events/{eid}/publish",
                          headers=_hdr(organizer_token), timeout=15)
        assert r.status_code == 200
        r = requests.post(f"{BASE}/organizer/events/{eid}/unpublish",
                          headers=_hdr(organizer_token), timeout=15)
        assert r.status_code == 200
        r = requests.post(f"{BASE}/organizer/events/{eid}/duplicate",
                          headers=_hdr(organizer_token), timeout=15)
        assert r.status_code == 200
        r = requests.post(f"{BASE}/organizer/events/{eid}/cancel",
                          headers=_hdr(organizer_token), timeout=15)
        assert r.status_code == 200


# ---------------- Package Builder ----------------
class TestPackageBuilder:
    def test_full_wizard(self, organizer_token):
        r = requests.post(f"{BASE}/ai/package/start", headers=_hdr(organizer_token),
                          json={"prompt": "Comedy show 800 attendees"}, timeout=60)
        assert r.status_code == 200, r.text
        j = r.json()
        sid = j["session_id"]
        prog = j["progress"]
        assert prog["total"] > 0 and prog["current"] == 1
        q = j["question"]

        # help
        r2 = requests.post(f"{BASE}/ai/package/help", headers=_hdr(organizer_token),
                           json={"session_id": sid, "question_id": q["id"], "kind": "explain"}, timeout=60)
        assert r2.status_code == 200
        assert "help" in r2.json()

        # answer through
        done = False
        packages = None
        cur_q = q
        for _ in range(prog["total"] + 2):
            # pick simple answer
            ans = cur_q.get("recommended") or (cur_q.get("options") or [{"value": "yes"}])[0].get("value", "yes")
            r3 = requests.post(f"{BASE}/ai/package/answer", headers=_hdr(organizer_token),
                               json={"session_id": sid, "question_id": cur_q["id"], "answer": ans}, timeout=60)
            assert r3.status_code == 200, r3.text
            jr = r3.json()
            if jr.get("done"):
                packages = jr["packages"]
                done = True
                break
            cur_q = jr["question"]
        assert done and packages and len(packages) == 3
        tiers = {p["tier"].lower() for p in packages}
        assert {"essential", "recommended", "premium"} <= tiers

        # refine
        r = requests.post(f"{BASE}/ai/package/refine", headers=_hdr(organizer_token),
                          json={"session_id": sid, "command": "make it cheaper"}, timeout=60)
        assert r.status_code == 200

        # purchase Recommended
        r = requests.post(f"{BASE}/ai/package/purchase", headers=_hdr(organizer_token),
                          json={"session_id": sid, "tier": "Recommended"}, timeout=30)
        assert r.status_code == 200, r.text
        assert "order" in r.json()


# ---------------- Copilot + analytics + settlements ----------------
class TestCopilotAnalytics:
    def test_copilot(self, organizer_token):
        r = requests.post(f"{BASE}/ai/copilot", headers=_hdr(organizer_token),
                          json={"message": "My sales are low. What should I do?"}, timeout=60)
        assert r.status_code == 200
        j = r.json()
        assert "reply" in j and "analytics" in j

    def test_analytics_and_settlements(self, organizer_token):
        r = requests.get(f"{BASE}/organizer/analytics", headers=_hdr(organizer_token), timeout=20)
        assert r.status_code == 200
        assert "revenue" in r.json()
        r = requests.get(f"{BASE}/organizer/settlements", headers=_hdr(organizer_token), timeout=20)
        assert r.status_code == 200
        assert "settlements" in r.json()


# ---------------- Check-in ----------------
class TestCheckin:
    def test_book_and_checkin_duplicate_is_idempotent(self, customer_token, organizer_token):
        # Find a published event owned by demo organizer
        r = requests.get(f"{BASE}/organizer/events", headers=_hdr(organizer_token), timeout=20)
        evs = [e for e in r.json()["events"] if e["status"] == "published"]
        assert evs, "Demo organizer has no published events"
        # need one with available paid tickets
        chosen = None
        for e in evs:
            for c in e.get("ticket_categories", []):
                if (c.get("quantity", 0) - c.get("sold", 0)) >= 1:
                    chosen = {"event_id": e["id"], "cat_id": c["id"]}
                    break
            if chosen:
                break
        assert chosen
        r = requests.post(f"{BASE}/bookings", headers=_hdr(customer_token),
                          json={"event_id": chosen["event_id"],
                                "items": [{"category_id": chosen["cat_id"], "qty": 1}]}, timeout=30)
        assert r.status_code == 200, r.text
        code = r.json()["tickets"][0]["code"]

        r = requests.post(f"{BASE}/organizer/checkin", headers=_hdr(organizer_token),
                          json={"code": code}, timeout=15)
        assert r.status_code == 200, r.text

        r = requests.post(f"{BASE}/organizer/checkin", headers=_hdr(organizer_token),
                          json={"code": code}, timeout=15)
        assert r.status_code == 200, "Duplicate check-in should be idempotent"
        assert r.json()["status"] == "already_checked_in"


# ---------------- Admin ----------------
class TestAdmin:
    def test_dashboard_and_config(self, admin_token):
        r = requests.get(f"{BASE}/admin/dashboard", headers=_hdr(admin_token), timeout=20)
        assert r.status_code == 200
        for k in ("customers", "organizers", "gmv"):
            assert k in r.json()

        r = requests.get(f"{BASE}/admin/config", headers=_hdr(admin_token), timeout=20)
        assert r.status_code == 200
        cfg = r.json()
        original_gst = cfg["gst_percent"]
        new_gst = 21.0 if original_gst != 21.0 else 19.0
        r = requests.put(f"{BASE}/admin/config", headers=_hdr(admin_token),
                         json={"gst_percent": new_gst}, timeout=20)
        assert r.status_code == 200
        r = requests.get(f"{BASE}/config/public", timeout=15)
        assert r.json()["gst_percent"] == new_gst
        # revert
        requests.put(f"{BASE}/admin/config", headers=_hdr(admin_token),
                     json={"gst_percent": original_gst}, timeout=20)

    def test_services_crud(self, admin_token):
        r = requests.post(f"{BASE}/admin/services", headers=_hdr(admin_token),
                          json={"name": "TEST_SVC", "category": "Marketing",
                                "price": 999, "pricing_model": "fixed"}, timeout=15)
        assert r.status_code == 200
        sid = r.json()["id"]
        r = requests.put(f"{BASE}/admin/services/{sid}", headers=_hdr(admin_token),
                         json={"price": 799}, timeout=15)
        assert r.status_code == 200
        assert r.json()["price"] == 799
        r = requests.delete(f"{BASE}/admin/services/{sid}", headers=_hdr(admin_token), timeout=15)
        assert r.status_code == 200

    def test_legal_versioning(self, admin_token):
        r = requests.put(f"{BASE}/admin/legal/tos", headers=_hdr(admin_token),
                         json={"title": "TOS", "content": "v" + uuid.uuid4().hex[:6]}, timeout=15)
        assert r.status_code == 200
        assert r.json()["version"] >= 1.1
