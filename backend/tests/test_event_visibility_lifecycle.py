# Event lifecycle visibility regression tests (public feeds, detail auth, booking history, booking rejects)
import os
import sys
import uuid
from datetime import datetime, timedelta, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

import pytest
import requests
from dotenv import load_dotenv
from pymongo import MongoClient

ROOT = Path(__file__).resolve().parents[1]
load_dotenv(ROOT / ".env")
load_dotenv(ROOT.parent / "frontend" / ".env")
sys.path.insert(0, str(ROOT))
from event_utils import (  # noqa: E402
    occurrence_end_datetime, occurrence_has_ended, occurrence_availability, event_availability,
)

BASE_URL = os.environ.get("REACT_APP_BACKEND_URL").rstrip("/")
API = f"{BASE_URL}/api"
DB = MongoClient(os.environ["MONGO_URL"])[os.environ["DB_NAME"]]
SFX = uuid.uuid4().hex[:8]
TODAY = datetime.now(ZoneInfo("Asia/Kolkata")).date()


def _login(email, pw):
    r = requests.post(f"{API}/auth/login", json={"email": email, "password": pw}, timeout=30)
    if r.status_code != 200:
        pytest.skip(f"login failed {email}: {r.status_code}")
    d = r.json()
    return {"Authorization": f"Bearer {d['token']}"}, d["user"]["id"]


def _occ(oid, day, city="Ahmedabad", mode="public", status="scheduled", **extra):
    o = {"id": oid, "label": "QA", "date": day.isoformat(), "time": "18:00",
         "end_date": day.isoformat(), "end_time": "20:00", "timezone": "Asia/Kolkata",
         "venue": "QA Venue", "city": city, "status": status, "mode": mode,
         "requires_payment": False, "is_free": True, "on_sale": True,
         "ticket_categories": [{"id": f"cat_{oid}", "name": "General", "type": "Regular", "price": 0,
                                "quantity": 25, "sold": 0, "per_user_limit": 6, "per_txn_limit": 6,
                                "checkpoint_ids": []}]}
    o.update(extra)
    return o


def _event(key, org_id, occs, status="published"):
    return {"id": f"evt_TEST_{key}_{SFX}", "organizer_id": org_id, "title": f"TESTVIS {key} {SFX}",
            "description": "TESTVIS disposable", "genre": "Music", "category": "Music",
            "tags": ["testvis"], "is_featured": True, "status": status, "moderation_status": "approved",
            "occurrences": occs, "checkpoints": [],
            "created_at": datetime.now(timezone.utc).isoformat()}


@pytest.fixture(scope="module")
def ctx():
    cust_h, cust_id = _login("customer@eventra.example", "Customer@123")
    org_h, org_id = _login("organizer@eventra.example", "Organizer@123")
    adm_h, _ = _login("jaineel014@gmail.com", "Admin@12345")
    now = datetime.now(timezone.utc)
    E = {}
    E["A"] = _event("A", org_id, [_occ(f"occA{SFX}", TODAY + timedelta(days=3))])
    E["B"] = _event("B", org_id, [_occ(f"occB{SFX}", TODAY, ends_at=(now + timedelta(hours=1)).isoformat())])
    E["C"] = _event("C", org_id, [_occ(f"occC{SFX}", TODAY - timedelta(days=2))])
    E["D"] = _event("D", org_id, [_occ(f"occDold{SFX}", TODAY - timedelta(days=2), city="Surat"),
                                  _occ(f"occDnew{SFX}", TODAY + timedelta(days=4), city="Pune")])
    E["E"] = _event("E", org_id, [_occ(f"occE1{SFX}", TODAY - timedelta(days=3)),
                                  _occ(f"occE2{SFX}", TODAY - timedelta(days=1))])
    E["F"] = _event("F", org_id, [_occ(f"occF{SFX}", TODAY + timedelta(days=3))], status="cancelled")
    # occurrence-level cancel only + ended, all inactive
    E["G"] = _event("G", org_id, [_occ(f"occG1{SFX}", TODAY + timedelta(days=3), status="cancelled"),
                                  _occ(f"occG2{SFX}", TODAY - timedelta(days=3))])
    # private rsvp upcoming must stay hidden
    E["P"] = _event("P", org_id, [_occ(f"occP{SFX}", TODAY + timedelta(days=3), mode="rsvp")])
    # just-ended (1 minute ago) via end_date/end_time in IST
    ist_past = (now - timedelta(minutes=2)).astimezone(ZoneInfo("Asia/Kolkata"))
    E["J"] = _event("J", org_id, [_occ(f"occJ{SFX}", ist_past.date(), time="00:00",
                                       end_time=ist_past.strftime("%H:%M:%S"))])
    DB.events.insert_many([dict(v) for v in E.values()])
    bk = f"bkg_TEST_C_{SFX}"
    o = E["C"]["occurrences"][0]
    DB.bookings.insert_one({"id": bk, "user_id": cust_id, "event_id": E["C"]["id"], "event_title": E["C"]["title"],
                            "occurrence_id": o["id"], "occurrence_label": "QA", "city": o["city"], "venue": o["venue"],
                            "show_date": o["date"], "show_time": o["time"], "event_timezone": "Asia/Kolkata",
                            "end_date": o["end_date"], "end_time": o["end_time"],
                            "line_items": [{"name": "General", "qty": 1, "line_total": 0}], "subtotal": 0,
                            "discount": 0, "convenience_fee": 0, "gst": 0, "credits_amount": 0, "total": 0,
                            "paid": False, "ticket_count": 1, "status": "confirmed", "payment_status": "free",
                            "created_at": now.isoformat()})
    like_ids = []
    for k in ("A", "C", "E", "F"):
        lid = f"like_TEST_{k}_{SFX}"
        like_ids.append(lid)
        DB.likes.insert_one({"id": lid, "event_id": E[k]["id"], "user_id": cust_id, "created_at": now.isoformat()})
        DB.wishlists.insert_one({"id": f"wsh_TEST_{k}_{SFX}", "event_id": E[k]["id"], "user_id": cust_id,
                                 "occurrence_id": None, "notified": False, "created_at": now.isoformat()})
    yield {"E": E, "cust": cust_h, "org": org_h, "adm": adm_h, "bk": bk}
    ids = [v["id"] for v in E.values()]
    DB.events.delete_many({"id": {"$in": ids}})
    DB.bookings.delete_many({"id": bk})
    DB.bookings.delete_many({"event_id": {"$in": ids}})
    DB.tickets.delete_many({"event_id": {"$in": ids}})
    DB.likes.delete_many({"event_id": {"$in": ids}})
    DB.wishlists.delete_many({"event_id": {"$in": ids}})


