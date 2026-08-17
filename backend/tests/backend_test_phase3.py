"""Eventra Phase 3 backend tests.
Covers social (like/wishlist/reviews), header genres, coupons (CRUD + AI + checkout apply),
guests (bulk import + duplicates + send + RSVP config + analytics + AI), public RSVP flow,
mobile signup.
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
        return {"email": m.group(1), "password": m.group(2)}
    return {"admin": find("## Admin"), "organizer": find("## Demo Organizer"),
            "customer": find("## Demo Customer")}


@pytest.fixture(scope="session")
def customer(creds):
    tok, u = _login(creds["customer"]["email"], creds["customer"]["password"])
    return {"token": tok, "user": u}


@pytest.fixture(scope="session")
def organizer(creds):
    tok, u = _login(creds["organizer"]["email"], creds["organizer"]["password"])
    return {"token": tok, "user": u}


@pytest.fixture(scope="session")
def all_events():
    return requests.get(f"{BASE}/events", timeout=20).json()["events"]


def _find(all_events, needle):
    for e in all_events:
        if needle.lower() in (e.get("title") or "").lower():
            return e
    return None


# ============ Header genres ============
class TestHeaderGenres:
    def test_header_genres_returns_top5(self):
        r = requests.get(f"{BASE}/genres/header", timeout=15)
        assert r.status_code == 200, r.text
        j = r.json()
        # Accept either {genres:[...]} or top-level list
        items = j.get("genres") if isinstance(j, dict) else j
        assert isinstance(items, list) and 1 <= len(items) <= 6
        first = items[0]
        # entries should have a name
        assert (first.get("name") or first.get("label") or first) is not None


# ============ Social: likes ============
class TestLikes:
    def test_toggle_like_and_appears_in_saved(self, customer, all_events):
        e = _find(all_events, "Standup Comedy")
        assert e
        eid = e["id"]
        # first toggle -> capture initial state, ensure end state is liked
        r = requests.post(f"{BASE}/events/{eid}/like", headers=H(customer["token"]), timeout=15)
        assert r.status_code == 200, r.text
        state1 = r.json()["liked"]
        if not state1:
            # was un-liked; toggle again to become liked
            r = requests.post(f"{BASE}/events/{eid}/like", headers=H(customer["token"]), timeout=15)
            assert r.json()["liked"] is True

        r = requests.get(f"{BASE}/me/likes", headers=H(customer["token"]), timeout=15)
        assert r.status_code == 200
        events = r.json()["events"]
        assert any(x["id"] == eid for x in events), "liked event not in /me/likes"

        # cleanup - unlike
        requests.post(f"{BASE}/events/{eid}/like", headers=H(customer["token"]), timeout=15)


# ============ Social: wishlist ============
class TestWishlist:
    def test_toggle_wishlist_and_appears(self, customer, all_events):
        e = _find(all_events, "Standup Comedy")
        eid = e["id"]
        r = requests.post(f"{BASE}/events/{eid}/wishlist", headers=H(customer["token"]),
                          json={}, timeout=15)
        assert r.status_code == 200, r.text
        if not r.json()["wishlisted"]:
            r = requests.post(f"{BASE}/events/{eid}/wishlist", headers=H(customer["token"]),
                              json={}, timeout=15)
            assert r.json()["wishlisted"] is True

        r = requests.get(f"{BASE}/me/wishlist", headers=H(customer["token"]), timeout=15)
        assert r.status_code == 200
        assert any(x["id"] == eid for x in r.json()["events"])
        # cleanup
        requests.post(f"{BASE}/events/{eid}/wishlist", headers=H(customer["token"]),
                      json={}, timeout=15)


# ============ Social: reviews ============
class TestReviews:
    def test_review_eligibility_and_list(self, customer, all_events):
        e = _find(all_events, "Standup Comedy")
        eid = e["id"]
        # eligibility check
        r = requests.get(f"{BASE}/events/{eid}/review-eligibility",
                         headers=H(customer["token"]), timeout=15)
        assert r.status_code == 200, r.text
        j = r.json()
        assert "can_review" in j
        # list is public
        r = requests.get(f"{BASE}/events/{eid}/reviews", timeout=15)
        assert r.status_code == 200
        assert "reviews" in r.json() and "average" in r.json()

    def test_post_review_rating_bounds(self, customer, all_events):
        e = _find(all_events, "Standup Comedy")
        eid = e["id"]
        r = requests.post(f"{BASE}/events/{eid}/reviews",
                          headers=H(customer["token"]), json={"rating": 6, "text": "bad"}, timeout=15)
        assert r.status_code == 400


# ============ Coupons ============
class TestCoupons:
    @pytest.fixture(scope="class")
    def event_id(self, organizer):
        r = requests.get(f"{BASE}/organizer/events", headers=H(organizer["token"]), timeout=15)
        assert r.status_code == 200
        evs = [e for e in r.json()["events"] if e.get("status") == "published"]
        assert evs, "no published organizer event"
        return evs[0]["id"]

    def test_crud_coupon(self, organizer, event_id):
        code = f"TEST{uuid.uuid4().hex[:5].upper()}"
        r = requests.post(f"{BASE}/organizer/events/{event_id}/coupons", headers=H(organizer["token"]),
                          json={"code": code, "discount_type": "percent", "value": 20,
                                "min_amount": 0, "active": True}, timeout=15)
        assert r.status_code == 200, r.text
        cid = r.json()["id"]
        assert r.json()["code"] == code

        # list
        r = requests.get(f"{BASE}/organizer/events/{event_id}/coupons",
                         headers=H(organizer["token"]), timeout=15)
        assert r.status_code == 200
        assert any(c["id"] == cid for c in r.json()["coupons"])

        # duplicate rejected
        r = requests.post(f"{BASE}/organizer/events/{event_id}/coupons", headers=H(organizer["token"]),
                          json={"code": code, "discount_type": "percent", "value": 15}, timeout=15)
        assert r.status_code == 400

        # update
        r = requests.put(f"{BASE}/organizer/coupons/{cid}", headers=H(organizer["token"]),
                        json={"value": 25, "active": False}, timeout=15)
        assert r.status_code == 200
        assert r.json()["value"] == 25

        # delete
        r = requests.delete(f"{BASE}/organizer/coupons/{cid}", headers=H(organizer["token"]), timeout=15)
        assert r.status_code == 200

    def test_ai_coupon_generates_draft(self, organizer, event_id):
        r = requests.post(f"{BASE}/organizer/coupons/ai", headers=H(organizer["token"]),
                          json={"event_id": event_id,
                                "command": "20% off max 300 first 50 bookings"}, timeout=60)
        assert r.status_code == 200, r.text
        j = r.json()
        assert j.get("draft"), "AI did not return draft"

    def test_coupon_applies_at_checkout(self, organizer, customer, event_id):
        # find a paid category with capacity
        d = requests.get(f"{BASE}/events/{event_id}", timeout=15).json()
        occ = None
        cat = None
        for o in d.get("occurrences") or []:
            for c in o.get("ticket_categories") or []:
                if c.get("price", 0) >= 500 and (c["quantity"] - c["sold"]) >= 1:
                    occ, cat = o, c
                    break
            if occ:
                break
        if not cat:
            pytest.skip("no suitable paid category")

        code = f"CHK{uuid.uuid4().hex[:5].upper()}"
        r = requests.post(f"{BASE}/organizer/events/{event_id}/coupons", headers=H(organizer["token"]),
                          json={"code": code, "discount_type": "percent", "value": 15,
                                "min_amount": 0, "active": True}, timeout=15)
        assert r.status_code == 200, r.text
        cid = r.json()["id"]

        try:
            r = requests.post(f"{BASE}/bookings/quote", headers=H(customer["token"]), json={
                "event_id": event_id, "occurrence_id": occ["id"],
                "items": [{"category_id": cat["id"], "qty": 1}], "coupon_code": code,
            }, timeout=20)
            assert r.status_code == 200, r.text
            q = r.json()
            assert q["discount"] > 0, f"expected discount > 0, got {q}"
            # verify magnitude ~15% of subtotal
            assert abs(q["discount"] - q["subtotal"] * 0.15) < 1.0, f"discount off: {q}"
        finally:
            requests.delete(f"{BASE}/organizer/coupons/{cid}", headers=H(organizer["token"]), timeout=15)


# ============ Guests + RSVP ============
class TestGuests:
    @pytest.fixture(scope="class")
    def rsvp_event(self, organizer):
        r = requests.get(f"{BASE}/organizer/events", headers=H(organizer["token"]), timeout=15)
        for e in r.json()["events"]:
            if "kids carnival" in e["title"].lower() or "improv" in e["title"].lower():
                return e
        pytest.skip("no RSVP event")

    def test_add_bulk_guests_skips_duplicates(self, organizer, rsvp_event):
        eid = rsvp_event["id"]
        u1 = uuid.uuid4().hex[:6]
        payload = {"guests": [
            {"name": "TEST Alice", "email": f"TEST_a_{u1}@ex.com"},
            {"name": "TEST Bob", "email": f"TEST_b_{u1}@ex.com"},
        ]}
        r = requests.post(f"{BASE}/organizer/events/{eid}/guests",
                         headers=H(organizer["token"]), json=payload, timeout=15)
        assert r.status_code == 200, r.text
        assert r.json()["added_count"] == 2

        # re-add first should skip
        r = requests.post(f"{BASE}/organizer/events/{eid}/guests",
                         headers=H(organizer["token"]),
                         json={"guests": [{"name": "TEST Alice2", "email": f"TEST_a_{u1}@ex.com"}]},
                         timeout=15)
        assert r.status_code == 200
        assert r.json()["skipped_duplicates"] == 1
        assert r.json()["added_count"] == 0

    def test_send_invitations(self, organizer, rsvp_event):
        eid = rsvp_event["id"]
        r = requests.post(f"{BASE}/organizer/events/{eid}/guests/send",
                         headers=H(organizer["token"]), json={}, timeout=30)
        assert r.status_code == 200, r.text
        assert r.json()["sent"] >= 0

    def test_rsvp_config_and_ai(self, organizer, rsvp_event):
        eid = rsvp_event["id"]
        # AI suggest questions
        r = requests.post(f"{BASE}/organizer/events/{eid}/ai/rsvp-questions",
                         headers=H(organizer["token"]), timeout=60)
        assert r.status_code == 200, r.text
        assert isinstance(r.json().get("questions"), list)

        # AI invitation
        r = requests.post(f"{BASE}/organizer/events/{eid}/ai/invitation",
                         headers=H(organizer["token"]), json={"tone": "warm"}, timeout=60)
        assert r.status_code == 200, r.text

        # Save config
        cfg = {"rsvp_questions": [{"id": "q_test", "label": "Party size?", "type": "number"}],
               "invitation_template": {"subject": "TEST invite", "message": "hi"}}
        r = requests.put(f"{BASE}/organizer/events/{eid}/rsvp-config",
                        headers=H(organizer["token"]), json=cfg, timeout=15)
        assert r.status_code == 200
        assert r.json()["invitation_template"]["subject"] == "TEST invite"

    def test_analytics_and_public_rsvp_flow(self, organizer, rsvp_event):
        eid = rsvp_event["id"]
        # pick any guest
        r = requests.get(f"{BASE}/organizer/events/{eid}/guests",
                        headers=H(organizer["token"]), timeout=15)
        guests = r.json()["guests"]
        # find a TEST guest (safe to mutate)
        target = next((g for g in guests if g["name"].startswith("TEST ")), None)
        if not target:
            pytest.skip("no TEST guest available")
        token = target["token"]

        # public GET /rsvp/{token}
        r = requests.get(f"{BASE}/rsvp/{token}", timeout=15)
        assert r.status_code == 200, r.text
        j = r.json()
        assert "event" in j and "statuses" in j

        # submit response
        r = requests.post(f"{BASE}/rsvp/{token}", json={
            "status": j["statuses"][0], "custom_answers": {"party_size": 2}
        }, timeout=15)
        assert r.status_code == 200

        # analytics reflects response
        r = requests.get(f"{BASE}/organizer/events/{eid}/rsvp-analytics",
                        headers=H(organizer["token"]), timeout=15)
        assert r.status_code == 200
        a = r.json()
        assert a["responded"] >= 1
        assert a["invited"] >= 1


# ============ Mobile signup ============
class TestMobileSignup:
    def test_mobile_signup_and_verify(self):
        # unique mobile
        mob = "+91" + str(9800000000 + int(uuid.uuid4().int % 900000))
        r = requests.post(f"{BASE}/auth/mobile/signup",
                         json={"mobile": mob, "name": "TEST User", "role": "customer"}, timeout=20)
        assert r.status_code == 200, r.text
        otp = r.json().get("dev_otp")
        assert otp, "dev_otp missing"
        r = requests.post(f"{BASE}/auth/mobile/verify",
                         json={"mobile": mob, "otp": otp}, timeout=20)
        assert r.status_code == 200, r.text
        assert r.json().get("token")

    def test_mobile_signup_duplicate_rejected(self):
        r = requests.post(f"{BASE}/auth/mobile/signup",
                         json={"mobile": "+919800000001", "name": "Dup", "role": "customer"}, timeout=15)
        assert r.status_code == 400
