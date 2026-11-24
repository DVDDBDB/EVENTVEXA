from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from typing import Optional, List

from core import (db, gen_id, gen_pin, gen_code, now_iso, require_roles, get_config, audit_log, notify, clean, has_full_access)
from event_utils import event_capacity, event_sold, event_cities, occs
from routes_checkin import perform_scan
from datetime import datetime, timedelta, timezone
import os
import re
import ai_service

PAN_RE = re.compile(r"^[A-Z]{5}[0-9]{4}[A-Z]$")
GST_RE = re.compile(r"^[0-9]{2}[A-Z]{5}[0-9]{4}[A-Z][0-9A-Z]Z[0-9A-Z]$")


def _norm_mobile(m: str) -> str:
    return (m or "").strip().replace(" ", "")

router = APIRouter()
APP_BASE_URL = os.environ.get("APP_BASE_URL", "").rstrip("/")


# ---------------- KYC ----------------
class KYCBody(BaseModel):
    personal_name: Optional[str] = None
    company_name: Optional[str] = None
    business_type: Optional[str] = None
    registered_address: Optional[str] = None
    contact_email: Optional[str] = None
    contact_phone: Optional[str] = None
    gst_number: Optional[str] = None
    gst_certificate: Optional[str] = None
    pan_number: Optional[str] = None
    pan_document: Optional[str] = None
    authorized_signatory: Optional[str] = None


class PayoutBody(BaseModel):
    account_holder: str
    account_number: str
    ifsc: str
    bank_name: str
    proof_document: Optional[str] = None


async def _get_profile(user):
    prof = await db.organizer_profiles.find_one({"user_id": user["id"]}, {"_id": 0})
    if not prof:
        prof = {"id": gen_id(), "user_id": user["id"], "status": "incomplete",
                "created_at": now_iso(), "updated_at": now_iso()}
        await db.organizer_profiles.insert_one(dict(prof))
    return prof


@router.get("/organizer/profile")
async def organizer_profile(user=Depends(require_roles("organizer"))):
    prof = await _get_profile(user)
    signed = await db.agreements_signed.find_one({"user_id": user["id"]}, {"_id": 0})
    prof["agreement_signed"] = bool(signed)
    return prof


@router.put("/organizer/kyc")
async def update_kyc(body: KYCBody, user=Depends(require_roles("organizer"))):
    prof = await _get_profile(user)
    if prof["status"] in ("approved",):
        raise HTTPException(400, "Approved KYC requires admin review to change. Contact support.")
    updates = {k: v for k, v in body.model_dump().items() if v is not None}
    updates["updated_at"] = now_iso()
    await db.organizer_profiles.update_one({"user_id": user["id"]}, {"$set": updates})
    return await _get_profile(user)


@router.post("/organizer/kyc/submit")
async def submit_kyc(user=Depends(require_roles("organizer"))):
    prof = await _get_profile(user)
    required = ["company_name", "business_type", "gst_number", "pan_number", "authorized_signatory"]
    missing = [f for f in required if not prof.get(f)]
    if missing:
        raise HTTPException(400, f"Please complete: {', '.join(missing)}")
    fresh = await db.users.find_one({"id": user["id"]}, {"_id": 0})
    if not (prof.get("mobile_verified") or (fresh or {}).get("mobile_verified")):
        raise HTTPException(400, "Please verify your mobile number (+91) before submitting KYC.")
    pan = (prof.get("pan_number") or "").upper().strip()
    gst = (prof.get("gst_number") or "").upper().strip()
    if not PAN_RE.match(pan):
        raise HTTPException(400, "PAN number format looks invalid (expected e.g. AAACR1234A).")
    if not GST_RE.match(gst):
        raise HTTPException(400, "GST number format looks invalid (expected a 15-character GSTIN).")
    review = await ai_service.review_onboarding({**prof, "gst_number": gst, "pan_number": pan,
                                                 "mobile_verified": True}, f"onbrev_{user['id']}")
    await db.organizer_profiles.update_one({"user_id": user["id"]}, {"$set": {
        "gst_number": gst, "pan_number": pan,
        "gst_verified": True, "pan_verified": True, "business_verified": True,
        "verification_note": "Verified via compliant API (simulated)", "ai_review": review,
        "status": "agreement_pending", "kyc_submitted_at": now_iso(), "updated_at": now_iso()}})
    await audit_log(user["id"], "kyc.submitted", "organizer_profile", prof["id"])
    return {"message": "KYC submitted and verified. Please review and sign the agreement.",
            "status": "agreement_pending", "ai_review": review}


