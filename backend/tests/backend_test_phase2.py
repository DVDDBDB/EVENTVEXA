"""Eventra Phase 2 backend tests.
Covers occurrences, checkpoints, invite-only, approval, RSVP, waitlist,
mobile OTP, ticket checker (staff+event modes), share tickets, AI chatbot,
organizer checkers CRUD + checkin-info.
"""
import os
import re
import uuid
from pathlib import Path

import pytest
import requests
from dotenv import dotenv_values

_env = dotenv_values("/app/frontend/.env")
BASE = (os.environ.get("REACT_APP_BACKEND_URL") or _env.get("REACT_APP_BACKEND_URL")).rstrip("/") + "/api"


def H(t):
    return {"Authorization": f"Bearer {t}", "Content-Type": "application/json"}


def _login(email, password):
    r = requests.post(f"{BASE}/auth/login", json={"email": email, "password": password}, timeout=30)
    assert r.status_code == 200, f"Login {email}: {r.status_code} {r.text[:200]}"
    return r.json()["token"], r.json()["user"]


@pytest.fixture(scope="session")
def creds():
    txt = Path("/app/memory/test_credentials.md").read_text()
    def find(label):
        m = re.search(rf"{label}.*?Email:\s*(\S+).*?Password:\s*(\S+)", txt, re.S)
        if not m:
            key = label.replace("## ", "").replace("Demo ", "")
            m = re.search(rf"-\s*{key}[^:]*:\s*(\S+)\s*/\s*(\S+)", txt)
        return {"email": m.group(1), "password": m.group(2)}
    return {"admin": find("## Admin"), "organizer": find("## Demo Organizer"),
            "customer": find("## Demo Customer")}


@pytest.fixture(scope="session")
def customer_token(creds):
    return _login(creds["customer"]["email"], creds["customer"]["password"])[0]


@pytest.fixture(scope="session")
def organizer_token(creds):
    return _login(creds["organizer"]["email"], creds["organizer"]["password"])[0]


@pytest.fixture(scope="session")
def admin_token(creds):
    return _login(creds["admin"]["email"], creds["admin"]["password"])[0]


@pytest.fixture(scope="session")
def all_events():
    r = requests.get(f"{BASE}/events", timeout=20)
    assert r.status_code == 200
    return r.json()["events"]


def _find_event(all_events, title_contains):
    for e in all_events:
        if title_contains.lower() in e.get("title", "").lower():
            return e
    return None


def _get(eid):
    r = requests.get(f"{BASE}/events/{eid}", timeout=20)
    assert r.status_code == 200, r.text
    return r.json()


# ============ Discovery & event detail ============
class TestDiscoveryOccurrenceAware:
    def test_discovery_city_filter_and_occurrence_shape(self):
        r = requests.get(f"{BASE}/events/discovery?city=Ahmedabad", timeout=20)
        assert r.status_code == 200
        j = r.json()
        assert "featured" in j and "trending" in j
        # Every discovery card should be occurrence-aware (cities list)
        cards = (j.get("featured") or []) + (j.get("trending") or [])
        assert cards, "discovery returned nothing"
        with_cities = [c for c in cards if isinstance(c.get("cities"), list) and c["cities"]]
        assert with_cities, "no card had cities[] populated"

    def test_invite_only_hidden_from_discovery(self):
        r = requests.get(f"{BASE}/events", timeout=20)
        titles = [e["title"].lower() for e in r.json()["events"]]
        assert not any("midnight gala" in t for t in titles), "Invite-only Midnight Gala must be hidden from discovery"

    def test_event_detail_returns_phase2_shape(self, all_events):
        e = _find_event(all_events, "Standup Comedy Tour")
        assert e, "seed event missing"
        d = _get(e["id"])
        for k in ("occurrences", "checkpoints", "cities", "dates"):
            assert k in d, f"missing {k}"
        assert isinstance(d["occurrences"], list) and d["occurrences"]
        assert isinstance(d["checkpoints"], list)
        occ = d["occurrences"][0]
        for k in ("id", "date", "venue", "city", "ticket_categories"):
            assert k in occ


