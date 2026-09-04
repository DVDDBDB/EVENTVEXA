from fastapi import APIRouter, Depends
from pydantic import BaseModel
from typing import Optional

from core import db, get_current_user, now_iso

router = APIRouter()


class PushTokenBody(BaseModel):
    token: str
    platform: Optional[str] = None


@router.post("/notifications/push-token")
async def save_push_token(body: PushTokenBody, user=Depends(get_current_user)):
    await db.users.update_one({"id": user["id"]}, {"$set": {
        "expo_push_token": body.token, "push_platform": body.platform, "push_updated_at": now_iso()}})
    return {"ok": True}


@router.delete("/notifications/push-token")
async def clear_push_token(user=Depends(get_current_user)):
    await db.users.update_one({"id": user["id"]}, {"$unset": {"expo_push_token": ""}})
    return {"ok": True}


@router.get("/notifications")
async def list_notifications(user=Depends(get_current_user)):
    docs = await db.notifications.find({"user_id": user["id"]}, {"_id": 0}).sort("created_at", -1).to_list(100)
    unread = sum(1 for d in docs if not d.get("read"))
    return {"notifications": docs, "unread": unread}


@router.post("/notifications/{nid}/read")
async def mark_notification_read(nid: str, user=Depends(get_current_user)):
    await db.notifications.update_one({"id": nid, "user_id": user["id"]}, {"$set": {"read": True}})
    return {"ok": True}


@router.post("/notifications/read-all")
async def mark_all_read(user=Depends(get_current_user)):
    await db.notifications.update_many({"user_id": user["id"], "read": {"$ne": True}}, {"$set": {"read": True}})
    return {"ok": True}