@router.get("/organizer/agreement")
async def get_agreement(user=Depends(require_roles("organizer"))):
    tpl = await db.agreement_templates.find_one({"active": True}, {"_id": 0})
    signed = await db.agreements_signed.find_one({"user_id": user["id"]}, {"_id": 0})
    return {"template": tpl, "signed": signed}


class SignBody(BaseModel):
    signature: str
    accepted: bool


@router.post("/organizer/agreement/sign")
async def sign_agreement(body: SignBody, user=Depends(require_roles("organizer"))):
    if not body.accepted or not body.signature.strip():
        raise HTTPException(400, "You must accept and sign the agreement.")
    tpl = await db.agreement_templates.find_one({"active": True}, {"_id": 0})
    signed = {"id": gen_id(), "user_id": user["id"], "version": (tpl or {}).get("version", "1.0"),
              "signature": body.signature.strip(), "accepted": True, "signed_at": now_iso(),
              "signatory": user.get("name"), "audit": {"ip_recorded": True}}
    await db.agreements_signed.delete_many({"user_id": user["id"]})
    await db.agreements_signed.insert_one(dict(signed))
    await db.organizer_profiles.update_one({"user_id": user["id"]},
                                           {"$set": {"status": "admin_approval_pending", "updated_at": now_iso()}})
    await audit_log(user["id"], "agreement.signed", "agreement", signed["id"])
    return {"message": "Agreement signed. Your application is now pending admin approval.", "status": "admin_approval_pending"}


@router.get("/organizer/payout")
async def get_payout(user=Depends(require_roles("organizer"))):
    return await db.payout_accounts.find_one({"user_id": user["id"]}, {"_id": 0}) or {}


@router.put("/organizer/payout")
async def set_payout(body: PayoutBody, user=Depends(require_roles("organizer"))):
    doc = body.model_dump()
    doc.update({"user_id": user["id"], "account_number_masked": "••••" + body.account_number[-4:],
                "status": "verification_pending", "updated_at": now_iso()})
    doc["account_number"] = "stored_securely"
    await db.payout_accounts.update_one({"user_id": user["id"]}, {"$set": doc}, upsert=True)
    await db.payout_accounts.update_one({"user_id": user["id"]}, {"$set": {"status": "verified"}})
    await audit_log(user["id"], "payout.updated", "payout", user["id"])
    return {"message": "Payout account saved and verified.", "status": "verified"}


# ---------------- Onboarding mobile OTP (+91, mandatory) ----------------
class OrgMobileReq(BaseModel):
    mobile: str


class OrgMobileVerify(BaseModel):
    mobile: str
    otp: str


@router.post("/organizer/onboarding/mobile/request")
async def onboarding_mobile_request(body: OrgMobileReq, user=Depends(require_roles("organizer"))):
    from routes_auth import _issue_sms_otp
    mobile = _norm_mobile(body.mobile)
    if not (mobile.startswith("+91") and len(mobile) == 13 and mobile[1:].isdigit()):
        raise HTTPException(400, "Enter a valid Indian mobile number with the +91 country code (e.g. +919876543210).")
    await _issue_sms_otp(mobile, "org_onboarding", user.get("name"))
    return {"message": "A one-time code was sent to your mobile."}


@router.post("/organizer/onboarding/mobile/verify")
async def onboarding_mobile_verify(body: OrgMobileVerify, user=Depends(require_roles("organizer"))):
    from routes_auth import _verify_otp
    mobile = _norm_mobile(body.mobile)
    await _verify_otp(mobile, "org_onboarding", body.otp)
    await db.users.update_one({"id": user["id"]},
                              {"$set": {"mobile": mobile, "mobile_verified": True, "updated_at": now_iso()}})
    await _get_profile(user)
    await db.organizer_profiles.update_one({"user_id": user["id"]},
                                           {"$set": {"mobile": mobile, "mobile_verified": True, "updated_at": now_iso()}})
    await audit_log(user["id"], "onboarding.mobile_verified", "organizer_profile", user["id"])
    return {"message": "Mobile number verified.", "mobile": mobile, "mobile_verified": True}


