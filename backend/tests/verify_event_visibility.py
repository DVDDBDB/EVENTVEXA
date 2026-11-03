"""Verify public visibility and historical booking behavior using disposable fixtures."""
import os
import uuid
from datetime import datetime, timedelta, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

import requests
from dotenv import load_dotenv
from pymongo import MongoClient


load_dotenv(Path(__file__).resolve().parents[1] / ".env")
API = "http://localhost:8001/api"
DB = MongoClient(os.environ["MONGO_URL"])[os.environ["DB_NAME"]]
SUFFIX = uuid.uuid4().hex[:10]
CUSTOMER = ("customer@eventra.example", "Customer@123")
ORGANIZER = ("organizer@eventra.example", "Organizer@123")
ADMIN = ("jaineel014@gmail.com", "Admin@12345")


def login(email, password):
    response = requests.post(
        f"{API}/auth/login",
        json={"email": email, "password": password},
        timeout=20,
    )
    assert response.status_code == 200, response.text
    return response.json()


def event_doc(event_id, occurrence_id, title, status, day, organizer_id):
    return {
        "id": event_id,
        "organizer_id": organizer_id,
        "title": title,
        "description": "Disposable visibility verification fixture.",
        "banner": None,
        "genre": "Music",
        "category": "Music",
        "tags": ["visibility-qa"],
        "is_featured": False,
        "status": status,
        "moderation_status": "approved",
        "occurrences": [{
            "id": occurrence_id,
            "label": "Visibility QA Show",
            "date": day.isoformat(),
            "time": "18:00",
            "end_date": day.isoformat(),
            "end_time": "20:00",
            "timezone": "Asia/Kolkata",
            "venue": "QA Venue",
            "city": "Ahmedabad",
            "status": "scheduled",
            "mode": "public",
            "requires_payment": False,
            "is_free": True,
            "on_sale": True,
            "ticket_categories": [{
                "id": f"cat_{event_id}",
                "name": "General",
                "type": "Regular",
                "price": 0,
                "quantity": 25,
                "sold": 0,
                "per_user_limit": 6,
                "per_txn_limit": 6,
                "checkpoint_ids": [],
            }],
        }],
        "checkpoints": [],
        "created_at": datetime.now(timezone.utc).isoformat(),
        "updated_at": datetime.now(timezone.utc).isoformat(),
    }


def booking_doc(booking_id, event, customer_id):
    occurrence = event["occurrences"][0]
    return {
        "id": booking_id,
        "user_id": customer_id,
        "event_id": event["id"],
        "event_title": event["title"],
        "event_banner": None,
        "occurrence_id": occurrence["id"],
        "occurrence_label": occurrence["label"],
        "city": occurrence["city"],
        "venue": occurrence["venue"],
        "show_date": occurrence["date"],
        "show_time": occurrence["time"],
        "event_timezone": occurrence["timezone"],
        "end_date": occurrence["end_date"],
        "end_time": occurrence["end_time"],
        "line_items": [{"name": "General", "qty": 1, "line_total": 0}],
        "subtotal": 0,
        "discount": 0,
        "convenience_fee": 0,
        "gst": 0,
        "credits_amount": 0,
        "total": 0,
        "paid": False,
        "ticket_count": 1,
        "status": "confirmed",
        "payment_status": "free",
        "created_at": datetime.now(timezone.utc).isoformat(),
    }


def assert_status(response, expected, message):
    assert response.status_code == expected, f"{message}: {response.status_code} {response.text}"


