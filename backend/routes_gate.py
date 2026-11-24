"""Authorized gate operations built on the shared checker and ticket scan logic."""
from typing import List, Optional

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field

from core import audit_log, db, gen_id, get_current_checker, now_iso, require_roles, has_full_access
from routes_checkin import perform_scan


router = APIRouter()


@router.get("/gate")
@router.get("/gate/")
async def gate_root():
    return {
        "status": "ok",
        "service": "EventVexa gate API",
        "routes": [
            "staff",
            "scan/qr",
            "scan/manual",
            "activity",
            "camera/test",
        ],
    }


async def _managed_event(event_id, user):
    event = await db.events.find_one({"id": event_id}, {"_id": 0})
    if not event:
        raise HTTPException(404, "Event not found.")
    if user.get("role") != "admin" and not has_full_access(user) and event.get("organizer_id") != user.get("id"):
        raise HTTPException(404, "Event not found.")
    return event


async def _checker_event(event_id, checker):
    checker_id = checker.get("sub") or checker.get("id")
    event_ids = checker.get("event_ids", [])
    if checker_id and checker_id != "shared":
        staff = await _active_gate_staff(checker)
        event_ids = staff.get("event_ids", [])
    if event_id not in event_ids:
        raise HTTPException(403, "You are not assigned to this event.")
    event = await db.events.find_one(
        {"id": event_id, "status": "published"},
        {"_id": 0},
    )
    if not event:
        raise HTTPException(404, "Event not found.")
    return event


async def _active_gate_staff(checker):
    checker_id = checker.get("sub") or checker.get("id")
    if not checker_id or checker_id == "shared":
        raise HTTPException(403, "A gate staff session is required.")
    staff = await db.checkers.find_one({"id": checker_id, "active": True}, {"_id": 0})
    if not staff:
        raise HTTPException(403, "Gate staff access is no longer active.")
    return staff


async def _checker_scan(event, code, checkpoint_id, checker):
    allowed_checkpoints = checker.get("checkpoint_ids") or None
    allowed_categories = None
    checker_id = checker.get("sub") or checker.get("id")
    if checker_id and checker_id != "shared":
        staff = await _active_gate_staff(checker)
        allowed_checkpoints = staff.get("checkpoint_ids") or None
        allowed_categories = staff.get("category_names") or None
    return await perform_scan(
        event,
        code,
        checkpoint_id,
        checker.get("name", "gate staff"),
        allowed_checkpoints,
        allowed_categories,
    )


def _staff_response(staff):
    return {
        "id": staff["id"],
        "name": staff["name"],
        "email": staff["email"],
        "event_ids": staff.get("event_ids", []),
        "checkpoint_ids": staff.get("checkpoint_ids", []),
        "category_names": staff.get("category_names", []),
        "active": bool(staff.get("active")),
        "created_at": staff.get("created_at"),
        "updated_at": staff.get("updated_at"),
    }


class GateStaffAssignBody(BaseModel):
    name: str
    email: str
    pin: str
    event_ids: List[str] = Field(min_length=1)
    checkpoint_ids: List[str] = []
    category_names: List[str] = []


@router.post("/gate/staff")
async def assign_gate_staff(
    body: GateStaffAssignBody,
    user=Depends(require_roles("organizer", "admin")),
):
    if len(body.pin.strip()) < 4:
        raise HTTPException(400, "PIN must be at least 4 digits.")
    email = body.email.lower().strip()
    existing_staff = await db.checkers.find_one({"email": email}, {"_id": 0, "id": 1})
    if existing_staff:
        raise HTTPException(400, "A gate staff account already uses this email.")

    events = []
    for event_id in list(dict.fromkeys(body.event_ids)):
        events.append(await _managed_event(event_id, user))
    organizer_ids = {event.get("organizer_id") for event in events}
    if len(organizer_ids) != 1:
        raise HTTPException(400, "Assign staff only to events owned by one organizer.")

    valid_checkpoints = {
        checkpoint["id"]
        for event in events
        for checkpoint in event.get("checkpoints", [])
    }
    unknown_checkpoints = set(body.checkpoint_ids) - valid_checkpoints
    if unknown_checkpoints:
        raise HTTPException(400, "One or more checkpoints do not belong to the assigned events.")

    staff = {
        "id": gen_id("chk_"),
        "organizer_id": events[0]["organizer_id"],
        "name": body.name.strip(),
        "email": email,
        "pin": body.pin.strip(),
        "event_ids": [event["id"] for event in events],
        "checkpoint_ids": body.checkpoint_ids,
        "category_names": body.category_names,
        "active": True,
        "created_by": user["id"],
        "created_at": now_iso(),
        "updated_at": now_iso(),
    }
    await db.checkers.insert_one(dict(staff))
    await audit_log(user["id"], "gate.staff_assigned", "checker", staff["id"])
    return {"message": "Gate staff assigned.", "staff": _staff_response(staff)}


