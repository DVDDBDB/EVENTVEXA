"""Live support chat: organizer <-> AI assistant <-> human admin.
Real-time via short polling. AI answers instantly (ai_service.support_chat);
an admin can take over from the admin Live Chat inbox."""
from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from typing import Optional

from core import db, gen_id, now_iso, get_current_user, require_roles, notify
import ai_service

router = APIRouter()
admin_dep = require_roles("admin")


async def _messages(cid):
    return await db.chat_messages.find({"conversation_id": cid}, {"_id": 0}).sort("created_at", 1).to_list(2000)


async def _add(cid, sender, sender_name, text):
    await db.chat_messages.insert_one({"id": gen_id("cmsg_"), "conversation_id": cid, "sender": sender,
                                       "sender_name": sender_name, "text": text, "created_at": now_iso()})


async def _active(user):
    return await db.chat_conversations.find_one(
        {"user_id": user["id"], "status": {"$ne": "closed"}}, {"_id": 0}, sort=[("created_at", -1)])


class StartBody(BaseModel):
    subject: Optional[str] = None
    context: Optional[dict] = None


@router.post("/support/chat/start")
async def start_chat(body: StartBody, user=Depends(get_current_user)):
    conv = await _active(user)
    if not conv:
        conv = {"id": gen_id("conv_"), "user_id": user["id"], "user_name": user.get("name"),
                "user_email": user.get("email"), "role": user.get("role"), "status": "open",
                "subject": body.subject or "Support chat", "context": body.context or {},
                "has_admin": False, "needs_human": False, "unread_admin": 0, "unread_user": 0,
                "last_message": "", "last_message_at": now_iso(),
                "created_at": now_iso(), "updated_at": now_iso()}
        await db.chat_conversations.insert_one(dict(conv))
    return {"conversation": conv, "messages": await _messages(conv["id"])}


@router.get("/support/chat")
async def get_chat(user=Depends(get_current_user)):
    conv = await _active(user)
    if not conv:
        return {"conversation": None, "messages": []}
    await db.chat_conversations.update_one({"id": conv["id"]}, {"$set": {"unread_user": 0}})
    return {"conversation": conv, "messages": await _messages(conv["id"])}


class SendBody(BaseModel):
    conversation_id: str
    text: str
    use_ai: bool = True


@router.post("/support/chat/message")
async def send_chat(body: SendBody, user=Depends(get_current_user)):
    conv = await db.chat_conversations.find_one({"id": body.conversation_id, "user_id": user["id"]}, {"_id": 0})
    if not conv:
        raise HTTPException(404, "Conversation not found")
    text = (body.text or "").strip()
    if not text:
        raise HTTPException(400, "Message is empty.")
    await _add(conv["id"], "user", user.get("name"), text)
    await db.chat_conversations.update_one({"id": conv["id"]}, {
        "$set": {"last_message": text[:120], "last_message_at": now_iso(), "updated_at": now_iso()},
        "$inc": {"unread_admin": 1}})
    reply, needs_human = None, bool(conv.get("needs_human"))
    if body.use_ai and not conv.get("has_admin"):
        faqs = await db.faqs.find({"published": True}, {"_id": 0}).to_list(300)
        res = await ai_service.support_chat(text, faqs, user.get("name"), conv["id"])
        reply = res.get("reply")
        if reply:
            await _add(conv["id"], "ai", "EventVexa Assistant", reply)
        if res.get("escalate"):
            needs_human = True
            await db.chat_conversations.update_one({"id": conv["id"]}, {"$set": {"needs_human": True}})
    return {"messages": await _messages(conv["id"]), "ai_reply": reply, "needs_human": needs_human}


@router.post("/support/chat/escalate")
async def escalate_chat(user=Depends(get_current_user)):
    conv = await _active(user)
    if not conv:
        raise HTTPException(404, "No active chat.")
    await db.chat_conversations.update_one({"id": conv["id"]}, {"$set": {"needs_human": True, "updated_at": now_iso()}})
    await _add(conv["id"], "ai", "EventVexa Assistant",
               "I've flagged this chat for our support team. A team member will join shortly — you can keep typing here.")
    return {"message": "Our team has been notified.", "messages": await _messages(conv["id"])}


# ---------------- Admin inbox ----------------
@router.get("/admin/chat/conversations")
async def admin_conversations(status: Optional[str] = None, user=Depends(admin_dep)):
    q = {} if not status else {"status": status}
    convs = await db.chat_conversations.find(q, {"_id": 0}).sort("last_message_at", -1).to_list(500)
    return {"conversations": convs}


@router.get("/admin/chat/conversations/{cid}")
async def admin_conversation(cid: str, user=Depends(admin_dep)):
    conv = await db.chat_conversations.find_one({"id": cid}, {"_id": 0})
    if not conv:
        raise HTTPException(404, "Conversation not found")
    await db.chat_conversations.update_one({"id": cid}, {"$set": {"unread_admin": 0}})
    return {"conversation": conv, "messages": await _messages(cid)}


class AdminReply(BaseModel):
    text: str


@router.post("/admin/chat/conversations/{cid}/reply")
async def admin_reply(cid: str, body: AdminReply, user=Depends(admin_dep)):
    conv = await db.chat_conversations.find_one({"id": cid}, {"_id": 0})
    if not conv:
        raise HTTPException(404, "Conversation not found")
    text = (body.text or "").strip()
    if not text:
        raise HTTPException(400, "Reply is empty.")
    await _add(cid, "admin", user.get("name") or "Support team", text)
    await db.chat_conversations.update_one({"id": cid}, {
        "$set": {"has_admin": True, "needs_human": False, "last_message": text[:120],
                 "last_message_at": now_iso(), "updated_at": now_iso(), "unread_admin": 0},
        "$inc": {"unread_user": 1}})
    await notify(conv["user_id"], "in_app", "support", "Support replied to your chat", text[:140])
    return {"messages": await _messages(cid)}


@router.post("/admin/chat/conversations/{cid}/close")
async def admin_close(cid: str, user=Depends(admin_dep)):
    r = await db.chat_conversations.update_one({"id": cid}, {"$set": {"status": "closed", "updated_at": now_iso()}})
    if r.matched_count == 0:
        raise HTTPException(404, "Conversation not found")
    return {"message": "Conversation closed."}
