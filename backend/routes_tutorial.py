"""Organizer 'How to Use the Platform' tutorial.
Admin-managed content (CMS), AI-generated explanations/script/voiceover,
optional OpenAI-TTS narration audio. Reuses object storage + ai_service. No duplicate modules."""
import os
import re
import uuid
import asyncio
import logging

from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import Response
from pydantic import BaseModel
from typing import Optional, List

from core import db, now_iso, require_roles, get_current_user
import ai_service
import media_storage

logger = logging.getLogger("eventra.tutorial")
router = APIRouter()
admin_dep = require_roles("admin")

_IMG = {
    "hero": "https://static.prod-images.emergentagent.com/jobs/e0b902b5-7ca3-4da8-bf45-c8854e42910d/images/4612867599e829c7b7b7afa92c100967c97bf5bf6f74a22520d48b9328b859fe.jpeg",
    "create": "https://static.prod-images.emergentagent.com/jobs/e0b902b5-7ca3-4da8-bf45-c8854e42910d/images/3d06da279546b83fc5252b0b51a1cf7028c580157665aaeec4f51677f94a6fa3.jpeg",
    "ticket": "https://static.prod-images.emergentagent.com/jobs/e0b902b5-7ca3-4da8-bf45-c8854e42910d/images/e2bce308426d560b3d02130daf932f00a51e28d501155962963ea6471940e638.jpeg",
    "msg": "https://static.prod-images.emergentagent.com/jobs/e0b902b5-7ca3-4da8-bf45-c8854e42910d/images/ed98a5cf707e133e840e6c3c194929e5b8c9b7ad703abcfde8add45b904fc6fd.jpeg",
}