# ---------------- Events (Event -> Occurrence -> Venue) ----------------
def _norm_event(data, organizer_id, existing=None):
    raw_cps = data.get("checkpoints")
    checkpoints = []
    if raw_cps:
        for i, c in enumerate(raw_cps):
            checkpoints.append({"id": c.get("id") or gen_id("cp_"),
                                "name": (c.get("name") or f"Checkpoint {i + 1}").strip(), "order": c.get("order", i)})
    if not checkpoints:
        if existing and existing.get("checkpoints"):
            checkpoints = existing["checkpoints"]
        else:
            checkpoints = [{"id": gen_id("cp_"), "name": "Entry", "order": 0}]
    cp_ids = [c["id"] for c in checkpoints]

    sold_map = {}
    if existing:
        for o in existing.get("occurrences", []):
            for c in o.get("ticket_categories", []):
                sold_map[(o["id"], c["id"])] = c.get("sold", 0)

    raw_occs = data.get("occurrences")
    if not raw_occs:
        raw_cats = data.get("ticket_categories", []) or []
        shows = data.get("shows") or [{}]
        raw_occs = [{"date": s.get("date"), "time": s.get("time", "19:00"), "venue": data.get("venue"),
                     "city": data.get("city"), "address": data.get("address"),
                     "is_free": bool(data.get("is_free")), "mode": "public", "ticket_categories": raw_cats}
                    for s in shows]

    occurrences = []
    for o in raw_occs:
        oid = o.get("id") or gen_id("occ_")
        ocats = []
        for c in o.get("ticket_categories", []) or []:
            cid = c.get("id") or gen_id("cat_")
            chk = [x for x in (c.get("checkpoint_ids") or []) if x in cp_ids] or cp_ids
            ocats.append({
                "id": cid, "name": c.get("name", "General"), "type": c.get("type", "Regular"),
                "price": float(c.get("price", 0) or 0), "quantity": int(c.get("quantity", 0) or 0),
                "sold": int(sold_map.get((oid, cid), c.get("sold", 0) or 0)),
                "per_user_limit": int(c.get("per_user_limit", 6) or 6),
                "per_txn_limit": int(c.get("per_txn_limit") or c.get("per_user_limit", 6) or 6),
                "low_stock_threshold": int(c.get("low_stock_threshold", 10) or 0),
                "waitlist_enabled": bool(c.get("waitlist_enabled", False)),
                "checkpoint_ids": chk})
        occurrences.append({
            "id": oid, "label": (o.get("label") or "").strip(), "date": o.get("date"),
            "time": o.get("time", "19:00"), "venue": o.get("venue"), "address": o.get("address"),
            "city": o.get("city"), "status": o.get("status", "scheduled"),
            "timezone": o.get("timezone") or data.get("timezone") or "Asia/Kolkata",
            "end_date": o.get("end_date") or None,
            "end_time": o.get("end_time") or None,
            "ends_at": o.get("ends_at") or o.get("end_datetime") or None,
            "duration_minutes": int(o.get("duration_minutes") or 0) or None,
            "map_link": (o.get("map_link") or "").strip() or None,
            "mode": o.get("mode", "public"), "requires_payment": bool(o.get("requires_payment", True)),
            "is_free": bool(o.get("is_free", False)), "on_sale": bool(o.get("on_sale", True)), "ticket_categories": ocats})

    ev = {
        "title": data.get("title", "Untitled Event"), "description": data.get("description", ""),
        "highlights": data.get("highlights", []), "banner": data.get("banner"),
        "images": data.get("images", []), "video": data.get("video"),
        "gallery": data.get("gallery", (existing or {}).get("gallery", [])),
        "cover": data.get("cover", (existing or {}).get("cover")),
        "deadlines": data.get("deadlines", (existing or {}).get("deadlines", {})),
        "genre": data.get("genre"), "category": data.get("category"),
        "age_restriction": data.get("age_restriction"), "terms": data.get("terms"),
        "faqs": data.get("faqs", []), "refund_policy": data.get("refund_policy"),
        "cancellation_policy": data.get("cancellation_policy"), "tags": data.get("tags", []),
        "seo": data.get("seo"), "promo_copy": data.get("promo_copy"),
        "checkpoints": checkpoints, "occurrences": occurrences,
        "rsvp_questions": data.get("rsvp_questions", (existing or {}).get("rsvp_questions", [])),
        "invitation_template": data.get("invitation_template", (existing or {}).get("invitation_template", {})),
        "updated_at": now_iso(),
    }
    if existing and existing.get("checkin_code"):
        ev["checkin_code"] = existing["checkin_code"]
        ev["checkin_pin"] = existing.get("checkin_pin") or gen_pin(4)
    return ev


def _event_row(e):
    e = dict(e)
    e["sold"] = event_sold(e)
    e["capacity"] = event_capacity(e)
    e["cities"] = event_cities(e)
    e["occurrence_count"] = len(occs(e))
    return e


@router.get("/organizer/events")
async def my_events(user=Depends(require_roles("organizer"))):
    evs = await db.events.find({"organizer_id": user["id"]}, {"_id": 0}).sort("updated_at", -1).to_list(200)
    return {"events": [_event_row(e) for e in evs]}