def main():
    customer = login(*CUSTOMER)
    organizer = login(*ORGANIZER)
    admin = login(*ADMIN)
    customer_headers = {"Authorization": f"Bearer {customer['token']}"}
    organizer_headers = {"Authorization": f"Bearer {organizer['token']}"}
    admin_headers = {"Authorization": f"Bearer {admin['token']}"}
    customer_id = customer["user"]["id"]
    organizer_id = organizer["user"]["id"]
    today = datetime.now(ZoneInfo("Asia/Kolkata")).date()

    active = event_doc(
        f"evt_visibility_active_{SUFFIX}",
        f"occ_visibility_active_{SUFFIX}",
        f"Visibility Active {SUFFIX}",
        "published",
        today + timedelta(days=2),
        organizer_id,
    )
    cancelled = event_doc(
        f"evt_visibility_cancelled_{SUFFIX}",
        f"occ_visibility_cancelled_{SUFFIX}",
        f"Visibility Cancelled {SUFFIX}",
        "cancelled",
        today + timedelta(days=2),
        organizer_id,
    )
    completed = event_doc(
        f"evt_visibility_completed_{SUFFIX}",
        f"occ_visibility_completed_{SUFFIX}",
        f"Visibility Completed {SUFFIX}",
        "published",
        today - timedelta(days=2),
        organizer_id,
    )
    running = event_doc(
        f"evt_visibility_running_{SUFFIX}",
        f"occ_visibility_running_{SUFFIX}",
        f"Visibility Running {SUFFIX}",
        "published",
        today,
        organizer_id,
    )
    running["occurrences"][0]["ends_at"] = (
        datetime.now(timezone.utc) + timedelta(hours=1)
    ).isoformat()
    multi = event_doc(
        f"evt_visibility_multi_{SUFFIX}",
        f"occ_visibility_multi_{SUFFIX}",
        f"Visibility Multi {SUFFIX}",
        "published",
        today + timedelta(days=2),
        organizer_id,
    )
    completed_occurrence = dict(multi["occurrences"][0])
    completed_occurrence["id"] = f"occ_visibility_multi_old_{SUFFIX}"
    completed_occurrence["date"] = (today - timedelta(days=2)).isoformat()
    completed_occurrence["end_date"] = (today - timedelta(days=2)).isoformat()
    multi["occurrences"] = [completed_occurrence, multi["occurrences"][0]]
    booking_ids = [
        f"bkg_visibility_cancelled_{SUFFIX}",
        f"bkg_visibility_completed_{SUFFIX}",
    ]
    event_ids = [
        active["id"],
        cancelled["id"],
        completed["id"],
        running["id"],
        multi["id"],
    ]

    try:
        DB.events.insert_many([active, cancelled, completed, running, multi])
        DB.bookings.insert_many([
            booking_doc(booking_ids[0], cancelled, customer_id),
            booking_doc(booking_ids[1], completed, customer_id),
        ])

        active_payload = {
            "event_id": active["id"],
            "occurrence_id": active["occurrences"][0]["id"],
            "items": [{
                "category_id": active["occurrences"][0]["ticket_categories"][0]["id"],
                "qty": 1,
            }],
        }
        active_quote = requests.post(
            f"{API}/bookings/quote",
            json=active_payload,
            headers=customer_headers,
            timeout=20,
        )
        assert_status(active_quote, 200, "active event quote must succeed")

        for fixture, expected, text in (
            (cancelled, 409, "cancelled"),
            (completed, 410, "ended"),
        ):
            payload = {
                "event_id": fixture["id"],
                "occurrence_id": fixture["occurrences"][0]["id"],
                "items": [{
                    "category_id": fixture["occurrences"][0]["ticket_categories"][0]["id"],
                    "qty": 1,
                }],
            }
            for endpoint in ("/bookings/quote", "/payments/order", "/bookings"):
                response = requests.post(
                    f"{API}{endpoint}",
                    json=payload,
                    headers=customer_headers,
                    timeout=20,
                )
                assert_status(response, expected, f"{text} event {endpoint} must be blocked")

        for fixture in (cancelled, completed):
            like = requests.post(
                f"{API}/events/{fixture['id']}/like",
                headers=customer_headers,
                timeout=20,
            )
            assert_status(like, 404, "inactive event must not be newly liked")
            wishlist = requests.post(
                f"{API}/events/{fixture['id']}/wishlist",
                json={"occurrence_id": fixture["occurrences"][0]["id"]},
                headers=customer_headers,
                timeout=20,
            )
            assert_status(wishlist, 404, "inactive event must not be newly wishlisted")

        listing = requests.get(f"{API}/events", timeout=20)
        assert_status(listing, 200, "public event list")
        listed_ids = {event["id"] for event in listing.json()["events"]}
        assert active["id"] in listed_ids, "active event must remain visible"
        assert running["id"] in listed_ids, "running event must remain visible"
        assert multi["id"] in listed_ids, "event with an upcoming occurrence must remain visible"
        assert cancelled["id"] not in listed_ids, "cancelled event must be hidden"
        assert completed["id"] not in listed_ids, "completed event must be hidden"

        search = requests.get(
            f"{API}/events",
            params={"q": "Visibility", "genre": "Music"},
            timeout=20,
        )
        assert_status(search, 200, "search and genre event list")
        search_ids = {event["id"] for event in search.json()["events"]}
        assert completed["id"] not in search_ids, "completed event must not reach search"
        assert cancelled["id"] not in search_ids, "cancelled event must not reach search"

        discovery = requests.get(f"{API}/events/discovery", timeout=20)
        assert_status(discovery, 200, "discovery list")
        discovery_ids = {
            event["id"]
            for group in ("featured", "trending", "today", "weekend", "next7", "recommended")
            for event in discovery.json().get(group, [])
        }
        for cards in discovery.json().get("by_genre", {}).values():
            discovery_ids.update(event["id"] for event in cards)
        assert cancelled["id"] not in discovery_ids, "cancelled event must not reach discovery"
        assert completed["id"] not in discovery_ids, "completed event must not reach discovery"
        assert running["id"] in discovery_ids, "running event must reach discovery"
        assert multi["id"] in discovery_ids, "multi-occurrence event must reach discovery"

        for fixture, expected_status in ((cancelled, "cancelled"), (active, "active")):
            detail = requests.get(f"{API}/events/{fixture['id']}", timeout=20)
            assert_status(detail, 200, "direct event detail")
            assert detail.json()["customer_status"] == expected_status

        for headers in ({}, customer_headers):
            detail = requests.get(
                f"{API}/events/{completed['id']}",
                headers=headers,
                timeout=20,
            )
            assert_status(detail, 404, "finished event must be hidden from public detail")

        for headers in (organizer_headers, admin_headers):
            detail = requests.get(
                f"{API}/events/{completed['id']}",
                headers=headers,
                timeout=20,
            )
            assert_status(detail, 200, "owner/admin must retain historical event detail")
            assert detail.json()["customer_status"] == "ended"

        history = requests.get(f"{API}/bookings", headers=customer_headers, timeout=20)
        assert_status(history, 200, "booking history")
        history_map = {booking["id"]: booking for booking in history.json()["bookings"]}
        assert history_map[booking_ids[0]]["event_status_label"] == "Event Cancelled"
        assert history_map[booking_ids[1]]["event_status_label"] == "Event Completed"

        for booking_id, expected_label in zip(
            booking_ids,
            ("Event Cancelled", "Event Completed"),
        ):
            detail = requests.get(
                f"{API}/bookings/{booking_id}",
                headers=customer_headers,
                timeout=20,
            )
            assert_status(detail, 200, "historical booking detail")
            assert detail.json()["event_status_label"] == expected_label
            assert detail.json()["event_title"].startswith("Visibility")

        organizer_events = requests.get(
            f"{API}/organizer/events",
            headers=organizer_headers,
            timeout=20,
        )
        assert_status(organizer_events, 200, "organizer historical events")
        organizer_ids = {event["id"] for event in organizer_events.json()["events"]}
        assert set(event_ids).issubset(organizer_ids)
        admin_events = requests.get(
            f"{API}/admin/events",
            headers=admin_headers,
            timeout=20,
        )
        assert_status(admin_events, 200, "admin historical events")
        admin_ids = {event["id"] for event in admin_events.json()["events"]}
        assert set(event_ids).issubset(admin_ids)
        print("PASS: active, cancelled, and completed visibility rules verified")
    finally:
        DB.bookings.delete_many({"id": {"$in": booking_ids}})
        DB.events.delete_many({"id": {"$in": event_ids}})


if __name__ == "__main__":
    main()