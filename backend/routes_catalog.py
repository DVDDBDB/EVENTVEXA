from fastapi import APIRouter, Depends, HTTPException
from typing import Optional
from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo

from core import db, get_optional_user, get_config, has_full_access
from event_utils import (
    DEFAULT_EVENT_TIMEZONE,
    event_availability,
    event_card,
    is_customer_discoverable,
    public_event,
    public_occs,
    occs,
)

router = APIRouter()


def _dl_past(deadline):
    if not deadline:
        return False
    try:
        from datetime import datetime, timezone
        d = datetime.fromisoformat(str(deadline).replace("Z", "+00:00"))
        if d.tzinfo is None:
            d = d.replace(tzinfo=timezone.utc)
        return datetime.now(timezone.utc) > d
    except Exception:
        return False


def _date_range(kind, frm=None, to=None):
    today = datetime.now(ZoneInfo(DEFAULT_EVENT_TIMEZONE)).date()
    if kind == "today":
        return today, today
    if kind == "tomorrow":
        return today + timedelta(days=1), today + timedelta(days=1)
    if kind == "weekend":
        sat = today + timedelta((5 - today.weekday()) % 7)
        return sat, sat + timedelta(days=1)
    if kind == "next7":
        return today, today + timedelta(days=7)
    if kind == "custom" and frm and to:
        try:
            return date.fromisoformat(frm), date.fromisoformat(to)
        except Exception:
            return None, None
    return None, None


async def _published_events():
    return await db.events.find({"status": "published"}, {"_id": 0}).to_list(500)


def _has_public(e):
    return len(public_occs(e)) > 0


def _is_publicly_visible(e):
    return _has_public(e) and event_availability(e) == "active" and is_customer_discoverable(e)


def _matches_city(card, city):
    if not city or city.lower() == "all":
        return True
    return city in (card.get("cities") or [])


@router.get("/genres")
async def genres():
    return await db.genres.find({"enabled": True}, {"_id": 0}).sort("order", 1).to_list(100)


@router.get("/genres/header")
async def header_genres():
    gs = await db.genres.find({"enabled": True, "header": True}, {"_id": 0}).sort("order", 1).to_list(20)
    if not gs:
        gs = await db.genres.find({"enabled": True}, {"_id": 0}).sort("order", 1).to_list(5)
    return gs[:5]


@router.get("/cities")
async def cities():
    return await db.cities.find({"enabled": True}, {"_id": 0}).sort("name", 1).to_list(200)


@router.get("/config/public")
async def config_public():
    cfg = await get_config()
    return {"currency": cfg["currency"], "currency_symbol": cfg["currency_symbol"],
            "gst_percent": cfg["gst_percent"], "brand_name": cfg["brand_name"],
            "rewards": cfg["rewards"], "convenience_fee_percent": cfg["convenience_fee_percent"],
            "convenience_fee_flat": cfg["convenience_fee_flat"]}


@router.get("/events/discovery")
async def discovery(city: Optional[str] = None):
    events = [e for e in await _published_events() if _is_publicly_visible(e)]
    cards = [event_card(e) for e in events]
    cards = [c for c in cards if _matches_city(c, city)]
    today = datetime.now(ZoneInfo(DEFAULT_EVENT_TIMEZONE)).date()
    ws, we = _date_range("weekend")

    def in_range(c, s, e):
        return any(s and e and s.isoformat() <= d <= e.isoformat() for d in (c.get("dates") or []))

    featured = [c for c in cards if c["is_featured"]][:6]
    trending = sorted(cards, key=lambda c: c["sold"], reverse=True)[:8]
    today_events = [c for c in cards if today.isoformat() in (c.get("dates") or [])][:8]
    weekend = [c for c in cards if in_range(c, ws, we)][:8]
    next7 = [c for c in cards if in_range(c, today, today + timedelta(days=7))][:12]
    by_genre = {}
    for c in cards:
        by_genre.setdefault(c["genre"] or "Others", []).append(c)
    genre_list = await db.genres.find({"enabled": True}, {"_id": 0}).sort("order", 1).to_list(100)
    return {
        "featured": featured or trending[:4], "trending": trending, "today": today_events,
        "weekend": weekend, "next7": next7, "recommended": trending[:6],
        "genres": genre_list, "by_genre": {k: v[:8] for k, v in by_genre.items()},
        "total": len(cards),
    }


