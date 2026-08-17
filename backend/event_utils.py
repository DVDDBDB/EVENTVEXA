"""Helpers for the Event -> Occurrence -> Venue model.

An Event contains many occurrences (a show at a specific date + venue + city).
Each occurrence owns its own ticket_categories (inventory) and a mode
(public | invite_only | rsvp | approval). Checkpoints live at the event level;
each ticket category grants access to a set of checkpoint ids.
"""

PUBLIC_MODES = ("public", "approval")  # visible in discovery
PRIVATE_MODES = ("rsvp", "invite_only")  # hidden guest-list events

from urllib.parse import quote_plus


def maps_link(occ):
    """Google Maps link for an occurrence (no API key needed). Uses a custom
    map_link if the organizer set one, else derives from venue + city."""
    if not occ:
        return None
    if occ.get("map_link"):
        return occ["map_link"]
    q = ", ".join([x for x in [occ.get("venue"), occ.get("city")] if x])
    return f"https://www.google.com/maps/search/?api=1&query={quote_plus(q)}" if q else None


def occs(e):
    return e.get("occurrences") or []


def cats(occ):
    return occ.get("ticket_categories") or []


def find_occ(e, occurrence_id):
    for o in occs(e):
        if o.get("id") == occurrence_id:
            return o
    return None


def find_cat(occ, category_id):
    for c in cats(occ):
        if c.get("id") == category_id:
            return c
    return None


def occ_is_free(occ):
    return bool(occ.get("is_free"))


def occ_paid(occ):
    """Whether an occurrence charges money."""
    mode = occ.get("mode", "public")
    if occ.get("is_free"):
        return False
    if mode == "public":
        return True
    return bool(occ.get("requires_payment"))


def event_is_free(e):
    o = occs(e)
    return bool(o) and all(occ.get("is_free") for occ in o)


def event_min_price(e):
    prices = [c.get("price", 0) for occ in occs(e) if not occ.get("is_free") for c in cats(occ)]
    return min(prices) if prices else 0


def event_cities(e):
    return sorted({o.get("city") for o in occs(e) if o.get("city")})


def event_dates(e):
    return sorted({o.get("date") for o in occs(e) if o.get("date")})


def event_capacity(e):
    return sum(c.get("quantity", 0) for o in occs(e) for c in cats(o))


def event_sold(e):
    return sum(c.get("sold", 0) for o in occs(e) for c in cats(o))


def public_occs(e):
    return [o for o in occs(e) if o.get("mode", "public") in PUBLIC_MODES and o.get("status") != "cancelled"]


def primary_occ(e):
    p = public_occs(e) or occs(e)
    return p[0] if p else {}


def event_card(e):
    pub = public_occs(e) or occs(e)
    cities = sorted({o.get("city") for o in pub if o.get("city")})
    dates = sorted({o.get("date") for o in pub if o.get("date")})
    prices = [c.get("price", 0) for o in pub if not o.get("is_free") for c in cats(o)]
    modes = sorted({o.get("mode", "public") for o in pub})
    prim = pub[0] if pub else {}
    return {
        "id": e["id"], "title": e["title"], "banner": e.get("banner"), "images": e.get("images", []),
        "cities": cities, "city": cities[0] if cities else None,
        "venue": prim.get("venue"), "genre": e.get("genre"), "category": e.get("category"),
        "tags": e.get("tags", []), "min_price": min(prices) if prices else 0,
        "is_free": event_is_free(e), "date": dates[0] if dates else None, "dates": dates,
        "occurrence_count": len(pub), "modes": modes,
        "is_featured": e.get("is_featured", False), "capacity": event_capacity(e),
        "sold": event_sold(e), "age_restriction": e.get("age_restriction"),
        "summary": (e.get("description") or "")[:180],
        "on_sale": any(o.get("on_sale", True) for o in pub),
        "coming_soon": bool(pub) and all(not o.get("on_sale", True) for o in pub),
        "rating": e.get("rating_avg", 0), "rating_count": e.get("rating_count", 0),
    }


def public_event(e):
    """Full event with derived fields + only visible occurrences for customer detail."""
    out = dict(e)
    out["occurrences"] = [o for o in occs(e) if o.get("status") != "cancelled"]
    out["cities"] = event_cities(e)
    out["dates"] = event_dates(e)
    out["min_price"] = event_min_price(e)
    out["is_free"] = event_is_free(e)
    out["capacity"] = event_capacity(e)
    out["sold"] = event_sold(e)
    prim = primary_occ(e)
    out["city"] = prim.get("city")
    out["venue"] = prim.get("venue")
    return out
