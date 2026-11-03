from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from typing import Optional, Any

from core import db, gen_id, now_iso, get_current_user, require_roles, get_config, clean
import ai_service
from event_utils import (
    event_availability,
    event_card,
    event_capacity,
    event_sold,
    event_dates,
    is_customer_discoverable,
    public_occs,
)
from routes_organizer import _norm_event, compute_analytics

router = APIRouter()


class FindBody(BaseModel):
    query: str
    city: Optional[str] = None


@router.post("/ai/customer/find")
async def ai_find(body: FindBody, user=Depends(get_current_user)):
    events = await db.events.find({"status": "published"}, {"_id": 0}).to_list(300)
    events = [
        e
        for e in events
        if public_occs(e)
        and event_availability(e) == "active"
        and is_customer_discoverable(e)
    ]
    if body.city and body.city.lower() != "all":
        events = [e for e in events if body.city in [o.get("city") for o in public_occs(e)]]
    if not events:
        return {"reply": "There are no published events in this city yet. Try another city.", "events": []}
    result = await ai_service.find_events(body.query, body.city or "your city", events, f"find_{user['id']}")
    id_set = result.get("event_ids", [])
    ev_map = {e["id"]: e for e in events}
    ordered = [ev_map[i] for i in id_set if i in ev_map]
    cards = [event_card(e) for e in ordered]
    return {"reply": result.get("reply", "Here are some events for you."), "events": cards,
            "filters": result.get("filters", {})}


class EventDraftBody(BaseModel):
    prompt: str


@router.post("/ai/organizer/event-draft")
async def ai_event_draft(body: EventDraftBody, user=Depends(require_roles("organizer"))):
    genres = [g["name"] for g in await db.genres.find({"enabled": True}, {"_id": 0}).to_list(100)]
    cities = [c["name"] for c in await db.cities.find({"enabled": True}, {"_id": 0}).to_list(200)]
    draft = await ai_service.create_event_draft(body.prompt, genres, cities, f"draft_{user['id']}")
    if draft.get("suggested_date"):
        draft["shows"] = [{"date": draft["suggested_date"], "time": "19:00"}]
    ev = _norm_event(draft, user["id"])
    from core import gen_code, gen_pin
    ev.update({"id": gen_id("evt_"), "organizer_id": user["id"], "status": "draft", "is_featured": False,
               "checkin_code": gen_code(6), "checkin_pin": gen_pin(4), "created_at": now_iso(), "ai_generated": True})
    await db.events.insert_one(dict(ev))
    return {"event": clean(ev), "missing_fields": draft.get("missing_fields", []),
            "message": "AI generated a draft event. Review, edit and publish when ready."}


# ---------------- Package builder ----------------
class PackageStart(BaseModel):
    prompt: Optional[str] = None
    event_id: Optional[str] = None


class PackageAnswer(BaseModel):
    session_id: str
    question_id: str
    answer: Any


class PackageHelp(BaseModel):
    session_id: str
    question_id: str
    kind: str


class PackageRefine(BaseModel):
    session_id: str
    command: str


class PackagePurchase(BaseModel):
    session_id: str
    tier: str


async def _event_context(user, event_id):
    if not event_id:
        return {}
    e = await db.events.find_one({"id": event_id, "organizer_id": user["id"]}, {"_id": 0})
    if not e:
        return {}
    dates = event_dates(e)
    return {"title": e["title"], "city": ", ".join({o.get("city") for o in e.get("occurrences", []) if o.get("city")}),
            "genre": e.get("genre"), "capacity": event_capacity(e), "sold": event_sold(e),
            "date": dates[0] if dates else None}