DEFAULT_STEPS = [
    {"id": "signup", "title": "Sign up & verify your mobile", "icon": "UserPlus", "image": _IMG["hero"],
     "body": "Create your organizer account and verify your phone number with an OTP. This secures your account and lets us send ticket and RSVP updates to the right place.",
     "tips": ["Use a number you check often — OTPs and alerts arrive here.", "Already a customer? Switch via 'Become an organizer'."]},
    {"id": "onboarding", "title": "Organizer onboarding & KYC", "icon": "IdentificationCard", "image": _IMG["hero"],
     "body": "Complete your organizer profile and KYC so payouts and settlements can be enabled. Add your business name, contact and address.",
     "tips": ["Keep your business details consistent with your bank account.", "You can save and resume onboarding any time."]},
    {"id": "pan_gst", "title": "PAN & GST verification", "icon": "FileText", "image": _IMG["hero"],
     "body": "Add your PAN (mandatory) and GST (if applicable). Verified tax details keep invoices compliant and unlock higher payout limits.",
     "tips": ["GST is optional for small organizers but recommended.", "Double-check the PAN name matches your profile."]},
    {"id": "esign", "title": "Agreement & e-sign", "icon": "PenNib", "image": _IMG["hero"],
     "body": "Review the organizer agreement and e-sign it. This is a one-time step that activates your account for publishing paid events.",
     "tips": ["Read the commission and payout terms before signing.", "A signed copy stays available in KYC & Onboarding."]},
    {"id": "create_event", "title": "Create your first event", "icon": "PlusCircle", "image": _IMG["create"],
     "body": "Use Create Event to add a title, description, cover image, genre, date/time and venue. AI can help polish your cover and gallery.",
     "tips": ["A clear cover image boosts conversions — try one-tap AI crop.", "Add a map link so attendees find the venue easily."]},
    {"id": "event_types", "title": "Choose the event type", "icon": "Faders", "image": _IMG["create"],
     "body": "Pick the right mode: Public (open ticket sales), Private, RSVP, Invite-only, or Approval (you approve each request). Each mode changes how people join.",
     "tips": ["Public events sell tickets to anyone with the link.", "Approval mode is great for exclusive or vetted guest lists."]},
    {"id": "multi", "title": "Multi-date & multi-city events", "icon": "MapPinLine", "image": _IMG["create"],
     "body": "Add multiple occurrences across dates and cities in one event. Each occurrence can have its own venue, timing and capacity.",
     "tips": ["Reuse ticket categories across occurrences to save time.", "Set per-occurrence deadlines for cut-offs."]},
    {"id": "tickets", "title": "Ticket categories & pricing", "icon": "Ticket", "image": _IMG["ticket"],
     "body": "Create ticket tiers (e.g. General, VIP) with price, quantity and inclusions. Set booking deadlines and per-order limits.",
     "tips": ["Name tiers clearly so buyers know the difference.", "Limited VIP counts create healthy urgency."]},
    {"id": "coupons", "title": "Coupons & discounts", "icon": "Tag", "image": _IMG["ticket"],
     "body": "Create percentage or flat-value coupons with usage caps and expiry. Share codes to reward early birds and partners.",
     "tips": ["Set an expiry to drive early sales.", "Track redemptions in Analytics."]},
    {"id": "attendees", "title": "Attendees & Invitees (Guests & RSVP)", "icon": "UsersThree", "image": _IMG["msg"],
     "body": "Manage everyone in Guests & RSVP. Toggle between Private (invitees) and Public Events (ticket buyers). Filter, search, export and view each person's details.",
     "tips": ["Use filters to segment by category or check-in status.", "Export to CSV/Excel/PDF for on-ground teams."]},
    {"id": "messaging", "title": "WhatsApp / SMS / Email messaging", "icon": "ChatCircleText", "image": _IMG["msg"],
     "body": "Notify attendees from inside a Public Event: pick a template (cancellation, reschedule, venue change, custom), let AI review it, then send to one, selected, all or a category. WhatsApp/SMS are charged from your Services Wallet.",
     "tips": ["Reschedule templates auto-fill old and new date/time/venue.", "Every edited message passes AI Policy Review before sending."]},
    {"id": "wallet", "title": "Services Wallet & recharge", "icon": "Wallet", "image": _IMG["msg"],
     "body": "Your Services Wallet pays for paid WhatsApp/SMS messages and premium services. Recharge from the header wallet chip or the Wallet page.",
     "tips": ["The header chip turns amber when your balance is low.", "Enable auto top-up so campaigns never stall."]},
    {"id": "qr", "title": "QR tickets & check-in checkpoints", "icon": "QrCode", "image": _IMG["ticket"],
     "body": "Every ticket gets a secure QR. Add checkpoints and checkers with category permissions, then scan at the gate for fast, fraud-proof entry.",
     "tips": ["Give checkers only the categories they should scan.", "Test a scan before doors open."]},
    {"id": "package", "title": "AI Event Package Builder", "icon": "Sparkle", "image": _IMG["create"],
     "body": "Describe your event and let AI suggest a complete package — ticket tiers, pricing, promo ideas and messaging — that you can accept and tweak.",
     "tips": ["Great for first-time organizers who want a head start.", "You can edit everything AI proposes."]},
    {"id": "payments", "title": "Payments & invoices", "icon": "Receipt", "image": _IMG["ticket"],
     "body": "Buyers pay securely online. You get itemised invoices, and eligible revenue is auto-settled to your payout account after the hold period.",
     "tips": ["Auto-settlement queues payouts on the due date automatically.", "Download invoices any time for accounting."]},
    {"id": "analytics", "title": "Analytics & insights", "icon": "ChartBar", "image": _IMG["msg"],
     "body": "Track bookings, revenue, check-ins, category performance and messages sent. Ask AI plain-language questions about your attendees.",
     "tips": ["Ask AI: 'Show VIP attendees who haven't checked in'.", "Watch category revenue to plan your next tier."]},
    {"id": "changes", "title": "Event changes & cancellation", "icon": "ArrowsClockwise", "image": _IMG["msg"],
     "body": "Reschedule, change venue or cancel from the event, then notify everyone in one click with an approved message that includes refund or new-schedule details.",
     "tips": ["Send a reschedule notice the moment plans change.", "Cancellation messages can include your refund policy."]},
    {"id": "support", "title": "Help & Support", "icon": "Lifebuoy", "image": _IMG["hero"],
     "body": "Stuck? Open Live Support Chat any time — AI answers instantly and a human can join. You can also reach us from Help & Support.",
     "tips": ["The chat bubble is always in the bottom-right.", "Ask AI for help specific to the screen you're on."]},
]

DEFAULT_VIDEO = {
    "url": "", "provider": "upload", "poster": _IMG["hero"],
    "chapters": [
        {"title": "Getting started & KYC", "voiceover": "", "audio_url": ""},
        {"title": "Creating your first event", "voiceover": "", "audio_url": ""},
        {"title": "Ticketing, coupons & the wallet", "voiceover": "", "audio_url": ""},
        {"title": "Messaging attendees", "voiceover": "", "audio_url": ""},
        {"title": "QR check-in & analytics", "voiceover": "", "audio_url": ""},
    ],
}