def _list_ids(**params):
    r = requests.get(f"{API}/events", params=params, timeout=30)
    assert r.status_code == 200
    return {e["id"] for e in r.json()["events"]}, r.json()["events"]


def _disc_ids(city=None):
    r = requests.get(f"{API}/events/discovery", params={"city": city} if city else None, timeout=30)
    assert r.status_code == 200
    d = r.json()
    ids = {e["id"] for g in ("featured", "trending", "today", "weekend", "next7", "recommended") for e in d[g]}
    for v in d["by_genre"].values():
        ids.update(e["id"] for e in v)
    return ids


VISIBLE = ("A", "B", "D")
HIDDEN = ("C", "E", "F", "G", "P", "J")


# Public list / search / genre / discovery
class TestPublicFeeds:
    def test_list(self, ctx):
        ids, _ = _list_ids()
        for k in VISIBLE:
            assert ctx["E"][k]["id"] in ids, k
        for k in HIDDEN:
            assert ctx["E"][k]["id"] not in ids, k

    def test_search_and_genre(self, ctx):
        ids, _ = _list_ids(q="TESTVIS", genre="Music")
        assert {ctx["E"][k]["id"] for k in VISIBLE} <= ids
        assert not ({ctx["E"][k]["id"] for k in HIDDEN} & ids)

    def test_discovery(self, ctx):
        ids = _disc_ids()
        assert {ctx["E"][k]["id"] for k in VISIBLE} <= ids
        assert not ({ctx["E"][k]["id"] for k in HIDDEN} & ids)

    def test_multi_occ_card_only_active(self, ctx):
        _, cards = _list_ids(q=SFX)
        d = next(c for c in cards if c["id"] == ctx["E"]["D"]["id"])
        assert d["cities"] == ["Pune"] and d["occurrence_count"] == 1
        assert d["date"] == (TODAY + timedelta(days=4)).isoformat()
        surat, _ = _list_ids(city="Surat", q=SFX)
        assert ctx["E"]["D"]["id"] not in surat
        assert ctx["E"]["D"]["id"] not in _disc_ids("Surat")


# Detail authorization
class TestDetail:
    @pytest.mark.parametrize("k", ["C", "E", "J"])
    def test_ended_404_public(self, ctx, k):
        for h in ({}, ctx["cust"]):
            r = requests.get(f"{API}/events/{ctx['E'][k]['id']}", headers=h, timeout=30)
            assert r.status_code == 404, (k, r.status_code)

    @pytest.mark.parametrize("k", ["C", "E"])
    def test_ended_200_owner_admin(self, ctx, k):
        for h in (ctx["org"], ctx["adm"]):
            r = requests.get(f"{API}/events/{ctx['E'][k]['id']}", headers=h, timeout=30)
            assert r.status_code == 200 and r.json()["customer_status"] == "ended"

    def test_active_and_cancelled_detail(self, ctx):
        for k, st in (("A", "active"), ("B", "active"), ("D", "active"), ("F", "cancelled")):
            r = requests.get(f"{API}/events/{ctx['E'][k]['id']}", timeout=30)
            assert r.status_code == 200 and r.json()["customer_status"] == st, k

    def test_org_admin_management(self, ctx):
        ids = {v["id"] for v in ctx["E"].values()}
        r = requests.get(f"{API}/organizer/events", headers=ctx["org"], timeout=30)
        assert r.status_code == 200 and ids <= {e["id"] for e in r.json()["events"]}
        r = requests.get(f"{API}/admin/events", headers=ctx["adm"], timeout=30)
        assert r.status_code == 200 and ids <= {e["id"] for e in r.json()["events"]}


