"""Organizer-owned coupon codes scoped to a single event."""
from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from typing import Optional, List

from core import db, gen_id, now, now_iso, require_roles, clean
import ai_service

router = APIRouter()


class CouponBody(BaseModel):
    code: str
    discount_type: str = "percent"  # percent | flat
    value: float
    categories: List[str] = []      # applicable category names ([] = all)
    min_amount: float = 0
    max_discount: Optional[float] = None
    usage_limit: Optional[int] = None
    per_user_limit: Optional[int] = None
    starts_at: Optional[str] = None
    expires_at: Optional[str] = None
    active: bool = True


def coupon_status(c: dict) -> str:
    if not c.get("active"):
        return "inactive"
    n = now_iso()
    if c.get("starts_at") and n < c["starts_at"]:
        return "scheduled"
    if c.get("expires_at") and n > c["expires_at"]:
        return "expired"
    if c.get("usage_limit") and c.get("used_count", 0) >= c["usage_limit"]:
        return "limit_reached"
    return "active"


async def validate_coupon(code: str, event_id: str, subtotal: float, user_id: str, category_names: list):
    """Returns (discount, coupon_doc). Checks event-scoped coupons first, then global admin coupons."""
    if not code:
        return 0.0, None
    code = code.upper().strip()
    c = await db.event_coupons.find_one({"code": code, "event_id": event_id}, {"_id": 0})
    if c:
        st = coupon_status(c)
        if st == "scheduled":
            raise HTTPException(400, "This coupon is not active yet.")
        if st == "expired":
            raise HTTPException(400, "This coupon has expired and is no longer available.")
        if st == "limit_reached":
            raise HTTPException(400, "This coupon has reached its usage limit.")
        if st == "inactive":
            raise HTTPException(400, "This coupon is not active.")
        if subtotal < (c.get("min_amount") or 0):
            raise HTTPException(400, f"Minimum order of ₹{c.get('min_amount')} required for this coupon.")
        if c.get("categories") and not any(cat in c["categories"] for cat in category_names):
            raise HTTPException(400, "This coupon does not apply to the selected ticket categories.")
        if c.get("per_user_limit"):
            used = await db.coupon_redemptions.count_documents({"coupon_id": c["id"], "user_id": user_id})
            if used >= c["per_user_limit"]:
                raise HTTPException(400, "You have already used this coupon the maximum number of times.")
        if c["discount_type"] == "percent":
            disc = subtotal * c["value"] / 100.0
            if c.get("max_discount"):
                disc = min(disc, c["max_discount"])
        else:
            disc = c["value"]
        return round(min(disc, subtotal), 2), c
    # fall back to global admin coupon
    g = await db.coupons.find_one({"code": code, "active": True}, {"_id": 0})
    if not g:
        raise HTTPException(400, "Invalid or expired coupon.")
    if subtotal < g.get("min_amount", 0):
        raise HTTPException(400, f"Minimum order of ₹{g.get('min_amount')} required for this coupon.")
    if g.get("usage_limit") and g.get("used_count", 0) >= g["usage_limit"]:
        raise HTTPException(400, "This coupon has reached its usage limit.")
    if g["type"] == "percent":
        disc = subtotal * g["value"] / 100.0
        if g.get("max_discount"):
            disc = min(disc, g["max_discount"])
    else:
        disc = g["value"]
    return round(min(disc, subtotal), 2), g


async def record_redemption(coupon: dict, user_id: str, booking_id: str, discount: float):
    if not coupon:
        return
    if coupon.get("event_id"):  # event coupon
        await db.event_coupons.update_one({"id": coupon["id"]}, {"$inc": {"used_count": 1}})
        await db.coupon_redemptions.insert_one({"id": gen_id(), "coupon_id": coupon["id"], "user_id": user_id,
                                                "booking_id": booking_id, "discount": discount, "at": now_iso()})
    else:
        await db.coupons.update_one({"code": coupon["code"]}, {"$inc": {"used_count": 1}})


async def _own_event(event_id, user):
    e = await db.events.find_one({"id": event_id, "organizer_id": user["id"]}, {"_id": 0})
    if not e:
        raise HTTPException(404, "Event not found")
    return e


@router.get("/organizer/events/{event_id}/coupons")
async def list_coupons(event_id: str, user=Depends(require_roles("organizer"))):
    await _own_event(event_id, user)
    coupons = await db.event_coupons.find({"event_id": event_id}, {"_id": 0}).sort("created_at", -1).to_list(200)
    for c in coupons:
        c["status"] = coupon_status(c)
        c["remaining"] = (c["usage_limit"] - c.get("used_count", 0)) if c.get("usage_limit") else None
        reds = await db.coupon_redemptions.find({"coupon_id": c["id"]}, {"_id": 0}).to_list(1000)
        c["redemptions"] = len(reds)
        c["discount_given"] = round(sum(r.get("discount", 0) for r in reds), 2)
    return {"coupons": coupons}


@router.post("/organizer/events/{event_id}/coupons")
async def create_coupon(event_id: str, body: CouponBody, user=Depends(require_roles("organizer"))):
    await _own_event(event_id, user)
    code = body.code.upper().strip()
    if await db.event_coupons.find_one({"code": code, "event_id": event_id}):
        raise HTTPException(400, "A coupon with this code already exists for this event.")
    doc = {"id": gen_id("ecp_"), "organizer_id": user["id"], "event_id": event_id, **body.model_dump(),
           "code": code, "used_count": 0, "created_at": now_iso(), "updated_at": now_iso()}
    await db.event_coupons.insert_one(dict(doc))
    doc["status"] = coupon_status(doc)
    return clean(doc)


@router.put("/organizer/coupons/{cid}")
async def update_coupon(cid: str, body: dict, user=Depends(require_roles("organizer"))):
    c = await db.event_coupons.find_one({"id": cid, "organizer_id": user["id"]})
    if not c:
        raise HTTPException(404, "Coupon not found")
    body.pop("id", None); body.pop("organizer_id", None); body.pop("used_count", None)
    if "code" in body:
        body["code"] = body["code"].upper().strip()
    body["updated_at"] = now_iso()
    await db.event_coupons.update_one({"id": cid}, {"$set": body})
    out = await db.event_coupons.find_one({"id": cid}, {"_id": 0})
    out["status"] = coupon_status(out)
    return out


@router.delete("/organizer/coupons/{cid}")
async def delete_coupon(cid: str, user=Depends(require_roles("organizer"))):
    await db.event_coupons.delete_one({"id": cid, "organizer_id": user["id"]})
    return {"message": "Coupon deleted."}


class CouponAI(BaseModel):
    event_id: str
    command: str


@router.post("/organizer/coupons/ai")
async def ai_coupon(body: CouponAI, user=Depends(require_roles("organizer"))):
    await _own_event(body.event_id, user)
    draft = await ai_service.parse_coupon(body.command, f"cpn_{user['id']}")
    return {"draft": draft, "message": "Review the suggested coupon and save it."}