# ============ Booking a paid public occurrence ============
class TestBookingPhase2:
    @pytest.fixture(scope="class")
    def ctx(self, all_events):
        e = _find_event(all_events, "Standup Comedy Tour")
        d = _get(e["id"])
        # pick Mumbai occurrence (Ahmedabad Early Bird sold out to test waitlist separately)
        occ = next((o for o in d["occurrences"] if o["city"] == "Mumbai"), d["occurrences"][0])
        cat = next((c for c in occ["ticket_categories"]
                    if c["price"] > 0 and (c["quantity"] - c["sold"]) >= 3), None)
        assert cat, "no available paid category"
        return {"event_id": d["id"], "occurrence_id": occ["id"], "cat": cat}

    def test_quote_welcome10(self, customer_token, ctx):
        r = requests.post(f"{BASE}/bookings/quote", headers=H(customer_token), json={
            "event_id": ctx["event_id"], "occurrence_id": ctx["occurrence_id"],
            "items": [{"category_id": ctx["cat"]["id"], "qty": 2}],
            "coupon_code": "WELCOME10", "use_credits": False,
        }, timeout=30)
        assert r.status_code == 200, r.text
        q = r.json()
        for k in ("subtotal", "discount", "gst", "total"):
            assert k in q
        assert q["subtotal"] == pytest.approx(ctx["cat"]["price"] * 2)
        assert q["discount"] > 0, "WELCOME10 should discount"

    def test_book_decrements_inventory_and_issues_qr(self, customer_token, ctx):
        before = _get(ctx["event_id"])
        occ_before = next(o for o in before["occurrences"] if o["id"] == ctx["occurrence_id"])
        cat_before = next(c for c in occ_before["ticket_categories"] if c["id"] == ctx["cat"]["id"])
        sold_before = cat_before["sold"]

        r = requests.post(f"{BASE}/bookings", headers=H(customer_token), json={
            "event_id": ctx["event_id"], "occurrence_id": ctx["occurrence_id"],
            "items": [{"category_id": ctx["cat"]["id"], "qty": 1}],
            "coupon_code": "WELCOME10",
        }, timeout=30)
        assert r.status_code == 200, r.text
        b = r.json()
        assert b["status"] == "confirmed"
        assert b["ticket_count"] == 1
        t0 = b["tickets"][0]
        assert t0["qr"].startswith("data:image")
        assert t0.get("share_token"), "share_token missing"
        assert isinstance(t0.get("access_checkpoints"), list) and t0["access_checkpoints"], "access_checkpoints missing"
        pytest.p2_booking = b["id"]
        pytest.p2_share = t0["share_token"]
        pytest.p2_code = t0["code"]

        after = _get(ctx["event_id"])
        occ_after = next(o for o in after["occurrences"] if o["id"] == ctx["occurrence_id"])
        cat_after = next(c for c in occ_after["ticket_categories"] if c["id"] == ctx["cat"]["id"])
        assert cat_after["sold"] == sold_before + 1, "inventory did not decrement"

    def test_per_txn_limit_enforced(self, customer_token, ctx):
        limit = ctx["cat"].get("per_txn_limit") or 6
        r = requests.post(f"{BASE}/bookings", headers=H(customer_token), json={
            "event_id": ctx["event_id"], "occurrence_id": ctx["occurrence_id"],
            "items": [{"category_id": ctx["cat"]["id"], "qty": limit + 1}],
        }, timeout=30)
        assert r.status_code in (400, 409, 422), f"expected reject but got {r.status_code} {r.text[:200]}"

    def test_public_share_ticket_readable(self):
        r = requests.get(f"{BASE}/t/{pytest.p2_share}", timeout=20)
        assert r.status_code == 200, r.text
        j = r.json()
        # accept either flat or {ticket: {...}}
        payload = j.get("ticket", j)
        assert payload.get("code") == pytest.p2_code or payload.get("share_token") == pytest.p2_share


# ============ Waitlist ============
class TestWaitlist:
    def test_join_waitlist_for_soldout_category(self, customer_token, all_events):
        e = _find_event(all_events, "Standup Comedy Tour")
        d = _get(e["id"])
        # Ahmedabad Early Bird is sold out and waitlist_enabled
        occ = next(o for o in d["occurrences"] if o["city"] == "Ahmedabad")
        cat = next((c for c in occ["ticket_categories"]
                    if c.get("waitlist_enabled") and c["sold"] >= c["quantity"]), None)
        assert cat, "no sold-out waitlist category available"
        r = requests.post(f"{BASE}/waitlist", headers=H(customer_token), json={
            "event_id": d["id"], "occurrence_id": occ["id"],
            "category_id": cat["id"], "qty": 1,
        }, timeout=20)
        assert r.status_code in (200, 201), r.text