async def _get_or_seed():
    doc = await db.tutorials.find_one({"key": "organizer"}, {"_id": 0})
    if not doc:
        doc = {"key": "organizer", "title": "How to Use EventVexa",
               "subtitle": "Your complete organizer walkthrough — from sign-up to sold-out.",
               "steps": DEFAULT_STEPS, "video": DEFAULT_VIDEO, "updated_at": now_iso()}
        await db.tutorials.insert_one(dict(doc))
    return doc


@router.get("/tutorial")
async def get_tutorial(user=Depends(get_current_user)):
    return await _get_or_seed()


class TutorialDoc(BaseModel):
    title: Optional[str] = None
    subtitle: Optional[str] = None
    steps: Optional[List[dict]] = None
    video: Optional[dict] = None


@router.put("/admin/tutorial")
async def update_tutorial(body: TutorialDoc, user=Depends(admin_dep)):
    await _get_or_seed()
    upd = {k: v for k, v in body.dict().items() if v is not None}
    upd["updated_at"] = now_iso()
    await db.tutorials.update_one({"key": "organizer"}, {"$set": upd})
    return await db.tutorials.find_one({"key": "organizer"}, {"_id": 0})


class AIGen(BaseModel):
    scope: str = "all"


@router.post("/admin/tutorial/ai-generate")
async def ai_generate(body: AIGen, user=Depends(admin_dep)):
    doc = await _get_or_seed()
    titles = [s.get("title") for s in doc.get("steps", [])]
    return await ai_service.tutorial_content(titles, {"platform": "EventVexa"}, f"tut_{user['id']}")


def _clean_tts(text: str) -> str:
    text = re.sub(r"https?://\S+", "", text or "")
    text = re.sub(r"[*_#>~|`]", "", text)
    return re.sub(r"\s+", " ", text).strip()


class TTSBody(BaseModel):
    text: str
    voice: str = "nova"
    model: str = "tts-1"
    chapter_index: Optional[int] = None


@router.post("/admin/tutorial/tts")
async def tutorial_tts(body: TTSBody, user=Depends(admin_dep)):
    text = _clean_tts(body.text)
    if not text:
        raise HTTPException(400, "Nothing to narrate.")
    try:
        from emergentintegrations.llm.openai import OpenAITextToSpeech
        tts = OpenAITextToSpeech(api_key=os.environ.get("EMERGENT_LLM_KEY"))
        audio = await tts.generate_speech(text=text[:4000], model=body.model, voice=body.voice)
    except Exception as e:
        logger.error(f"tts failed: {e}")
        raise HTTPException(502, "Could not generate narration audio.")
    aid = uuid.uuid4().hex
    path = f"{media_storage.APP_NAME}/tutorial/{aid}.mp3"
    try:
        await asyncio.to_thread(media_storage.put_object, path, audio, "audio/mpeg")
    except Exception as e:
        logger.error(f"tts upload failed: {e}")
        raise HTTPException(502, "Could not store narration audio.")
    await db.tutorial_audio.insert_one({"id": aid, "path": path, "created_at": now_iso()})
    url = f"/api/tutorial/audio/{aid}.mp3"
    if body.chapter_index is not None:
        doc = await _get_or_seed()
        chapters = (doc.get("video") or {}).get("chapters") or []
        if 0 <= body.chapter_index < len(chapters):
            chapters[body.chapter_index]["audio_url"] = url
            chapters[body.chapter_index]["voiceover"] = body.text
            await db.tutorials.update_one({"key": "organizer"},
                                          {"$set": {"video.chapters": chapters, "updated_at": now_iso()}})
    return {"audio_url": url}


@router.get("/tutorial/audio/{aid}.mp3")
async def tutorial_audio(aid: str):
    rec = await db.tutorial_audio.find_one({"id": aid}, {"_id": 0})
    if not rec:
        raise HTTPException(404, "Audio not found")
    try:
        data, _ = await asyncio.to_thread(media_storage.get_object, rec["path"])
    except Exception:
        raise HTTPException(404, "Audio not available")
    return Response(content=data, media_type="audio/mpeg", headers={"Cache-Control": "public, max-age=31536000"})


class HelpBody(BaseModel):
    screen: str
    question: Optional[str] = None


@router.post("/help/contextual")
async def help_contextual(body: HelpBody, user=Depends(get_current_user)):
    return await ai_service.contextual_help(body.screen, body.question, f"help_{user['id']}")