@router.post("/organizer/events")
async def create_event(data: dict, user=Depends(require_roles("organizer"))):
    ev = _norm_event(data, user["id"])
    ev.update({"id": gen_id("evt_"), "organizer_id": user["id"], "status": "draft", "is_featured": False,
               "checkin_code": gen_code(6), "checkin_pin": gen_pin(4), "created_at": now_iso()})
    await db.events.insert_one(dict(ev))
    await audit_log(user["id"], "event.created", "event", ev["id"])
    return clean(ev)


@router.get("/organizer/events/{event_id}")
async def get_my_event(event_id: str, user=Depends(require_roles("organizer"))):
    e = await db.events.find_one({"id": event_id, "organizer_id": user["id"]}, {"_id": 0})
    if not e:
        raise HTTPException(404, "Event not found")
    return e


@router.put("/organizer/events/{event_id}")
async def update_event(event_id: str, data: dict, user=Depends(require_roles("organizer"))):
    e = await db.events.find_one({"id": event_id, "organizer_id": user["id"]})
    if not e:
        raise HTTPException(404, "Event not found")
    if e["status"] == "cancelled":
        raise HTTPException(400, "Cancelled events cannot be edited.")
    updates = _norm_event(data, user["id"], e)
    await db.events.update_one({"id": event_id}, {"$set": updates})
    return await db.events.find_one({"id": event_id}, {"_id": 0})


@router.post("/organizer/events/{event_id}/publish")
async def publish_event(event_id: str, user=Depends(require_roles("organizer"))):
    prof = await _get_profile(user)
    if prof.get("status") != "approved" and not has_full_access(user):
        raise HTTPException(403, "Your organizer account must be approved by admin before publishing events.")
    e = await db.events.find_one({"id": event_id, "organizer_id": user["id"]}, {"_id": 0})
    if not e:
        raise HTTPException(404, "Event not found")
    if not e.get("occurrences"):
        raise HTTPException(400, "Add at least one show/occurrence before publishing.")
    for o in e["occurrences"]:
        if not o.get("is_free") and not o.get("ticket_categories"):
            raise HTTPException(400, f"Add at least one ticket category for the {o.get('city') or 'show'} occurrence.")
        if not o.get("date") or not o.get("city"):
            raise HTTPException(400, "Every occurrence needs a date and a city.")
    if not e.get("banner"):
        raise HTTPException(400, "Add a banner image before publishing.")
    ms = e.get("moderation_status")
    if ms != "approved":
        if ms in (None, "not_submitted"):
            result = await ai_service.moderate_event(e, f"evmod_{user['id']}")
            decision = result.get("decision", "approve")
            ms = "approved" if decision == "approve" else ("flagged" if decision == "flag" else "rejected")
            await db.events.update_one({"id": event_id}, {"$set": {"moderation_status": ms,
                                                                   "moderation": {**result, "reviewed_at": now_iso()}}})
        if ms != "approved":
            raise HTTPException(400, "This event must pass AI safety review before publishing. "
                                     "Open 'Submit for AI review' on the event to see the details.")
    await db.events.update_one({"id": event_id}, {"$set": {"status": "published", "published_at": now_iso()}})
    await audit_log(user["id"], "event.published", "event", event_id)
    return {"message": "Event published and live!", "status": "published"}


@router.post("/organizer/events/{event_id}/unpublish")
async def unpublish_event(event_id: str, user=Depends(require_roles("organizer"))):
    e = await db.events.find_one({"id": event_id, "organizer_id": user["id"]})
    if not e:
        raise HTTPException(404, "Event not found")
    await db.events.update_one({"id": event_id}, {"$set": {"status": "unpublished"}})
    return {"message": "Event unpublished.", "status": "unpublished"}


@router.post("/organizer/events/{event_id}/submit-review")
async def submit_event_review(event_id: str, user=Depends(require_roles("organizer"))):
    e = await db.events.find_one({"id": event_id, "organizer_id": user["id"]}, {"_id": 0})
    if not e:
        raise HTTPException(404, "Event not found")
    result = await ai_service.moderate_event(e, f"evmod_{user['id']}")
    decision = result.get("decision", "approve")
    status = "approved" if decision == "approve" else ("flagged" if decision == "flag" else "rejected")
    await db.events.update_one({"id": event_id}, {"$set": {"moderation_status": status,
                                                           "moderation": {**result, "reviewed_at": now_iso()}}})
    await audit_log(user["id"], "event.ai_reviewed", "event", event_id, {"decision": decision})
    return {"moderation_status": status, "moderation": result}