@router.get("/events")
async def list_events(city: Optional[str] = None, genre: Optional[str] = None, q: Optional[str] = None,
                      date_filter: Optional[str] = None, frm: Optional[str] = None, to: Optional[str] = None,
                      price_min: Optional[float] = None, price_max: Optional[float] = None,
                      sort: str = "date"):
    events = [e for e in await _published_events() if _is_publicly_visible(e)]
    cards = [event_card(e) for e in events]
    cards = [c for c in cards if _matches_city(c, city)]
    if genre and genre.lower() != "all":
        cards = [c for c in cards if (c["genre"] or "").lower() == genre.lower()]
    if q:
        ql = q.lower()
        cards = [c for c in cards if ql in (c["title"] + " " + " ".join(c["tags"]) + " " + (c["summary"] or "")).lower()]
    if date_filter:
        s, e = _date_range(date_filter, frm, to)
        if s and e:
            cards = [c for c in cards if any(s.isoformat() <= d <= e.isoformat() for d in (c.get("dates") or []))]
    if price_min is not None:
        cards = [c for c in cards if c["min_price"] >= price_min]
    if price_max is not None:
        cards = [c for c in cards if c["min_price"] <= price_max]
    if sort == "price":
        cards.sort(key=lambda c: c["min_price"])
    elif sort == "popular":
        cards.sort(key=lambda c: c["sold"], reverse=True)
    else:
        cards.sort(key=lambda c: c["date"] or "9999")
    return {"events": cards, "count": len(cards)}


@router.get("/events/{event_id}")
async def event_detail(event_id: str, user=Depends(get_optional_user)):
    e = await db.events.find_one({"id": event_id}, {"_id": 0})
    if not e:
        raise HTTPException(404, "Event not found")
    is_owner_or_admin = user and (
        user.get("id") == e.get("organizer_id") or user.get("role") == "admin" or has_full_access(user)
    )
    if e["status"] not in ("published", "cancelled") and not is_owner_or_admin:
        raise HTTPException(404, "Event not found")
    if event_availability(e) == "ended" and not is_owner_or_admin:
        raise HTTPException(404, "Event not found")
    org = await db.users.find_one({"id": e.get("organizer_id")}, {"_id": 0, "password_hash": 0})
    out = public_event(e)
    out["organizer_name"] = (org or {}).get("name") if org else None
    out["rating"] = {"average": e.get("rating_avg", 0), "count": e.get("rating_count", 0)}
    out["on_sale"] = any(
        o.get("on_sale", True) and o.get("availability") == "active"
        for o in out["occurrences"]
    )
    out["gallery"] = e.get("gallery", [])
    out["cover"] = e.get("cover")
    dl = e.get("deadlines") or {}
    out["deadlines"] = dl
    out["closed"] = {k: _dl_past(v) for k, v in dl.items()}
    out["customer_status"] = event_availability(e)
    out["liked"] = False
    out["wishlisted"] = False
    out["has_booking"] = False
    if user and user.get("role") == "customer":
        out["liked"] = bool(await db.likes.find_one({"event_id": event_id, "user_id": user["id"]}))
        out["wishlisted"] = bool(await db.wishlists.find_one({"event_id": event_id, "user_id": user["id"]}))
        out["has_booking"] = bool(await db.bookings.find_one({"event_id": event_id, "user_id": user["id"], "status": "confirmed"}))
    return out


@router.get("/legal")
async def legal_list():
    return await db.legal_docs.find({"published": True}, {"_id": 0, "content": 0}).to_list(50)


@router.get("/legal/{slug}")
async def legal_detail(slug: str):
    doc = await db.legal_docs.find_one({"slug": slug, "published": True}, {"_id": 0})
    if not doc:
        raise HTTPException(404, "Document not found")
    return doc


@router.get("/services")
async def public_services():
    return await db.services.find({"active": True}, {"_id": 0}).sort("order", 1).to_list(200)
