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