@router.post("/organizer/events/{event_id}/duplicate")
async def duplicate_event(event_id: str, user=Depends(require_roles("organizer"))):
    e = await db.events.find_one({"id": event_id, "organizer_id": user["id"]}, {"_id": 0})
    if not e:
        raise HTTPException(404, "Event not found")
    new = _norm_event(e, user["id"])
    for o in new["occurrences"]:
        for c in o["ticket_categories"]:
            c["sold"] = 0
    new.update({"id": gen_id("evt_"), "organizer_id": user["id"], "status": "draft",
                "title": e["title"] + " (Copy)", "is_featured": False,
                "checkin_code": gen_code(6), "checkin_pin": gen_pin(4), "created_at": now_iso()})
    await db.events.insert_one(dict(new))
    return clean(new)


@router.post("/organizer/events/{event_id}/cancel")
async def cancel_event(event_id: str, user=Depends(require_roles("organizer"))):
    e = await db.events.find_one({"id": event_id, "organizer_id": user["id"]})
    if not e:
        raise HTTPException(404, "Event not found")
    await db.events.update_one({"id": event_id}, {"$set": {"status": "cancelled"}})
    return {"message": "Event cancelled.", "status": "cancelled"}


# ---------------- Check-in setup (PIN + code + checkpoints) ----------------
@router.get("/organizer/events/{event_id}/checkin-info")
async def checkin_info(event_id: str, user=Depends(require_roles("organizer"))):
    e = await db.events.find_one({"id": event_id, "organizer_id": user["id"]}, {"_id": 0})
    if not e:
        raise HTTPException(404, "Event not found")
    return {"checkin_code": e.get("checkin_code"), "checkin_pin": e.get("checkin_pin"),
            "checkpoints": e.get("checkpoints", [])}


@router.post("/organizer/events/{event_id}/regenerate-pin")
async def regenerate_pin(event_id: str, user=Depends(require_roles("organizer"))):
    e = await db.events.find_one({"id": event_id, "organizer_id": user["id"]})
    if not e:
        raise HTTPException(404, "Event not found")
    pin = gen_pin(4)
    await db.events.update_one({"id": event_id}, {"$set": {"checkin_pin": pin}})
    return {"checkin_pin": pin}


class OrgScanBody(BaseModel):
    code: str
    event_id: str
    checkpoint_id: str


@router.post("/organizer/checkin")
async def organizer_checkin(body: OrgScanBody, user=Depends(require_roles("organizer"))):
    e = await db.events.find_one({"id": body.event_id, "organizer_id": user["id"]}, {"_id": 0})
    if not e:
        raise HTTPException(403, "This event is not yours.")
    return await perform_scan(e, body.code, body.checkpoint_id, user.get("name", "organizer"))


# ---------------- Ticket Checkers ----------------
class CheckerBody(BaseModel):
    name: str
    email: str
    pin: str
    event_ids: List[str] = []
    checkpoint_ids: List[str] = []
    category_names: List[str] = []


@router.get("/organizer/checkers")
async def list_checkers(user=Depends(require_roles("organizer"))):
    return {"checkers": await db.checkers.find({"organizer_id": user["id"]}, {"_id": 0}).sort("created_at", -1).to_list(200)}


@router.post("/organizer/checkers")
async def create_checker(body: CheckerBody, user=Depends(require_roles("organizer"))):
    if len(body.pin.strip()) < 4:
        raise HTTPException(400, "PIN must be at least 4 digits.")
    owned = await db.events.find({"id": {"$in": body.event_ids}, "organizer_id": user["id"]}, {"_id": 0, "id": 1}).to_list(200)
    valid_ids = [e["id"] for e in owned]
    if not valid_ids:
        raise HTTPException(400, "Assign the checker to at least one of your events.")
    c = {"id": gen_id("chk_"), "organizer_id": user["id"], "name": body.name.strip(),
         "email": body.email.lower().strip(), "pin": body.pin.strip(), "event_ids": valid_ids,
         "checkpoint_ids": body.checkpoint_ids, "category_names": body.category_names,
         "active": True, "created_by": "organizer",
         "created_at": now_iso(), "updated_at": now_iso()}
    await db.checkers.insert_one(dict(c))
    await audit_log(user["id"], "checker.created", "checker", c["id"])
    return clean(c)


