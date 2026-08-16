from fastapi import APIRouter, Depends, HTTPException, Query
from typing import Optional
from datetime import date, timedelta

from core import db, get_optional_user, get_config

router = APIRouter()


def _min_price(e):
    prices = [c.get("price", 0) for c in e.get("ticket_categories", []) if not e.get("is_free")]
    return min(prices) if prices else 0


def _event_dates(e):
    return sorted([s.get("date") for s in e.get("shows", []) if s.get("date")])


def _capacity(e):
    return sum(c.get("quantity", 0) for c in e.get("ticket_categories", []))


def _sold(e):
    return sum(c.get("sold", 0) for c in e.get("ticket_categories", []))


def _card(e):
    dates = _event_dates(e)
    return {
        "id": e["id"], "title": e["title"], "banner": e.get("banner"), "images": e.get("images", []),
        "city": e.get("city"), "venue": e.get("venue"), "genre": e.get("genre"), "category": e.get("category"),
        "tags": e.get("tags", []), "min_price": _min_price(e), "is_free": e.get("is_free", False),
        "date": dates[0] if dates else None, "dates": dates, "is_featured": e.get("is_featured", False),
        "capacity": _capacity(e), "sold": _sold(e), "age_restriction": e.get("age_restriction"),
        "summary": (e.get("description") or "")[:180],
    }


def _date_range(kind, frm=None, to=None):
    today = date.today()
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


async def _published_events(city=None):
    q = {"status": "published"}
    if city and city.lower() != "all":
        q["city"] = city
    return await db.events.find(q, {"_id": 0}).to_list(500)


@router.get("/genres")
async def genres():
    return await db.genres.find({"enabled": True}, {"_id": 0}).sort("order", 1).to_list(100)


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
    events = await _published_events(city)
    cards = [_card(e) for e in events]
    today = date.today()
    ws, we = _date_range("weekend")

    def in_range(c, s, e):
        return c["date"] and s and e and s.isoformat() <= c["date"] <= e.isoformat()

    featured = [c for c in cards if c["is_featured"]][:6]
    trending = sorted(cards, key=lambda c: c["sold"], reverse=True)[:8]
    today_events = [c for c in cards if c["date"] == today.isoformat()][:8]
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
    events = await _published_events(city)
    cards = [_card(e) for e in events]
    if genre and genre.lower() != "all":
        cards = [c for c in cards if (c["genre"] or "").lower() == genre.lower()]
    if q:
        ql = q.lower()
        cards = [c for c in cards if ql in (c["title"] + " " + " ".join(c["tags"]) + " " + (c["summary"] or "")).lower()]
    if date_filter:
        s, e = _date_range(date_filter, frm, to)
        if s and e:
            cards = [c for c in cards if c["date"] and s.isoformat() <= c["date"] <= e.isoformat()]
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
    if e["status"] != "published":
        is_owner = user and (user.get("id") == e.get("organizer_id") or user.get("role") == "admin")
        if not is_owner:
            raise HTTPException(404, "Event not found")
    org = await db.users.find_one({"id": e.get("organizer_id")}, {"_id": 0, "password_hash": 0})
    e["organizer_name"] = (org or {}).get("name") if org else None
    e["min_price"] = _min_price(e)
    e["capacity"] = _capacity(e)
    e["sold"] = _sold(e)
    return e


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
    svcs = await db.services.find({"active": True}, {"_id": 0}).sort("order", 1).to_list(200)
    return svcs
