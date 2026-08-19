"""Smart QR checkpoint check-in for Ticket Checkers.

A checker signs in one of two ways:
  - staff: their email + PIN (organizer/admin-managed sub-account)
  - event: an event's shared check-in code + PIN (kiosk mode)

Both yield a scoped checker JWT (type="checker"). Scans validate the ticket
against a specific checkpoint, applying per-category checkpoint access rules
and blocking duplicate scans at the same checkpoint.
"""
from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from typing import Optional

from core import (db, gen_id, now_iso, get_current_checker, create_checker_token)
from event_utils import occs, find_occ

router = APIRouter()


def _extract_code(raw: str) -> str:
    code = (raw or "").strip().upper()
    if "|" in code:
        code = code.split("|")[-1]
    return code


async def perform_scan(event: dict, raw_code: str, checkpoint_id: str, scanner: str,
                       allowed_checkpoints=None, allowed_categories=None):
    """Core scan validation, shared by checker + organizer scanning."""
    code = _extract_code(raw_code)
    checkpoints = {c["id"]: c for c in event.get("checkpoints", [])}
    cp = checkpoints.get(checkpoint_id)
    if not cp:
        raise HTTPException(400, "Unknown checkpoint for this event.")
    if allowed_checkpoints and checkpoint_id not in allowed_checkpoints:
        raise HTTPException(403, f"You are not authorised to scan '{cp['name']}'.")

    ticket = await db.tickets.find_one({"code": code}, {"_id": 0})
    if not ticket:
        raise HTTPException(404, "Ticket not found. Invalid QR code.")
    if ticket["event_id"] != event["id"]:
        raise HTTPException(400, "This ticket is for a different event.")
    if ticket["status"] != "valid":
        raise HTTPException(400, f"Ticket is {ticket['status']}. Entry denied.")

    if allowed_categories and ticket.get("category") not in allowed_categories:
        permitted = [checkpoints[c]["name"] for c in (ticket.get("checkpoint_ids") or []) if c in checkpoints]
        raise HTTPException(403, detail={
            "code": "CATEGORY_NOT_AUTHORIZED",
            "message": f"WRONG CHECKPOINT / CATEGORY NOT AUTHORIZED — you cannot scan '{ticket.get('category')}' tickets here.",
            "ticket_category": ticket.get("category"),
            "permitted_access": permitted or [c["name"] for c in event.get("checkpoints", [])],
            "inclusions": ticket.get("inclusions") or []})

    allowed = ticket.get("checkpoint_ids") or []
    if allowed and checkpoint_id not in allowed:
        names = ", ".join(checkpoints[c]["name"] for c in allowed if c in checkpoints) or "no checkpoints"
        raise HTTPException(403, f"'{ticket.get('category')}' has no access to {cp['name']}. Access: {names}.")

    scans = ticket.get("scans") or []
    if any(s.get("checkpoint_id") == checkpoint_id for s in scans):
        prev = next(s for s in scans if s.get("checkpoint_id") == checkpoint_id)
        raise HTTPException(400, f"Already scanned at {cp['name']} ({prev.get('at', '')[:16].replace('T', ' ')}). Duplicate blocked.")

    scan = {"checkpoint_id": checkpoint_id, "checkpoint_name": cp["name"], "at": now_iso(), "by": scanner}
    scans.append(scan)
    updates = {"scans": scans}
    if not ticket.get("checked_in"):
        updates["checked_in"] = True
        updates["checkin_time"] = now_iso()
    await db.tickets.update_one({"id": ticket["id"]}, {"$set": updates})

    access_names = [checkpoints[c]["name"] for c in allowed if c in checkpoints] if allowed else [c["name"] for c in event.get("checkpoints", [])]
    return {
        "message": f"{cp['name']} · Access granted",
        "checkpoint": cp["name"],
        "ticket": {"category": ticket.get("category"), "event": ticket.get("event_title"),
                   "occurrence": ticket.get("occurrence_label"), "code": ticket.get("code"),
                   "holder": ticket.get("holder_name"), "access": access_names,
                   "scans": scans},
    }