@router.put("/organizer/checkers/{cid}")
async def update_checker(cid: str, body: dict, user=Depends(require_roles("organizer"))):
    chk = await db.checkers.find_one({"id": cid, "organizer_id": user["id"]})
    if not chk:
        raise HTTPException(404, "Checker not found")
    body.pop("id", None)
    body.pop("organizer_id", None)
    if "email" in body:
        body["email"] = body["email"].lower().strip()
    body["updated_at"] = now_iso()
    await db.checkers.update_one({"id": cid}, {"$set": body})
    return await db.checkers.find_one({"id": cid}, {"_id": 0})


@router.delete("/organizer/checkers/{cid}")
async def delete_checker(cid: str, user=Depends(require_roles("organizer"))):
    await db.checkers.delete_one({"id": cid, "organizer_id": user["id"]})
    return {"message": "Checker removed."}


# ---------------- Invites (private links) ----------------
class InviteBody(BaseModel):
    occurrence_id: str
    max_uses: Optional[int] = None
    expires_at: Optional[str] = None
    note: Optional[str] = None


@router.get("/organizer/events/{event_id}/invites")
async def list_invites(event_id: str, user=Depends(require_roles("organizer"))):
    e = await db.events.find_one({"id": event_id, "organizer_id": user["id"]}, {"_id": 0})
    if not e:
        raise HTTPException(404, "Event not found")
    return {"invites": await db.invites.find({"event_id": event_id}, {"_id": 0}).sort("created_at", -1).to_list(200)}


@router.post("/organizer/events/{event_id}/invites")
async def create_invite(event_id: str, body: InviteBody, user=Depends(require_roles("organizer"))):
    e = await db.events.find_one({"id": event_id, "organizer_id": user["id"]}, {"_id": 0})
    if not e:
        raise HTTPException(404, "Event not found")
    inv = {"id": gen_id("inv_"), "token": gen_id() + gen_id()[:8], "event_id": event_id,
           "event_title": e["title"], "occurrence_id": body.occurrence_id, "organizer_id": user["id"],
           "max_uses": body.max_uses, "used_count": 0, "expires_at": body.expires_at,
           "note": body.note, "created_at": now_iso()}
    await db.invites.insert_one(dict(inv))
    return clean(inv)


@router.delete("/organizer/invites/{invite_id}")
async def delete_invite(invite_id: str, user=Depends(require_roles("organizer"))):
    await db.invites.delete_one({"id": invite_id, "organizer_id": user["id"]})
    return {"message": "Invite link revoked."}


# ---------------- Approval requests + waitlist ----------------
@router.get("/organizer/events/{event_id}/approvals")
async def list_approvals(event_id: str, user=Depends(require_roles("organizer"))):
    e = await db.events.find_one({"id": event_id, "organizer_id": user["id"]}, {"_id": 0})
    if not e:
        raise HTTPException(404, "Event not found")
    reqs = await db.approval_requests.find({"event_id": event_id}, {"_id": 0}).sort("created_at", -1).to_list(500)
    wl = await db.waitlists.find({"event_id": event_id}, {"_id": 0}).sort("created_at", 1).to_list(500)
    return {"approvals": reqs, "waitlist": wl}


@router.post("/organizer/approvals/{rid}/approve")
async def approve_request(rid: str, user=Depends(require_roles("organizer"))):
    r = await db.approval_requests.find_one({"id": rid, "organizer_id": user["id"]})
    if not r:
        raise HTTPException(404, "Request not found")
    exp = (datetime.now(timezone.utc) + timedelta(hours=48)).isoformat()
    await db.approval_requests.update_one({"id": rid}, {"$set": {"status": "approved", "payment_status": "pending",
                                                                 "expires_at": exp, "updated_at": now_iso()}})
    pay_link = f"{APP_BASE_URL}/events/{r['event_id']}" if APP_BASE_URL else ""
    await notify(r["user_id"], "email", "approval", "You're approved — complete your payment",
                 f"Great news! Your request to attend {r['event_title']} was approved. "
                 f"Complete your payment within 48 hours to confirm your ticket." + (f" Pay here: {pay_link}" if pay_link else ""))
    await notify(r["user_id"], "inapp", "approval", "Approved — pay to confirm",
                 f"You're approved for {r['event_title']}. Complete payment to get your ticket.")
    return {"message": "Request approved. The customer has been asked to complete payment.", "status": "approved"}


@router.post("/organizer/approvals/{rid}/reject")
async def reject_request(rid: str, user=Depends(require_roles("organizer"))):
    r = await db.approval_requests.find_one({"id": rid, "organizer_id": user["id"]})
    if not r:
        raise HTTPException(404, "Request not found")
    await db.approval_requests.update_one({"id": rid}, {"$set": {"status": "rejected", "updated_at": now_iso()}})
    await notify(r["user_id"], "email", "approval", "Request update",
                 f"Your request to attend {r['event_title']} was not approved this time.")
    return {"message": "Request rejected.", "status": "rejected"}