@router.post("/ai/package/start")
async def package_start(body: PackageStart, user=Depends(require_roles("organizer"))):
    services = await db.services.find({"active": True}, {"_id": 0}).to_list(200)
    context = await _event_context(user, body.event_id)
    if body.prompt:
        context["prompt"] = body.prompt
    plan = await ai_service.build_package_questions(context, services, f"pkg_{user['id']}")
    session = {"id": gen_id("ai_"), "user_id": user["id"], "type": "package", "event_id": body.event_id,
               "context": context, "questions": plan["questions"], "answers": {}, "index": 0,
               "intro": plan.get("intro"), "packages": None, "created_at": now_iso(), "updated_at": now_iso()}
    await db.ai_sessions.insert_one(dict(session))
    total = len(session["questions"])
    return {"session_id": session["id"], "intro": session["intro"], "question": session["questions"][0],
            "progress": {"current": 1, "total": total, "remaining": total - 1}}


@router.get("/ai/package/session/{sid}")
async def package_session(sid: str, user=Depends(require_roles("organizer"))):
    s = await db.ai_sessions.find_one({"id": sid, "user_id": user["id"]}, {"_id": 0})
    if not s:
        raise HTTPException(404, "Session not found")
    total = len(s["questions"])
    idx = s["index"]
    resume_q = s["questions"][idx] if idx < total else None
    return {"session_id": sid, "intro": s.get("intro"), "question": resume_q, "answers": s["answers"],
            "packages": s.get("packages"),
            "progress": {"current": min(idx + 1, total), "total": total, "remaining": max(0, total - idx)}}


@router.post("/ai/package/answer")
async def package_answer(body: PackageAnswer, user=Depends(require_roles("organizer"))):
    s = await db.ai_sessions.find_one({"id": body.session_id, "user_id": user["id"]})
    if not s:
        raise HTTPException(404, "Session not found")
    answers = s["answers"]
    answers[body.question_id] = body.answer
    idx = s["index"] + 1
    total = len(s["questions"])
    await db.ai_sessions.update_one({"id": body.session_id}, {"$set": {"answers": answers, "index": idx, "updated_at": now_iso()}})
    if idx < total:
        return {"question": s["questions"][idx], "done": False,
                "progress": {"current": idx + 1, "total": total, "remaining": total - idx - 1}}
    services = await db.services.find({"active": True}, {"_id": 0}).to_list(200)
    result = await ai_service.build_packages(s["context"], answers, services, f"pkg_{user['id']}")
    await db.ai_sessions.update_one({"id": body.session_id}, {"$set": {"packages": result["packages"]}})
    return {"done": True, "packages": result["packages"], "progress": {"current": total, "total": total, "remaining": 0}}


@router.post("/ai/package/help")
async def package_help(body: PackageHelp, user=Depends(require_roles("organizer"))):
    s = await db.ai_sessions.find_one({"id": body.session_id, "user_id": user["id"]}, {"_id": 0})
    if not s:
        raise HTTPException(404, "Session not found")
    q = next((x for x in s["questions"] if x["id"] == body.question_id), None)
    if not q:
        raise HTTPException(404, "Question not found")
    text = await ai_service.question_help(q, s["context"], "explain" if body.kind == "explain" else "recommend",
                                          f"pkg_{user['id']}")
    return {"help": text, "recommended": q.get("recommended")}


@router.post("/ai/package/refine")
async def package_refine(body: PackageRefine, user=Depends(require_roles("organizer"))):
    s = await db.ai_sessions.find_one({"id": body.session_id, "user_id": user["id"]})
    if not s:
        raise HTTPException(404, "Session not found")
    services = await db.services.find({"active": True}, {"_id": 0}).to_list(200)
    answers = dict(s["answers"])
    answers["_refine"] = body.command
    result = await ai_service.build_packages(s["context"], answers, services, f"pkg_{user['id']}")
    await db.ai_sessions.update_one({"id": body.session_id}, {"$set": {"packages": result["packages"]}})
    return {"packages": result["packages"]}


