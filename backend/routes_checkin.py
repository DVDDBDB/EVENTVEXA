"""Smart QR checkpoint check-in for Ticket Checkers.

A checker signs in one of two ways:
  - staff: their email + PIN (organizer/admin-managed sub-account)
  - event: an event's shared check-in code + PIN (kiosk mode)

Both yield a scoped checker JWT (type="checker"). Scans validate the ticket
against a specific checkpoint, applying per-category checkpoint access rules
and treating duplicate scans as safe, already-completed check-ins.
"""
from fastapi import APIRouter, Depends, HTTPException
from pymongo import ReturnDocument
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


def _scan_response(ticket, checkpoint, access_names, status, message):
    return {
        "success": True,
        "status": status,
        "message": message,
        "checkpoint": checkpoint["name"],
        "ticket": {
            "category": ticket.get("category"),
            "event": ticket.get("event_title"),
            "occurrence": ticket.get("occurrence_label"),
            "code": ticket.get("code"),
            "holder": ticket.get("holder_name"),
            "access": access_names,
            "scans": ticket.get("scans") or [],
            "checked_in": bool(ticket.get("checked_in")),
        },
    }


async def _current_checker_scope(checker):
    checker_id = checker.get("sub") or checker.get("id")
    if not checker_id or checker_id == "shared":
        return {
            "event_ids": checker.get("event_ids", []),
            "checkpoint_ids": checker.get("checkpoint_ids", []),
            "category_names": [],
        }
    staff = await db.checkers.find_one({"id": checker_id, "active": True}, {"_id": 0})
    if not staff:
        raise HTTPException(403, "Checker access is no longer active.")
    return staff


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
    if ticket.get("event_id") != event["id"]:
        raise HTTPException(400, "This ticket is for a different event.")
    if not find_occ(event, ticket.get("occurrence_id")):
        raise HTTPException(400, "This ticket is for a different show.")
    if ticket.get("status") != "valid":
        raise HTTPException(400, f"Ticket is {ticket.get('status', 'invalid')}. Entry denied.")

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

    scan = {"checkpoint_id": checkpoint_id, "checkpoint_name": cp["name"], "at": now_iso(), "by": scanner}
    access_names = [
        checkpoints[checkpoint]["name"]
        for checkpoint in allowed
        if checkpoint in checkpoints
    ] if allowed else [checkpoint["name"] for checkpoint in event.get("checkpoints", [])]
    checked_ticket = await db.tickets.find_one_and_update(
        {
            "id": ticket["id"],
            "status": "valid",
            "checked_in": {"$ne": True},
        },
        {
            "$set": {
                "checked_in": True,
                "checkin_time": scan["at"],
            },
            "$push": {"scans": scan},
        },
        projection={"_id": 0},
        return_document=ReturnDocument.AFTER,
    )
    if checked_ticket:
        return _scan_response(
            checked_ticket,
            cp,
            access_names,
            "checked_in",
            "Ticket checked in successfully.",
        )

    latest_ticket = await db.tickets.find_one({"id": ticket["id"]}, {"_id": 0})
    if latest_ticket and latest_ticket.get("status") == "valid" and latest_ticket.get("checked_in"):
        return _scan_response(
            latest_ticket,
            cp,
            access_names,
            "already_checked_in",
            "This ticket has already been checked in.",
        )
    if latest_ticket and latest_ticket.get("status") != "valid":
        raise HTTPException(400, f"Ticket is {latest_ticket['status']}. Entry denied.")
    raise HTTPException(409, "Ticket check-in could not be completed. Please scan again.")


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
    event = await db.events.find_one(
        {"checkin_code": code, "status": "published"},
        {"_id": 0},
    )
    if not event or event.get("checkin_pin") != pin:
        raise HTTPException(401, "Invalid event code or PIN.")
    token = create_checker_token("shared", "Gate Staff", event["organizer_id"], [event["id"]], [])
    return {"token": token, "checker": {"name": f"Gate · {event['title']}", "mode": "event"}}


@router.get("/checkin/context")
async def checker_context(checker=Depends(get_current_checker)):
    scope = await _current_checker_scope(checker)
    event_ids = scope.get("event_ids", [])
    events = await db.events.find(
        {"id": {"$in": event_ids}, "status": "published"},
        {"_id": 0},
    ).to_list(50)
    allowed_cp = scope.get("checkpoint_ids", [])
    out = []
    for e in events:
        cps = e.get("checkpoints", [])
        if allowed_cp:
            cps = [c for c in cps if c["id"] in allowed_cp]
        out.append({"id": e["id"], "title": e["title"], "banner": e.get("banner"),
                    "checkpoints": cps,
                    "occurrences": [{"id": o["id"], "label": o.get("label"), "date": o.get("date"),
                                     "city": o.get("city"), "venue": o.get("venue")} for o in occs(e)]})
    return {"name": checker.get("name"), "events": out, "checkpoint_ids": allowed_cp}


class ScanBody(BaseModel):
    code: str
    event_id: str
    checkpoint_id: str


@router.post("/checkin/scan")
async def checker_scan(body: ScanBody, checker=Depends(get_current_checker)):
    scope = await _current_checker_scope(checker)
    if body.event_id not in scope.get("event_ids", []):
        raise HTTPException(403, "You are not assigned to this event.")
    event = await db.events.find_one(
        {"id": body.event_id, "status": "published"},
        {"_id": 0},
    )
    if not event:
        raise HTTPException(404, "Event not found.")
    allowed_cp = scope.get("checkpoint_ids") or None
    allowed_cats = scope.get("category_names") or None
    return await perform_scan(event, body.code, body.checkpoint_id, checker.get("name", "checker"),
                              allowed_cp, allowed_cats)


@router.get("/checkin/stats")
async def checker_stats(event_id: str, checkpoint_id: Optional[str] = None, checker=Depends(get_current_checker)):
    scope = await _current_checker_scope(checker)
    if event_id not in scope.get("event_ids", []):
        raise HTTPException(403, "Not assigned to this event.")
    event = await db.events.find_one(
        {"id": event_id, "status": "published"},
        {"_id": 0, "id": 1},
    )
    if not event:
        raise HTTPException(404, "Event not found.")
    allowed_cp = scope.get("checkpoint_ids") or []
    if checkpoint_id and allowed_cp and checkpoint_id not in allowed_cp:
        raise HTTPException(403, "You are not assigned to this checkpoint.")
    total = await db.tickets.count_documents({"event_id": event_id, "status": "valid"})
    checked = await db.tickets.count_documents(
        {"event_id": event_id, "status": "valid", "checked_in": True}
    )
    result = {"tickets_sold": total, "checked_in": checked, "remaining": total - checked}
    if checkpoint_id:
        cp_count = await db.tickets.count_documents(
            {
                "event_id": event_id,
                "status": "valid",
                "scans.checkpoint_id": checkpoint_id,
            }
        )
        result["checkpoint_scanned"] = cp_count
    return result