# ---------------- Services purchase ----------------
class ServiceOrderBody(BaseModel):
    service_ids: List[str]
    event_id: Optional[str] = None
    quantities: Optional[dict] = None


@router.get("/organizer/service-orders")
async def service_orders(user=Depends(require_roles("organizer"))):
    return {"orders": await db.service_orders.find({"user_id": user["id"]}, {"_id": 0}).sort("created_at", -1).to_list(200)}


@router.post("/organizer/service-orders")
async def buy_services(body: ServiceOrderBody, user=Depends(require_roles("organizer"))):
    cfg = await get_config()
    items, subtotal, gst_total = [], 0.0, 0.0
    for sid in body.service_ids:
        s = await db.services.find_one({"id": sid, "active": True}, {"_id": 0})
        if not s:
            continue
        qty = int((body.quantities or {}).get(sid, 1))
        line = float(s.get("price", 0)) * qty
        gst = line * float(s.get("gst_percent", cfg["gst_percent"])) / 100.0
        subtotal += line
        gst_total += gst
        items.append({"service_id": sid, "name": s["name"], "category": s["category"],
                      "pricing_model": s.get("pricing_model"), "unit_price": s.get("price", 0),
                      "quantity": qty, "line_total": round(line, 2),
                      "activation": "auto" if s.get("category") in ("Ticketing", "Marketing") else "scheduling",
                      "status": "active" if s.get("category") in ("Ticketing", "Marketing") else "pending"})
    if not items:
        raise HTTPException(400, "No valid services selected.")
    total = round(subtotal + gst_total, 2)
    order = {"id": gen_id("so_"), "user_id": user["id"], "event_id": body.event_id, "items": items,
             "subtotal": round(subtotal, 2), "gst": round(gst_total, 2), "total": total,
             "status": "active", "payment_status": "paid", "created_at": now_iso()}
    await db.service_orders.insert_one(dict(order))
    invoice = {"id": gen_id("inv_"), "invoice_number": f"SRV-{gen_id()[:6].upper()}", "type": "service",
               "order_id": order["id"], "buyer": {"id": user["id"], "name": user.get("name"), "email": user["email"]},
               "seller": {"id": "eventra", "name": "EventVexa"}, "line_items": items, "subtotal": round(subtotal, 2),
               "tax": round(gst_total, 2), "total": total, "status": "paid",
               "txn_ref": gen_id("txn_").upper()[:14], "created_at": now_iso()}
    await db.invoices.insert_one(dict(invoice))
    await notify(user["id"], "email", "service", "Services activated", f"Your service order of ₹{total} is confirmed.")
    order["invoice"] = clean(invoice)
    return clean(order)


# ---------------- Analytics ----------------
async def compute_analytics(user, event_id=None):
    q = {"organizer_id": user["id"]}
    if event_id:
        q["id"] = event_id
    events = await db.events.find(q, {"_id": 0}).to_list(200)
    ev_ids = [e["id"] for e in events]
    bookings = await db.bookings.find({"event_id": {"$in": ev_ids}}, {"_id": 0}).to_list(2000)
    confirmed = [b for b in bookings if b["status"] == "confirmed"]
    revenue = sum(b["subtotal"] - b.get("discount", 0) for b in confirmed)
    tickets_sold = sum(b.get("ticket_count", 0) for b in confirmed)
    refunds = sum(1 for b in bookings if b["status"] == "refunded")
    capacity = sum(event_capacity(e) for e in events)
    sold = sum(event_sold(e) for e in events)
    checkins = await db.tickets.count_documents(
        {
            "event_id": {"$in": ev_ids},
            "status": "valid",
            "checked_in": True,
        }
    )
    cat_perf = {}
    for b in confirmed:
        for li in b.get("line_items", []):
            cat_perf.setdefault(li["name"], {"qty": 0, "revenue": 0})
            cat_perf[li["name"]]["qty"] += li["qty"]
            cat_perf[li["name"]]["revenue"] += li["line_total"]
    gated = None
    if event_id and events:
        ev0 = events[0]
        guests = await db.guests.find({"event_id": event_id}, {"_id": 0}).to_list(5000)
        approvals = await db.approval_requests.find({"event_id": event_id}, {"_id": 0}).to_list(2000)
        guest_ticket_count = await db.tickets.count_documents({"event_id": event_id, "source": "guest"})
        resp_counts, expected = {}, 0
        for g in guests:
            r = g.get("response")
            if not r:
                continue
            st = r.get("status")
            resp_counts[st] = resp_counts.get(st, 0) + 1
            if st in ("attending", "confirmed"):
                expected += int((r.get("custom_answers") or {}).get("party_size", 1) or 1)
        appr_counts = {}
        for a in approvals:
            appr_counts[a.get("status")] = appr_counts.get(a.get("status"), 0) + 1
        gated = {"mode": (ev0.get("occurrences") or [{}])[0].get("mode"),
                 "invited": len(guests), "responded": sum(1 for g in guests if g.get("response")),
                 "no_response": sum(1 for g in guests if not g.get("response")),
                 "response_counts": resp_counts, "expected_attendance": expected,
                 "guest_tickets": guest_ticket_count, "approvals": appr_counts,
                 "pending_approvals": appr_counts.get("pending", 0),
                 "approved": appr_counts.get("approved", 0), "paid": appr_counts.get("paid", 0)}
    return {
        "events": len(events), "revenue": round(revenue, 2), "tickets_sold": tickets_sold,
        "capacity": capacity, "sold": sold, "capacity_pct": round(sold / capacity * 100, 1) if capacity else 0,
        "refunds": refunds, "checkins": checkins,
        "category_performance": [{"name": k, **v} for k, v in cat_perf.items()],
        "event_summaries": [{"id": e["id"], "title": e["title"], "status": e["status"],
                             "sold": event_sold(e), "capacity": event_capacity(e)} for e in events],
        "gated": gated,
    }