@router.get("/gate/staff")
async def list_gate_staff(
    event_id: str,
    user=Depends(require_roles("organizer", "admin")),
):
    event = await _managed_event(event_id, user)
    staff = await db.checkers.find(
        {"organizer_id": event["organizer_id"], "event_ids": event_id},
        {"_id": 0, "pin": 0},
    ).sort("created_at", -1).to_list(200)
    return {"staff": staff}


@router.get("/gate/staff/events")
async def gate_staff_events(checker=Depends(get_current_checker)):
    staff = await _active_gate_staff(checker)
    event_ids = staff.get("event_ids") or []
    events = await db.events.find(
        {"id": {"$in": event_ids}, "status": "published"},
        {"_id": 0},
    ).to_list(200)
    allowed_checkpoints = set(staff.get("checkpoint_ids") or [])
    safe_events = []
    for event in events:
        safe_events.append({
            "id": event["id"],
            "title": event.get("title"),
            "banner": event.get("banner"),
            "status": event.get("status"),
            "occurrences": [
                {
                    "id": occurrence.get("id"),
                    "label": occurrence.get("label"),
                    "date": occurrence.get("date"),
                    "time": occurrence.get("time"),
                    "venue": occurrence.get("venue"),
                    "city": occurrence.get("city"),
                    "status": occurrence.get("status"),
                }
                for occurrence in event.get("occurrences", [])
            ],
            "checkpoints": [
                {"id": checkpoint.get("id"), "name": checkpoint.get("name")}
                for checkpoint in event.get("checkpoints", [])
                if not allowed_checkpoints or checkpoint.get("id") in allowed_checkpoints
            ],
            "assigned_checkpoint_ids": [
                checkpoint_id
                for checkpoint_id in staff.get("checkpoint_ids") or []
                if checkpoint_id in {item.get("id") for item in event.get("checkpoints", [])}
            ],
        })
    return {"events": safe_events}


class GateScanBody(BaseModel):
    event_id: str
    checkpoint_id: str
    code: Optional[str] = None
    qr_payload: Optional[str] = None


def _scan_code(body):
    code = (body.code or body.qr_payload or "").strip()
    if not code:
        raise HTTPException(400, "A QR payload or ticket code is required.")
    return code


@router.post("/gate/scan/qr")
async def gate_qr_scan(body: GateScanBody, checker=Depends(get_current_checker)):
    event = await _checker_event(body.event_id, checker)
    return await _checker_scan(event, _scan_code(body), body.checkpoint_id, checker)


@router.post("/gate/scan/manual")
async def gate_manual_scan(body: GateScanBody, checker=Depends(get_current_checker)):
    event = await _checker_event(body.event_id, checker)
    return await _checker_scan(event, _scan_code(body), body.checkpoint_id, checker)


@router.get("/gate/activity")
async def gate_live_activity(
    event_id: str,
    limit: int = Query(50, ge=1, le=200),
    checker=Depends(get_current_checker),
):
    event = await _checker_event(event_id, checker)
    checker_id = checker.get("sub") or checker.get("id")
    allowed_checkpoints = set(checker.get("checkpoint_ids") or [])
    if checker_id and checker_id != "shared":
        staff = await _active_gate_staff(checker)
        allowed_checkpoints = set(staff.get("checkpoint_ids") or [])
    tickets = await db.tickets.find(
        {"event_id": event["id"], "status": "valid", "checked_in": True},
        {"_id": 0},
    ).to_list(2000)
    activity = []
    for ticket in tickets:
        for scan in ticket.get("scans") or []:
            if allowed_checkpoints and scan.get("checkpoint_id") not in allowed_checkpoints:
                continue
            activity.append({
                "ticket_code": ticket.get("code"),
                "holder": ticket.get("holder_name"),
                "category": ticket.get("category"),
                "checkpoint_id": scan.get("checkpoint_id"),
                "checkpoint": scan.get("checkpoint_name"),
                "scanned_at": scan.get("at"),
                "scanned_by": scan.get("by"),
            })
    activity.sort(key=lambda item: item.get("scanned_at") or "", reverse=True)
    return {"event_id": event["id"], "activity": activity[:limit]}


class CameraTestBody(BaseModel):
    event_id: str
    checkpoint_id: str


@router.post("/gate/camera/test")
async def gate_camera_test(body: CameraTestBody, checker=Depends(get_current_checker)):
    event = await _checker_event(body.event_id, checker)
    checkpoints = {checkpoint["id"]: checkpoint for checkpoint in event.get("checkpoints", [])}
    checkpoint = checkpoints.get(body.checkpoint_id)
    if not checkpoint:
        raise HTTPException(400, "Unknown checkpoint for this event.")
    checker_id = checker.get("sub") or checker.get("id")
    allowed_checkpoints = checker.get("checkpoint_ids") or []
    if checker_id and checker_id != "shared":
        staff = await _active_gate_staff(checker)
        allowed_checkpoints = staff.get("checkpoint_ids") or []
    if allowed_checkpoints and body.checkpoint_id not in allowed_checkpoints:
        raise HTTPException(403, "You are not authorised to use this checkpoint.")
    return {
        "success": True,
        "status": "camera_ready",
        "message": "Camera test endpoint is ready.",
        "event_id": event["id"],
        "checkpoint": checkpoint["name"],
    }