# ============ Invite-only ============
class TestInviteOnly:
    def test_full_invite_flow(self, organizer_token, customer_token):
        # Fetch organizer events list to find Midnight Gala
        r = requests.get(f"{BASE}/organizer/events", headers=H(organizer_token), timeout=20)
        assert r.status_code == 200
        gala = next((e for e in r.json()["events"] if "midnight gala" in e["title"].lower()), None)
        assert gala, "Midnight Gala not in organizer's events"
        eid = gala["id"]

        # Organizer detail to fetch occurrence
        d = requests.get(f"{BASE}/organizer/events/{eid}", headers=H(organizer_token), timeout=20).json()
        occ = d["occurrences"][0]
        cat = occ["ticket_categories"][0]

        # Booking without invite must fail
        r = requests.post(f"{BASE}/bookings", headers=H(customer_token), json={
            "event_id": eid, "occurrence_id": occ["id"],
            "items": [{"category_id": cat["id"], "qty": 1}],
        }, timeout=20)
        assert r.status_code in (400, 403, 404), f"expected reject, got {r.status_code}: {r.text[:200]}"

        # Organizer creates invite
        r = requests.post(f"{BASE}/organizer/events/{eid}/invites", headers=H(organizer_token),
                          json={"occurrence_id": occ["id"], "max_uses": 5}, timeout=20)
        assert r.status_code in (200, 201), r.text
        token = r.json().get("token") or r.json().get("invite", {}).get("token")
        assert token, f"no invite token in response: {r.text[:200]}"

        # Public GET invite
        r = requests.get(f"{BASE}/invite/{token}", timeout=15)
        assert r.status_code == 200, r.text

        # Booking with invite_token should succeed (or hit per_user_limit if this test has run before)
        r = requests.post(f"{BASE}/bookings", headers=H(customer_token), json={
            "event_id": eid, "occurrence_id": occ["id"],
            "items": [{"category_id": cat["id"], "qty": 1}],
            "invite_token": token,
        }, timeout=30)
        if r.status_code == 400 and "at most" in r.text:
            pytest.skip("per_user_limit reached from prior test run; invite flow verified up to booking step")
        assert r.status_code == 200, r.text
        b = r.json()
        assert b["status"] == "confirmed"
        assert b.get("total", 0) == 0, "Midnight Gala is free confirm"


# ============ Approval mode ============
class TestApproval:
    def test_approval_gates_booking(self, organizer_token, customer_token, all_events):
        e = _find_event(all_events, "TechForward")
        assert e, "TechForward not found"
        d = _get(e["id"])
        occ = d["occurrences"][0]
        cat = occ["ticket_categories"][0]

        # Booking without approval should fail
        r = requests.post(f"{BASE}/bookings", headers=H(customer_token), json={
            "event_id": e["id"], "occurrence_id": occ["id"],
            "items": [{"category_id": cat["id"], "qty": 1}],
        }, timeout=20)
        assert r.status_code in (400, 403), f"expected reject, got {r.status_code}: {r.text[:200]}"

        # Create approval-request
        r = requests.post(f"{BASE}/approval-request", headers=H(customer_token), json={
            "event_id": e["id"], "occurrence_id": occ["id"], "qty": 1,
        }, timeout=20)
        assert r.status_code in (200, 201), r.text

        # Look up the pending request id from organizer's approvals list
        r = requests.get(f"{BASE}/organizer/events/{e['id']}/approvals",
                         headers=H(organizer_token), timeout=15)
        assert r.status_code == 200, r.text
        pending = [a for a in r.json().get("approvals", []) if a.get("status") == "pending"]
        assert pending, "no pending approval found"
        req_id = pending[0]["id"]

        # Organizer approves
        r = requests.post(f"{BASE}/organizer/approvals/{req_id}/approve",
                          headers=H(organizer_token), timeout=20)
        assert r.status_code == 200, r.text

        # Booking should now succeed
        r = requests.post(f"{BASE}/bookings", headers=H(customer_token), json={
            "event_id": e["id"], "occurrence_id": occ["id"],
            "items": [{"category_id": cat["id"], "qty": 1}],
        }, timeout=30)
        assert r.status_code == 200, r.text
        assert r.json()["status"] == "confirmed"