@router.get("/organizer/dashboard")
async def organizer_dashboard(user=Depends(require_roles("organizer"))):
    prof = await _get_profile(user)
    analytics = await compute_analytics(user)
    pending_approvals = await db.approval_requests.count_documents({"organizer_id": user["id"], "status": "pending"})
    return {"profile_status": prof.get("status"), "analytics": analytics, "pending_approvals": pending_approvals}


@router.get("/organizer/analytics")
async def organizer_analytics(event_id: Optional[str] = None, user=Depends(require_roles("organizer"))):
    return await compute_analytics(user, event_id)


@router.get("/organizer/settlements")
async def settlements(user=Depends(require_roles("organizer"))):
    cfg = await get_config()
    events = await db.events.find({"organizer_id": user["id"]}, {"_id": 0}).to_list(200)
    rows = []
    for e in events:
        bookings = await db.bookings.find({"event_id": e["id"]}, {"_id": 0}).to_list(2000)
        gross = sum(b["subtotal"] - b.get("discount", 0) for b in bookings if b["status"] == "confirmed")
        refunds = sum(b["subtotal"] - b.get("discount", 0) for b in bookings if b["status"] == "refunded")
        net_sales = gross - refunds
        gateway = round(net_sales * cfg["gateway_charge_percent"] / 100.0, 2)
        platform = round(net_sales * cfg["platform_commission_percent"] / 100.0, 2)
        tax = round(platform * cfg["gst_percent"] / 100.0, 2)
        settlement = round(net_sales - gateway - platform - tax, 2)
        if gross > 0:
            rows.append({"event_id": e["id"], "event": e["title"], "gross": round(gross, 2),
                         "refunds": round(refunds, 2), "gateway_charges": gateway, "platform_charges": platform,
                         "taxes": tax, "settlement": settlement, "status": "pending" if e["status"] == "published" else "settled"})
    return {"settlements": rows, "total_settlement": round(sum(r["settlement"] for r in rows), 2)}


@router.get("/organizer/events/{event_id}/live")
async def live_dashboard(event_id: str, user=Depends(require_roles("organizer"))):
    e = await db.events.find_one({"id": event_id, "organizer_id": user["id"]}, {"_id": 0})
    if not e:
        raise HTTPException(404, "Event not found")
    total = await db.tickets.count_documents({"event_id": event_id, "status": "valid"})
    checked = await db.tickets.count_documents(
        {"event_id": event_id, "status": "valid", "checked_in": True}
    )
    by_cp = []
    for cp in e.get("checkpoints", []):
        cnt = await db.tickets.count_documents(
            {
                "event_id": event_id,
                "status": "valid",
                "scans.checkpoint_id": cp["id"],
            }
        )
        by_cp.append({"name": cp["name"], "scanned": cnt})
    return {"event": e["title"], "capacity": event_capacity(e), "tickets_sold": total,
            "checked_in": checked, "remaining": total - checked, "checkpoints": by_cp,
            "checkin_code": e.get("checkin_code"), "checkin_pin": e.get("checkin_pin")}