@router.post("/ai/package/purchase")
async def package_purchase(body: PackagePurchase, user=Depends(require_roles("organizer"))):
    s = await db.ai_sessions.find_one({"id": body.session_id, "user_id": user["id"]}, {"_id": 0})
    if not s or not s.get("packages"):
        raise HTTPException(400, "No package to purchase.")
    pkg = next((p for p in s["packages"] if p["tier"].lower() == body.tier.lower()), None)
    if not pkg:
        raise HTTPException(404, "Package tier not found")
    from routes_organizer import buy_services, ServiceOrderBody
    ids, qty = [], {}
    for it in pkg["items"]:
        ids.append(it["service_id"])
        qty[it["service_id"]] = it.get("quantity", 1)
    order = await buy_services(ServiceOrderBody(service_ids=ids, event_id=s.get("event_id"), quantities=qty), user)
    return {"message": f"{pkg['tier']} package purchased and activated.", "order": order}


# ---------------- Copilot ----------------
class CopilotBody(BaseModel):
    message: str
    event_id: Optional[str] = None


@router.post("/ai/copilot")
async def copilot(body: CopilotBody, user=Depends(require_roles("organizer"))):
    analytics = await compute_analytics(user, body.event_id)
    services = await db.services.find({"active": True}, {"_id": 0}).to_list(200)
    reply = await ai_service.copilot(body.message, analytics, services, f"copilot_{user['id']}")
    return {"reply": reply, "analytics": analytics}


# ---------------- AI Support chatbot ----------------
class SupportChat(BaseModel):
    message: str
    session_id: Optional[str] = None


@router.post("/ai/support/chat")
async def support_chat(body: SupportChat, user=Depends(get_current_user)):
    aud = "organizer" if user["role"] == "organizer" else "customer"
    faqs = await db.faqs.find({"published": True}, {"_id": 0}).to_list(300)
    faqs = [f for f in faqs if f.get("audience") in (aud, "all")]
    sid = body.session_id or gen_id("sup_")
    result = await ai_service.support_chat(body.message, faqs, user.get("name"), sid)
    return {"reply": result.get("reply"), "escalate": result.get("escalate", False), "session_id": sid}


class Escalate(BaseModel):
    subject: str
    message: str
    session_id: Optional[str] = None


@router.post("/ai/support/escalate")
async def escalate(body: Escalate, user=Depends(get_current_user)):
    t = {"id": gen_id("tkt_"), "user_id": user["id"], "user_name": user.get("name"), "user_email": user["email"],
         "subject": body.subject or "Support request from AI assistant", "category": "AI Assistant", "status": "open",
         "context": {"source": "ai_chatbot", "session_id": body.session_id},
         "messages": [{"from": "user", "text": body.message, "at": now_iso()}],
         "created_at": now_iso(), "updated_at": now_iso()}
    await db.support_tickets.insert_one(dict(t))
    return {"message": "Our support team has your request and will reply shortly.", "ticket": clean(t)}


# ---------------- AI organizer natural-language command ----------------
class OrgCommand(BaseModel):
    command: str


@router.post("/ai/organizer/command")
async def ai_organizer_command(body: OrgCommand, user=Depends(require_roles("organizer"))):
    genres = [g["name"] for g in await db.genres.find({"enabled": True}, {"_id": 0}).to_list(100)]
    cities = [c["name"] for c in await db.cities.find({"enabled": True}, {"_id": 0}).to_list(200)]
    result = await ai_service.organizer_command(body.command, genres, cities, f"cmd_{user['id']}")
    if result.get("action") == "create_event" and result.get("event"):
        ev = _norm_event(result["event"], user["id"])
        from core import gen_code, gen_pin
        ev.update({"id": gen_id("evt_"), "organizer_id": user["id"], "status": "draft", "is_featured": False,
                   "checkin_code": gen_code(6), "checkin_pin": gen_pin(4), "created_at": now_iso(), "ai_generated": True})
        await db.events.insert_one(dict(ev))
        return {"action": "create_event", "event": clean(ev), "note": result.get("note"),
                "message": "AI created a draft event. Review and publish when ready."}
    return {"action": "unknown", "note": result.get("note", "Could not understand the command.")}