# ============ RSVP ============
class TestRSVP:
    def test_rsvp_free_kids_carnival(self, customer_token, all_events):
        e = _find_event(all_events, "Kids Carnival")
        assert e
        d = _get(e["id"])
        occ = d["occurrences"][0]
        cat = occ["ticket_categories"][0]
        r = requests.post(f"{BASE}/bookings", headers=H(customer_token), json={
            "event_id": e["id"], "occurrence_id": occ["id"],
            "items": [{"category_id": cat["id"], "qty": 1}],
        }, timeout=30)
        if r.status_code == 400 and "at most" in r.text:
            pytest.skip("per_user_limit reached from prior run")
        assert r.status_code == 200, r.text
        b = r.json()
        assert b["status"] == "confirmed"
        assert (b.get("total") or 0) == 0, "RSVP-free should be 0"

    def test_rsvp_paid_improv(self, customer_token, all_events):
        e = _find_event(all_events, "Improv")
        assert e
        d = _get(e["id"])
        occ = d["occurrences"][0]
        cat = next((c for c in occ["ticket_categories"]
                    if c["price"] > 0 and (c["quantity"] - c["sold"]) > 0), None)
        assert cat
        r = requests.post(f"{BASE}/bookings", headers=H(customer_token), json={
            "event_id": e["id"], "occurrence_id": occ["id"],
            "items": [{"category_id": cat["id"], "qty": 1}],
        }, timeout=30)
        if r.status_code == 400 and "at most" in r.text:
            pytest.skip("per_user_limit reached from prior run")
        assert r.status_code == 200, r.text
        b = r.json()
        assert b["status"] == "confirmed"
        assert (b.get("total") or 0) > 0


# ============ Checker (staff + event mode) + checkpoint access rules ============
class TestChecker:
    def test_staff_login_and_context(self):
        r = requests.post(f"{BASE}/checkin/login",
                          json={"mode": "staff", "email": "checker@eventra.example", "pin": "1234"},
                          timeout=20)
        assert r.status_code == 200, r.text
        j = r.json()
        assert j.get("token")
        tok = j["token"]
        pytest.checker_token = tok

        r = requests.get(f"{BASE}/checkin/context", headers=H(tok), timeout=15)
        assert r.status_code == 200, r.text
        ctx = r.json()
        # should list assigned event(s) + checkpoints
        assert "events" in ctx or "assignments" in ctx or "checkpoints" in ctx

    def test_event_pin_login_using_organizer_checkin_info(self, organizer_token, all_events):
        e = _find_event(all_events, "Standup Comedy Tour")
        r = requests.get(f"{BASE}/organizer/events/{e['id']}/checkin-info",
                         headers=H(organizer_token), timeout=15)
        assert r.status_code == 200, r.text
        info = r.json()
        code = info.get("checkin_code") or info.get("code")
        pin = info.get("checkin_pin") or info.get("pin")
        assert code and pin, f"missing code/pin: {info}"

        r = requests.post(f"{BASE}/checkin/login",
                          json={"mode": "event", "event_code": code, "pin": pin}, timeout=15)
        assert r.status_code == 200, r.text
        assert r.json().get("token")

    def test_scan_denies_wrong_checkpoint_and_handles_duplicate(self, customer_token, all_events, organizer_token):
        # Book a ticket for Sufi Nights (has multiple checkpoints)
        e = _find_event(all_events, "Sufi Nights")
        d = _get(e["id"])
        occ = d["occurrences"][0]
        # Pick a category that is limited to a subset of checkpoints
        cat = None
        for c in occ["ticket_categories"]:
            if (c["quantity"] - c["sold"]) > 0 and c.get("checkpoint_ids") and len(c["checkpoint_ids"]) < len(d["checkpoints"]):
                cat = c
                break
        if not cat:
            pytest.skip("no restricted-access category available for this test")

        r = requests.post(f"{BASE}/bookings", headers=H(customer_token), json={
            "event_id": e["id"], "occurrence_id": occ["id"],
            "items": [{"category_id": cat["id"], "qty": 1}],
        }, timeout=30)
        assert r.status_code == 200, r.text
        ticket = r.json()["tickets"][0]
        code = ticket["code"]
        allowed = set(cat["checkpoint_ids"])
        denied_cp = next(cp for cp in d["checkpoints"] if cp["id"] not in allowed)
        allowed_cp = next(cp for cp in d["checkpoints"] if cp["id"] in allowed)

        # Log in checker via event PIN for this event (checker@ is assigned to Sufi Nights per creds)
        tok = pytest.checker_token  # staff checker is on Sufi Nights, all checkpoints

        # denied CP
        r = requests.post(f"{BASE}/checkin/scan", headers=H(tok), json={
            "code": code, "event_id": e["id"], "checkpoint_id": denied_cp["id"],
        }, timeout=15)
        assert r.status_code in (400, 403), f"expected denial, got {r.status_code}: {r.text[:200]}"

        # allowed CP - success
        r = requests.post(f"{BASE}/checkin/scan", headers=H(tok), json={
            "code": code, "event_id": e["id"], "checkpoint_id": allowed_cp["id"],
        }, timeout=15)
        assert r.status_code == 200, r.text

        # duplicate at same CP - informational, with no second check-in
        r = requests.post(f"{BASE}/checkin/scan", headers=H(tok), json={
            "code": code, "event_id": e["id"], "checkpoint_id": allowed_cp["id"],
        }, timeout=15)
        assert r.status_code == 200, f"expected idempotent duplicate, got {r.status_code}"
        assert r.json()["status"] == "already_checked_in"

    def test_checkin_stats(self, all_events):
        e = _find_event(all_events, "Sufi Nights")
        r = requests.get(f"{BASE}/checkin/stats?event_id={e['id']}",
                         headers=H(pytest.checker_token), timeout=15)
        assert r.status_code == 200, r.text
        j = r.json()
        for k in ("tickets_sold", "checked_in", "remaining"):
            assert k in j