# ---------------- checker login ----------------
class CheckerLogin(BaseModel):
    mode: str  # staff | event
    email: Optional[str] = None
    pin: str
    event_code: Optional[str] = None


@router.post("/checkin/login")
async def checker_login(body: CheckerLogin):
    pin = (body.pin or "").strip()
    if body.mode == "staff":
        email = (body.email or "").lower().strip()
        checker = await db.checkers.find_one({"email": email, "pin": pin, "active": True}, {"_id": 0})
        if not checker:
            raise HTTPException(401, "Invalid checker email or PIN.")
        token = create_checker_token(checker["id"], checker["name"], checker["organizer_id"],
                                     checker.get("event_ids", []), checker.get("checkpoint_ids", []))
        return {"token": token, "checker": {"name": checker["name"], "mode": "staff"}}
    # event kiosk mode
    code = (body.event_code or "").strip().upper()
    event = await db.events.find_one({"checkin_code": code}, {"_id": 0})
    if not event or event.get("checkin_pin") != pin:
        raise HTTPException(401, "Invalid event code or PIN.")
    token = create_checker_token("shared", "Gate Staff", event["organizer_id"], [event["id"]], [])
    return {"token": token, "checker": {"name": f"Gate · {event['title']}", "mode": "event"}}


@router.get("/checkin/context")
async def checker_context(checker=Depends(get_current_checker)):
    event_ids = checker.get("event_ids", [])
    events = await db.events.find({"id": {"$in": event_ids}}, {"_id": 0}).to_list(50)
    allowed_cp = checker.get("checkpoint_ids", [])
    out = []
    for e in events:
        cps = e.get("checkpoints", [])
        if allowed_cp:
            cps = [c for c in cps if c["id"] in allowed_cp]
        out.append({"id": e["id"], "title": e["title"], "banner": e.get("banner"),
                    "checkpoints": cps or e.get("checkpoints", []),
                    "occurrences": [{"id": o["id"], "label": o.get("label"), "date": o.get("date"),
                                     "city": o.get("city"), "venue": o.get("venue")} for o in occs(e)]})
    return {"name": checker.get("name"), "events": out, "checkpoint_ids": allowed_cp}


class ScanBody(BaseModel):
    code: str
    event_id: str
    checkpoint_id: str


@router.post("/checkin/scan")
async def checker_scan(body: ScanBody, checker=Depends(get_current_checker)):
    if body.event_id not in checker.get("event_ids", []):
        raise HTTPException(403, "You are not assigned to this event.")
    event = await db.events.find_one({"id": body.event_id}, {"_id": 0})
    if not event:
        raise HTTPException(404, "Event not found.")
    allowed_cp = checker.get("checkpoint_ids") or None
    allowed_cats = None
    cid = checker.get("sub") or checker.get("id")
    if cid and cid != "shared":
        cdoc = await db.checkers.find_one({"id": cid}, {"_id": 0, "category_names": 1})
        allowed_cats = (cdoc or {}).get("category_names") or None
    return await perform_scan(event, body.code, body.checkpoint_id, checker.get("name", "checker"),
                              allowed_cp, allowed_cats)


@router.get("/checkin/stats")
async def checker_stats(event_id: str, checkpoint_id: Optional[str] = None, checker=Depends(get_current_checker)):
    if event_id not in checker.get("event_ids", []):
        raise HTTPException(403, "Not assigned to this event.")
    total = await db.tickets.count_documents({"event_id": event_id, "status": "valid"})
    checked = await db.tickets.count_documents({"event_id": event_id, "checked_in": True})
    result = {"tickets_sold": total, "checked_in": checked, "remaining": total - checked}
    if checkpoint_id:
        cp_count = await db.tickets.count_documents({"event_id": event_id, "scans.checkpoint_id": checkpoint_id})
        result["checkpoint_scanned"] = cp_count
    return result
