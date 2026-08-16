from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from typing import Optional

from core import db, gen_id, now_iso, get_current_user, get_config, clean

router = APIRouter()


@router.get("/support/faqs")
async def faqs(q: Optional[str] = None, audience: Optional[str] = None):
    query = {"published": True}
    docs = await db.faqs.find(query, {"_id": 0}).to_list(300)
    if audience:
        docs = [d for d in docs if d.get("audience") in (audience, "all")]
    if q:
        ql = q.lower()
        docs = [d for d in docs if ql in (d["question"] + " " + d["answer"]).lower()]
    return {"faqs": docs}


@router.get("/support/contact")
async def contact():
    cms = await db.cms.find_one({"key": "home"}, {"_id": 0}) or {}
    support = cms.get("support", {})
    return {"phone": support.get("phone", "+91 79000 00000"),
            "whatsapp": support.get("whatsapp", "+91 79000 00000"),
            "email": support.get("email", "support@eventra.example"),
            "hours": support.get("hours", "Mon-Sat, 10am - 7pm IST")}


class TicketBody(BaseModel):
    subject: str
    category: str = "General"
    message: str
    context: Optional[dict] = None


@router.post("/support/tickets")
async def create_ticket(body: TicketBody, user=Depends(get_current_user)):
    t = {"id": gen_id("tkt_"), "user_id": user["id"], "user_name": user.get("name"), "user_email": user["email"],
         "subject": body.subject, "category": body.category, "status": "open",
         "context": body.context or {}, "messages": [{"from": "user", "text": body.message, "at": now_iso()}],
         "created_at": now_iso(), "updated_at": now_iso()}
    await db.support_tickets.insert_one(dict(t))
    return clean(t)


@router.get("/support/tickets")
async def my_tickets(user=Depends(get_current_user)):
    return {"tickets": await db.support_tickets.find({"user_id": user["id"]}, {"_id": 0}).sort("created_at", -1).to_list(200)}


class MsgBody(BaseModel):
    text: str


@router.post("/support/tickets/{tid}/message")
async def add_message(tid: str, body: MsgBody, user=Depends(get_current_user)):
    t = await db.support_tickets.find_one({"id": tid, "user_id": user["id"]})
    if not t:
        raise HTTPException(404, "Ticket not found")
    msgs = t.get("messages", [])
    msgs.append({"from": "user", "text": body.text, "at": now_iso()})
    await db.support_tickets.update_one({"id": tid}, {"$set": {"messages": msgs, "updated_at": now_iso()}})
    return await db.support_tickets.find_one({"id": tid}, {"_id": 0})