# ============ Organizer checker CRUD ============
class TestOrganizerCheckers:
    def test_crud_checker(self, organizer_token, all_events):
        # Need at least one event owned by organizer to assign
        r = requests.get(f"{BASE}/organizer/events", headers=H(organizer_token), timeout=15)
        own = r.json()["events"]
        assert own, "organizer has no events"
        eid = own[0]["id"]
        # Create
        payload = {
            "name": "TEST Checker",
            "email": f"TEST_checker_{uuid.uuid4().hex[:6]}@example.com",
            "pin": "9999",
            "event_ids": [eid],
            "checkpoint_ids": [],
        }
        r = requests.post(f"{BASE}/organizer/checkers", headers=H(organizer_token),
                          json=payload, timeout=15)
        assert r.status_code in (200, 201), r.text
        c = r.json().get("checker", r.json())
        cid = c.get("id")
        assert cid

        # List
        r = requests.get(f"{BASE}/organizer/checkers", headers=H(organizer_token), timeout=15)
        assert r.status_code == 200
        # Delete
        r = requests.delete(f"{BASE}/organizer/checkers/{cid}", headers=H(organizer_token), timeout=15)
        assert r.status_code in (200, 204)


# ============ Mobile OTP ============
class TestMobileOTP:
    def test_mobile_login_returns_token(self):
        r = requests.post(f"{BASE}/auth/mobile/request", json={"mobile": "+919800000001"}, timeout=20)
        assert r.status_code == 200, r.text
        otp = r.json().get("dev_otp")
        assert otp, "dev_otp missing"
        r = requests.post(f"{BASE}/auth/mobile/verify",
                          json={"mobile": "+919800000001", "otp": otp}, timeout=20)
        assert r.status_code == 200, r.text
        j = r.json()
        assert j.get("token")
        assert j.get("user", {}).get("id")


# ============ AI support chatbot ============
class TestAIChatbot:
    def test_chat_and_escalate(self, customer_token):
        r = requests.post(f"{BASE}/ai/support/chat", headers=H(customer_token),
                          json={"message": "How do I download my ticket?"}, timeout=90)
        assert r.status_code == 200, r.text
        j = r.json()
        assert j.get("reply")
        sid = j.get("session_id")
        assert sid

        r = requests.post(f"{BASE}/ai/support/escalate", headers=H(customer_token),
                          json={"subject": "Refund query", "message": "Need help", "session_id": sid},
                          timeout=30)
        assert r.status_code in (200, 201), r.text
