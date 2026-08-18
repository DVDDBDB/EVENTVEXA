"""Comprehensive attendee management: unified guest list across an organizer's
events with filters, CSV/Excel/PDF export, and AI natural-language insights."""
from fastapi import APIRouter, Depends, Query
from fastapi.responses import Response
from pydantic import BaseModel
from typing import Optional

from core import db, require_roles
import ai_service
import export_service

router = APIRouter()


async def _collect(user, event_id=None):
    q = {"organizer_id": user["id"]}
    if event_id:
        q["id"] = event_id
    events = await db.events.find(q, {"_id": 0}).to_list(500)
    ev_ids = [e["id"] for e in events]
    ev_title = {e["id"]: e["title"] for e in events}
    if not ev_ids:
        return []
    tickets = await db.tickets.find({"event_id": {"$in": ev_ids}}, {"_id": 0}).to_list(20000)
    guests = await db.guests.find({"event_id": {"$in": ev_ids}}, {"_id": 0}).to_list(20000)
    booking_ids = list({t["booking_id"] for t in tickets if t.get("booking_id")})
    bookings = await db.bookings.find({"id": {"$in": booking_ids}}, {"_id": 0}).to_list(20000)
    user_ids = list({t["user_id"] for t in tickets if t.get("user_id")})
    users = await db.users.find({"id": {"$in": user_ids}}, {"_id": 0, "id": 1, "email": 1, "mobile": 1}).to_list(20000)
    bmap = {b["id"]: b for b in bookings}
    gmap = {g["id"]: g for g in guests}
    umap = {u["id"]: u for u in users}

    rows, ticketed_guests = [], set()
    for t in tickets:
        if t.get("status") == "cancelled":
            continue
        g = gmap.get(t.get("guest_id"))
        b = bmap.get(t.get("booking_id"))
        u = umap.get(t.get("user_id"))
        if g:
            ticketed_guests.add(g["id"])
        complimentary = (t.get("source") == "guest") or not t.get("booking_id")
        contact = ((g or {}).get("email") or (g or {}).get("mobile")
                   or (u or {}).get("email") or (u or {}).get("mobile") or "")
        rsvp = (g or {}).get("response", {}).get("status") if g else "confirmed"
        rows.append({"id": t["id"], "name": t.get("holder_name") or (g or {}).get("name") or "Guest",
                     "contact": contact, "category": t.get("category"),
                     "payment": "complimentary" if complimentary else "paid",
                     "checked_in": bool(t.get("checked_in")), "rsvp": rsvp or "",
                     "event": ev_title.get(t["event_id"]), "occurrence": t.get("occurrence_label") or "",
                     "created_at": (b or {}).get("created_at") or t.get("created_at"), "kind": "ticket"})

    for g in guests:
        if g["id"] in ticketed_guests:
            continue
        resp = g.get("response") or {}
        rows.append({"id": g["id"], "name": g["name"],
                     "contact": g.get("email") or g.get("mobile") or "", "category": "RSVP guest",
                     "payment": "invited", "checked_in": False,
                     "rsvp": resp.get("status") or g.get("invite_status") or "pending",
                     "event": ev_title.get(g["event_id"]), "occurrence": "",
                     "created_at": g.get("created_at"), "kind": "guest"})

    rows.sort(key=lambda r: r.get("created_at") or "", reverse=True)
    return rows


def _filter(rows, payment=None, checkin=None, rsvp=None, q=None, date_from=None, date_to=None):
    out = rows
    if payment and payment != "all":
        out = [r for r in out if r["payment"] == payment]
    if checkin and checkin != "all":
        want = checkin == "checked_in"
        out = [r for r in out if bool(r["checked_in"]) == want]
    if rsvp and rsvp != "all":
        out = [r for r in out if (r.get("rsvp") or "") == rsvp]
    if q:
        ql = q.lower()
        out = [r for r in out if ql in (r["name"] or "").lower() or ql in (r["contact"] or "").lower()]
    if date_from:
        out = [r for r in out if (r.get("created_at") or "")[:10] >= date_from]
    if date_to:
        out = [r for r in out if (r.get("created_at") or "")[:10] <= date_to]
    return out


@router.get("/organizer/attendees")
async def list_attendees(event_id: Optional[str] = None, payment: Optional[str] = None,
                         checkin: Optional[str] = None, rsvp: Optional[str] = None, q: Optional[str] = None,
                         date_from: Optional[str] = None, date_to: Optional[str] = None,
                         user=Depends(require_roles("organizer"))):
    rows = _filter(await _collect(user, event_id), payment, checkin, rsvp, q, date_from, date_to)
    events = await db.events.find({"organizer_id": user["id"]}, {"_id": 0, "id": 1, "title": 1}).sort("created_at", -1).to_list(500)
    stats = {"total": len(rows),
             "checked_in": sum(1 for r in rows if r["checked_in"]),
             "paid": sum(1 for r in rows if r["payment"] == "paid"),
             "complimentary": sum(1 for r in rows if r["payment"] == "complimentary"),
             "attending": sum(1 for r in rows if r["rsvp"] in ("attending", "confirmed"))}
    return {"attendees": rows, "stats": stats,
            "events": [{"id": e["id"], "title": e["title"]} for e in events]}


@router.get("/organizer/attendees/export")
async def export_attendees(format: str = Query("csv"), event_id: Optional[str] = None,
                           payment: Optional[str] = None, checkin: Optional[str] = None,
                           rsvp: Optional[str] = None, q: Optional[str] = None,
                           date_from: Optional[str] = None, date_to: Optional[str] = None,
                           user=Depends(require_roles("organizer"))):
    rows = _filter(await _collect(user, event_id), payment, checkin, rsvp, q, date_from, date_to)
    fmt = (format or "csv").lower()
    if fmt == "csv":
        data, mt, ext = export_service.to_csv(rows), "text/csv", "csv"
    elif fmt in ("xlsx", "excel"):
        data, mt, ext = export_service.to_xlsx(rows), "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet", "xlsx"
    elif fmt == "pdf":
        data, mt, ext = export_service.to_pdf(rows), "application/pdf", "pdf"
    else:
        data, mt, ext = export_service.to_csv(rows), "text/csv", "csv"
    return Response(content=data, media_type=mt,
                    headers={"Content-Disposition": f'attachment; filename="eventra-attendees.{ext}"'})


class InsightBody(BaseModel):
    query: str
    event_id: Optional[str] = None


@router.post("/organizer/attendees/insights")
async def attendee_insights(body: InsightBody, user=Depends(require_roles("organizer"))):
    rows = await _collect(user, body.event_id)
    result = await ai_service.attendee_insights(body.query, rows, f"ains_{user['id']}")
    return result
