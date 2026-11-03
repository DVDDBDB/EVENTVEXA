"""Likes/favourites, verified reviews, and wishlist / notify-me."""
from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from typing import Optional

from core import db, gen_id, now_iso, get_current_user, require_roles, notify
from event_utils import is_customer_discoverable

router = APIRouter()


async def _require_customer_discoverable_event(event_id):
    event = await db.events.find_one({"id": event_id}, {"_id": 0})
    if not event or not is_customer_discoverable(event):
        raise HTTPException(404, "Event not found")
    return event


async def _update_rating(event_id):
    reviews = await db.reviews.find({"event_id": event_id, "status": "published"}, {"_id": 0}).to_list(5000)
    if reviews:
        avg = round(sum(r["rating"] for r in reviews) / len(reviews), 1)
    else:
        avg = 0
    await db.events.update_one({"id": event_id}, {"$set": {"rating_avg": avg, "rating_count": len(reviews)}})


# ---------------- Likes ----------------
@router.post("/events/{event_id}/like")
async def toggle_like(event_id: str, user=Depends(require_roles("customer"))):
    existing = await db.likes.find_one({"event_id": event_id, "user_id": user["id"]})
    if existing:
        await db.likes.delete_one({"id": existing["id"]})
        return {"liked": False}
    await _require_customer_discoverable_event(event_id)
    await db.likes.insert_one({"id": gen_id("like_"), "event_id": event_id, "user_id": user["id"], "created_at": now_iso()})
    return {"liked": True}


@router.get("/me/likes")
async def my_likes(user=Depends(get_current_user)):
    likes = await db.likes.find({"user_id": user["id"]}, {"_id": 0}).to_list(2000)
    ids = [l["event_id"] for l in likes]
    events = await db.events.find({"id": {"$in": ids}, "status": "published"}, {"_id": 0}).to_list(2000)
    from event_utils import event_card
    return {
        "events": [
            event_card(e)
            for e in events
            if is_customer_discoverable(e)
        ]
    }


# ---------------- Reviews ----------------
class ReviewBody(BaseModel):
    rating: int
    text: Optional[str] = ""


async def _can_review(event_id, user):
    booking = await db.bookings.find_one({"event_id": event_id, "user_id": user["id"], "status": "confirmed"})
    if not booking:
        return False, "You can review only events you've booked."
    cfg = await db.config.find_one({"key": "platform"}) or {}
    if cfg.get("reviews_require_event_passed", True):
        e = await db.events.find_one({"id": event_id}, {"_id": 0})
        dates = [o.get("date") for o in (e.get("occurrences") or []) if o.get("date")]
        if dates and max(dates) >= now_iso()[:10]:
            return False, "You can review this event after it has taken place."
    return True, None


@router.get("/events/{event_id}/reviews")
async def list_reviews(event_id: str):
    reviews = await db.reviews.find({"event_id": event_id, "status": "published"}, {"_id": 0}).sort("created_at", -1).to_list(500)
    for r in reviews:
        r.pop("reports", None)
    avg = round(sum(r["rating"] for r in reviews) / len(reviews), 1) if reviews else 0
    dist = {str(i): sum(1 for r in reviews if r["rating"] == i) for i in range(1, 6)}
    return {"reviews": reviews, "average": avg, "count": len(reviews), "distribution": dist}


@router.get("/events/{event_id}/review-eligibility")
async def review_eligibility(event_id: str, user=Depends(require_roles("customer"))):
    ok, reason = await _can_review(event_id, user)
    mine = await db.reviews.find_one({"event_id": event_id, "user_id": user["id"]}, {"_id": 0})
    return {"can_review": ok, "reason": reason, "my_review": mine}


@router.post("/events/{event_id}/reviews")
async def create_review(event_id: str, body: ReviewBody, user=Depends(require_roles("customer"))):
    if body.rating < 1 or body.rating > 5:
        raise HTTPException(400, "Rating must be between 1 and 5.")
    ok, reason = await _can_review(event_id, user)
    if not ok:
        raise HTTPException(403, reason)
    existing = await db.reviews.find_one({"event_id": event_id, "user_id": user["id"]})
    doc = {"event_id": event_id, "user_id": user["id"], "user_name": user.get("name"),
           "rating": body.rating, "text": (body.text or "").strip(), "status": "published",
           "reports": [], "updated_at": now_iso()}
    if existing:
        await db.reviews.update_one({"id": existing["id"]}, {"$set": doc})
        rid = existing["id"]
    else:
        doc.update({"id": gen_id("rev_"), "created_at": now_iso()})
        await db.reviews.insert_one(dict(doc))
        rid = doc["id"]
    await _update_rating(event_id)
    return {"message": "Review saved.", "id": rid}


@router.post("/reviews/{rid}/report")
async def report_review(rid: str, user=Depends(get_current_user)):
    r = await db.reviews.find_one({"id": rid})
    if not r:
        raise HTTPException(404, "Review not found")
    await db.reviews.update_one({"id": rid}, {"$addToSet": {"reports": user["id"]}, "$set": {"status": "reported"}})
    return {"message": "Review reported to moderators."}


# ---------------- Wishlist / Notify ----------------
class WishBody(BaseModel):
    occurrence_id: Optional[str] = None


@router.post("/events/{event_id}/wishlist")
async def toggle_wishlist(event_id: str, body: WishBody, user=Depends(require_roles("customer"))):
    existing = await db.wishlists.find_one({"event_id": event_id, "user_id": user["id"]})
    if existing:
        await db.wishlists.delete_one({"id": existing["id"]})
        return {"wishlisted": False}
    await _require_customer_discoverable_event(event_id)
    await db.wishlists.insert_one({"id": gen_id("wsh_"), "event_id": event_id, "user_id": user["id"],
                                   "occurrence_id": body.occurrence_id, "notified": False, "created_at": now_iso()})
    return {"wishlisted": True}


@router.get("/me/wishlist")
async def my_wishlist(user=Depends(get_current_user)):
    items = await db.wishlists.find({"user_id": user["id"]}, {"_id": 0}).to_list(2000)
    ids = [w["event_id"] for w in items]
    events = await db.events.find({"id": {"$in": ids}, "status": "published"}, {"_id": 0}).to_list(2000)
    from event_utils import event_card
    return {
        "events": [
            event_card(e)
            for e in events
            if is_customer_discoverable(e)
        ]
    }