# Booking history + booking rejects
class TestBookings:
    def test_history(self, ctx):
        r = requests.get(f"{API}/bookings", headers=ctx["cust"], timeout=30)
        assert r.status_code == 200
        b = {x["id"]: x for x in r.json()["bookings"]}[ctx["bk"]]
        assert b["event_status_label"] == "Event Completed"
        r = requests.get(f"{API}/bookings/{ctx['bk']}", headers=ctx["cust"], timeout=30)
        assert r.status_code == 200 and r.json()["event_title"] == ctx["E"]["C"]["title"]

    @pytest.mark.parametrize("k,oi,code", [("C", 0, 410), ("E", 1, 410), ("D", 0, 410), ("F", 0, 409),
                                           ("G", 0, 409), ("J", 0, 410)])
    def test_rejects(self, ctx, k, oi, code):
        o = ctx["E"][k]["occurrences"][oi]
        p = {"event_id": ctx["E"][k]["id"], "occurrence_id": o["id"],
             "items": [{"category_id": o["ticket_categories"][0]["id"], "qty": 1}]}
        for ep in ("/bookings/quote", "/payments/order", "/bookings"):
            r = requests.post(f"{API}{ep}", json=p, headers=ctx["cust"], timeout=30)
            assert r.status_code == code, (k, ep, r.status_code, r.text)

    def test_active_quote_ok(self, ctx):
        for k, oi in (("A", 0), ("B", 0), ("D", 1)):
            o = ctx["E"][k]["occurrences"][oi]
            p = {"event_id": ctx["E"][k]["id"], "occurrence_id": o["id"],
                 "items": [{"category_id": o["ticket_categories"][0]["id"], "qty": 1}]}
            r = requests.post(f"{API}/bookings/quote", json=p, headers=ctx["cust"], timeout=30)
            assert r.status_code == 200, (k, r.text)


# Saved / liked feeds
class TestSaved:
    @pytest.mark.parametrize("ep", ["/me/likes", "/me/wishlist"])
    def test_only_active(self, ctx, ep):
        r = requests.get(f"{API}{ep}", headers=ctx["cust"], timeout=30)
        assert r.status_code == 200
        ids = {e["id"] for e in r.json()["events"]}
        assert ctx["E"]["A"]["id"] in ids
        for k in ("C", "E", "F"):
            assert ctx["E"][k]["id"] not in ids


# AI find - only active events in candidate set
class TestAIFind:
    def test_ai_find(self, ctx):
        r = requests.post(f"{API}/ai/customer/find", json={"query": f"TESTVIS {SFX} music events"},
                          headers=ctx["cust"], timeout=90)
        assert r.status_code == 200, r.text
        ids = {e["id"] for e in r.json()["events"]}
        assert not ({ctx["E"][k]["id"] for k in HIDDEN} & ids)
        print("AI returned", len(ids), "events; fixtures:", ids & {v["id"] for v in ctx["E"].values()})


# Pure helper boundary tests
class TestHelpers:
    def test_exact_end_instant_active(self):
        end = datetime(2026, 1, 10, 14, 30, tzinfo=timezone.utc)
        occ = {"ends_at": end.isoformat()}
        assert occurrence_has_ended(occ, now=end) is False
        assert occurrence_availability(occ, now=end) == "active"
        assert occurrence_has_ended(occ, now=end + timedelta(microseconds=1)) is True

    def test_timezone_parsing(self):
        occ = {"end_date": "2026-01-10", "end_time": "20:00"}  # default IST -> 14:30 UTC
        assert occurrence_end_datetime(occ) == datetime(2026, 1, 10, 14, 30, tzinfo=timezone.utc)
        occ2 = {"end_date": "2026-01-10", "end_time": "20:00", "timezone": "America/New_York"}
        assert occurrence_end_datetime(occ2) == datetime(2026, 1, 11, 1, 0, tzinfo=timezone.utc)
        occ3 = {"ends_at": "2026-01-10T20:00:00"}  # naive -> IST
        assert occurrence_end_datetime(occ3) == datetime(2026, 1, 10, 14, 30, tzinfo=timezone.utc)
        occ4 = {"ends_at": "2026-01-10T20:00:00Z"}
        assert occurrence_end_datetime(occ4) == datetime(2026, 1, 10, 20, 0, tzinfo=timezone.utc)

    def test_event_availability(self):
        now = datetime(2026, 1, 10, tzinfo=timezone.utc)
        past = {"ends_at": "2026-01-01T00:00:00Z"}
        fut = {"ends_at": "2026-02-01T00:00:00Z"}
        assert event_availability({"occurrences": [past, fut]}, now) == "active"
        assert event_availability({"occurrences": [past, past]}, now) == "ended"
        assert event_availability({"status": "cancelled", "occurrences": [fut]}, now) == "cancelled"
        assert event_availability({"occurrences": [{**fut, "status": "cancelled"}, past]}, now) == "ended"
