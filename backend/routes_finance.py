"""Financially-separate money flows:
  - Services Wallet: prepaid spending + analytics + export + refund/payout requests
  - Settlement Balance: ticket/event revenue with request -> process -> complete
Never mixed. All calculations are backend-controlled.
"""
import asyncio
from datetime import datetime, timezone, timedelta

from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.responses import Response
from pydantic import BaseModel
from typing import Optional

from core import db, gen_id, now_iso, require_roles, get_config, audit_log, notify, clean
from event_utils import event_dates
import wallet_service
import export_service

router = APIRouter()
admin_dep = require_roles("admin")


# ==================== SERVICES WALLET ====================
@router.get("/organizer/wallet/analytics")
async def wallet_analytics(user=Depends(require_roles("organizer"))):
    txns = await db.wallet_transactions.find({"user_id": user["id"]}, {"_id": 0}).to_list(5000)
    debits = [t for t in txns if t["amount"] < 0]
    credits = [t for t in txns if t["amount"] > 0]
    by_service, by_event, counts = {}, {}, {}
    for t in debits:
        meta = t.get("meta") or {}
        uk = meta.get("unit_key") or "other"
        by_service[uk] = round(by_service.get(uk, 0) - t["amount"], 2)
        counts[uk] = counts.get(uk, 0) + int(meta.get("units", 1) or 1)
        ev = meta.get("event_id")
        if ev:
            by_event[ev] = round(by_event.get(ev, 0) - t["amount"], 2)
    ev_titles = {}
    if by_event:
        evs = await db.events.find({"id": {"$in": list(by_event)}}, {"_id": 0, "id": 1, "title": 1}).to_list(500)
        ev_titles = {e["id"]: e["title"] for e in evs}
    return {"balance": await wallet_service.get_balance(user["id"]),
            "total_spent": round(-sum(t["amount"] for t in debits), 2),
            "total_added": round(sum(t["amount"] for t in credits), 2),
            "by_service": [{"service": k, "amount": v, "count": counts.get(k, 0)} for k, v in by_service.items()],
            "by_event": [{"event_id": k, "event": ev_titles.get(k, k), "amount": v} for k, v in by_event.items()],
            "message_count": counts.get("whatsapp_message", 0) + counts.get("sms", 0),
            "qr_count": counts.get("qr_ticket", 0)}


WALLET_COLS = ["Date", "Type", "Reason", "Service", "Recipient", "Contact", "Event", "Units", "Amount", "Balance"]


async def _wallet_rows(user_id):
    txns = await db.wallet_transactions.find({"user_id": user_id}, {"_id": 0}).sort("created_at", -1).to_list(5000)
    ev_ids = list({(t.get("meta") or {}).get("event_id") for t in txns if (t.get("meta") or {}).get("event_id")})
    evs = await db.events.find({"id": {"$in": ev_ids}}, {"_id": 0, "id": 1, "title": 1}).to_list(500) if ev_ids else []
    ev_map = {e["id"]: e["title"] for e in evs}
    rows = []
    for t in txns:
        m = t.get("meta") or {}
        rows.append([str(t.get("created_at", ""))[:19].replace("T", " "), t.get("type", ""), t.get("reason", ""),
                     m.get("unit_key", ""), m.get("recipient_name", ""), m.get("recipient_contact", ""),
                     ev_map.get(m.get("event_id"), ""), str(m.get("units", "")),
                     f"{t.get('amount', 0):.2f}", f"{t.get('balance_after', 0):.2f}"])
    return rows


@router.get("/organizer/wallet/export")
async def wallet_export(format: str = Query("csv"), user=Depends(require_roles("organizer"))):
    rows = await _wallet_rows(user["id"])
    fmt = (format or "csv").lower()
    title = "Services Wallet — Transactions"
    if fmt == "csv":
        data, mt, ext = export_service.export_table(WALLET_COLS, rows, "csv", title), "text/csv", "csv"
    elif fmt in ("xlsx", "excel"):
        data, mt, ext = export_service.export_table(WALLET_COLS, rows, "xlsx", title), \
            "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet", "xlsx"
    elif fmt == "pdf":
        data, mt, ext = export_service.export_table(WALLET_COLS, rows, "pdf", title), "application/pdf", "pdf"
    else:
        data, mt, ext = export_service.export_table(WALLET_COLS, rows, "csv", title), "text/csv", "csv"
    return Response(content=data, media_type=mt,
                    headers={"Content-Disposition": f'attachment; filename="eventra-wallet.{ext}"'})


class RefundReq(BaseModel):
    amount: float
    method: str = "bank"
    payment_details: str


@router.post("/organizer/wallet/refund-request")
async def wallet_refund_request(body: RefundReq, user=Depends(require_roles("organizer"))):
    cfg = await get_config()
    wr = cfg.get("wallet_refund", {})
    if not wr.get("enabled", True):
        raise HTTPException(400, "Wallet balance is non-refundable per current platform policy.")
    minamt = float(wr.get("min_amount", 100))
    bal = await wallet_service.get_balance(user["id"])
    if body.amount < minamt:
        raise HTTPException(400, f"Minimum refund request is ₹{minamt:.0f}.")
    if body.amount > bal:
        raise HTTPException(400, f"You can request at most your current balance of ₹{bal:.2f}.")
    if not (body.payment_details or "").strip():
        raise HTTPException(400, "Provide bank/UPI details for the transfer.")
    pending = await db.wallet_refunds.find_one({"user_id": user["id"], "status": {"$in": ["requested", "processing"]}})
    if pending:
        raise HTTPException(400, "You already have a pending wallet refund request.")
    doc = {"id": gen_id("wref_"), "user_id": user["id"], "user_name": user.get("name"),
           "user_email": user["email"], "amount": round(body.amount, 2), "method": body.method,
           "payment_details": body.payment_details.strip(), "status": "requested", "created_at": now_iso()}
    await db.wallet_refunds.insert_one(dict(doc))
    await audit_log(user["id"], "wallet.refund_requested", "wallet_refund", doc["id"], {"amount": doc["amount"]})
    return {"message": "Refund request submitted for admin review.", "request": clean(doc)}


@router.get("/organizer/wallet/refund-requests")
async def my_wallet_refunds(user=Depends(require_roles("organizer"))):
    return {"requests": await db.wallet_refunds.find({"user_id": user["id"]}, {"_id": 0}).sort("created_at", -1).to_list(200)}


@router.get("/admin/wallet-refunds")
async def admin_wallet_refunds(status: Optional[str] = None, user=Depends(admin_dep)):
    q = {} if not status else {"status": status}
    return {"requests": await db.wallet_refunds.find(q, {"_id": 0}).sort("created_at", -1).to_list(500)}


class AdminRefundComplete(BaseModel):
    reference: Optional[str] = None


@router.post("/admin/wallet-refunds/{rid}/complete")
async def admin_complete_refund(rid: str, body: AdminRefundComplete, user=Depends(admin_dep)):
    r = await db.wallet_refunds.find_one({"id": rid})
    if not r:
        raise HTTPException(404, "Refund request not found")
    if r["status"] == "completed":
        raise HTTPException(400, "Already completed.")
    bal = await wallet_service.get_balance(r["user_id"])
    if r["amount"] > bal:
        raise HTTPException(400, f"Organizer balance (₹{bal:.2f}) is less than the requested ₹{r['amount']:.2f}.")
    await wallet_service.debit(r["user_id"], r["amount"], "Wallet refund payout (admin)",
                               {"refund_id": rid, "reference": body.reference})
    await db.wallet_refunds.update_one({"id": rid}, {"$set": {"status": "completed", "reference": body.reference,
                                                              "completed_at": now_iso(), "processed_by": user["id"]}})
    await audit_log(user["id"], "wallet.refund_completed", "wallet_refund", rid, {"amount": r["amount"]})
    await notify(r["user_id"], "email", "wallet", "Wallet refund completed",
                 f"Your wallet refund of ₹{r['amount']:.2f} has been transferred. Ref: {body.reference or '—'}.")
    return {"message": "Refund completed and balance deducted.", "status": "completed"}


@router.post("/admin/wallet-refunds/{rid}/reject")
async def admin_reject_refund(rid: str, body: dict = None, user=Depends(admin_dep)):
    r = await db.wallet_refunds.find_one({"id": rid})
    if not r:
        raise HTTPException(404, "Refund request not found")
    await db.wallet_refunds.update_one({"id": rid}, {"$set": {"status": "rejected",
                                                              "admin_note": (body or {}).get("note"), "updated_at": now_iso()}})
    await audit_log(user["id"], "wallet.refund_rejected", "wallet_refund", rid)
    return {"message": "Refund request rejected."}


# ==================== SETTLEMENT BALANCE (ticket revenue) ====================
async def _settlement_summary(user):
    cfg = await get_config()
    events = await db.events.find({"organizer_id": user["id"]}, {"_id": 0}).to_list(500)
    ev_map = {e["id"]: e for e in events}
    ev_ids = list(ev_map)
    bookings = await db.bookings.find({"event_id": {"$in": ev_ids}}, {"_id": 0}).to_list(8000) if ev_ids else []
    per_event = {eid: {"event_id": eid, "event": e["title"], "gross": 0.0, "net": 0.0,
                       "eligible": False, "eligible_on": None} for eid, e in ev_map.items()}
    for b in bookings:
        if b.get("status") != "confirmed":
            continue
        base = b.get("subtotal", 0) - b.get("discount", 0)
        gateway = base * cfg["gateway_charge_percent"] / 100.0
        platform = base * cfg["platform_commission_percent"] / 100.0
        tax = platform * cfg["gst_percent"] / 100.0
        net = base - gateway - platform - tax
        pe = per_event.get(b["event_id"])
        if pe:
            pe["gross"] += base
            pe["net"] += net
    hold = int((cfg.get("settlement") or {}).get("hold_days", 3))
    today = datetime.now(timezone.utc).date()
    for eid, pe in per_event.items():
        dates = event_dates(ev_map[eid]) or []
        last = max(dates) if dates else None
        if last:
            try:
                elig = datetime.fromisoformat(last).date() + timedelta(days=hold)
                pe["eligible"] = today >= elig
                pe["eligible_on"] = elig.isoformat()
            except Exception:
                pass
    recs = await db.settlements.find({"user_id": user["id"]}, {"_id": 0}).sort("created_at", -1).to_list(500)
    settled = sum(r["amount"] for r in recs if r["status"] == "completed")
    requested = sum(r["amount"] for r in recs if r["status"] in ("requested", "processing"))
    net_total = round(sum(pe["net"] for pe in per_event.values()), 2)
    eligible_net = round(sum(pe["net"] for pe in per_event.values() if pe["eligible"]), 2)
    available = round(max(0.0, eligible_net - settled - requested), 2)
    return {"gross": round(sum(pe["gross"] for pe in per_event.values()), 2),
            "net_total": net_total, "settled": round(settled, 2), "requested": round(requested, 2),
            "pending": round(max(0.0, net_total - settled - requested), 2),
            "available": available, "eligible_net": eligible_net, "hold_days": hold,
            "per_event": [{**pe, "gross": round(pe["gross"], 2), "net": round(pe["net"], 2)}
                          for pe in per_event.values() if pe["gross"] > 0],
            "history": recs}


async def auto_settle_eligible():
    """Auto-create settlement payouts for organizers whose eligible revenue has passed the hold period.
    Called by the platform cron. Skips organizers with a pending/processing request."""
    cfg = await get_config()
    aset = cfg.get("auto_settlement", {})
    if not aset.get("enabled", True):
        return {"created": 0, "reason": "disabled"}
    minamt = float(aset.get("min_amount", 100))
    organizers = await db.users.find({"role": "organizer"}, {"_id": 0, "id": 1, "name": 1}).to_list(10000)
    created, total = 0, 0.0
    for u in organizers:
        try:
            s = await _settlement_summary(u)
        except Exception:
            continue
        avail = s.get("available", 0)
        if avail < minamt:
            continue
        pending = await db.settlements.find_one({"user_id": u["id"], "status": {"$in": ["requested", "processing"]}})
        if pending:
            continue
        payout = await db.payout_accounts.find_one({"user_id": u["id"]}, {"_id": 0})
        rec = {"id": gen_id("stl_"), "user_id": u["id"], "user_name": u.get("name"),
               "amount": round(avail, 2), "status": "requested", "source": "auto", "auto": True,
               "payout_masked": (payout or {}).get("account_number_masked"), "created_at": now_iso()}
        await db.settlements.insert_one(dict(rec))
        await audit_log(u["id"], "settlement.auto_requested", "settlement", rec["id"], {"amount": rec["amount"]})
        await notify(u["id"], "email", "settlement", "Auto-settlement initiated",
                     f"₹{rec['amount']:.2f} of your eligible event revenue has been automatically queued for payout.")
        created += 1
        total += avail
    return {"created": created, "total": round(total, 2)}


@router.get("/organizer/settlement")
async def get_settlement(user=Depends(require_roles("organizer"))):
    return await _settlement_summary(user)


class SettleReq(BaseModel):
    amount: Optional[float] = None
    payment_details: Optional[str] = None


@router.post("/organizer/settlement/request")
async def request_settlement(body: SettleReq, user=Depends(require_roles("organizer"))):
    s = await _settlement_summary(user)
    amt = round(body.amount if body.amount else s["available"], 2)
    if amt <= 0:
        raise HTTPException(400, "No settleable balance is available yet (events must pass their hold period).")
    if amt > s["available"] + 0.01:
        raise HTTPException(400, f"Only ₹{s['available']:.2f} is currently available for settlement.")
    payout = await db.payout_accounts.find_one({"user_id": user["id"]}, {"_id": 0})
    rec = {"id": gen_id("stl_"), "user_id": user["id"], "user_name": user.get("name"), "amount": amt,
           "status": "requested", "payout_masked": (payout or {}).get("account_number_masked"),
           "payment_details": body.payment_details, "created_at": now_iso()}
    await db.settlements.insert_one(dict(rec))
    await audit_log(user["id"], "settlement.requested", "settlement", rec["id"], {"amount": amt})
    return {"message": f"Settlement of ₹{amt:.2f} requested.", "request": clean(rec)}


@router.get("/admin/settlements")
async def admin_settlements(status: Optional[str] = None, user=Depends(admin_dep)):
    q = {} if not status else {"status": status}
    recs = await db.settlements.find(q, {"_id": 0}).sort("created_at", -1).to_list(500)
    for r in recs:
        u = await db.users.find_one({"id": r["user_id"]}, {"_id": 0, "email": 1})
        r["user_email"] = (u or {}).get("email")
    return {"settlements": recs}


@router.post("/admin/settlements/{sid}/process")
async def admin_process_settlement(sid: str, user=Depends(admin_dep)):
    r = await db.settlements.find_one({"id": sid})
    if not r:
        raise HTTPException(404, "Settlement not found")
    await db.settlements.update_one({"id": sid}, {"$set": {"status": "processing", "updated_at": now_iso()}})
    await audit_log(user["id"], "settlement.processing", "settlement", sid)
    return {"message": "Settlement marked as processing."}


class SettleComplete(BaseModel):
    reference: str


@router.post("/admin/settlements/{sid}/complete")
async def admin_complete_settlement(sid: str, body: SettleComplete, user=Depends(admin_dep)):
    r = await db.settlements.find_one({"id": sid})
    if not r:
        raise HTTPException(404, "Settlement not found")
    if r["status"] == "completed":
        raise HTTPException(400, "Already completed.")
    await db.settlements.update_one({"id": sid}, {"$set": {"status": "completed", "reference": body.reference,
                                                           "completed_at": now_iso(), "processed_by": user["id"]}})
    await audit_log(user["id"], "settlement.completed", "settlement", sid, {"amount": r["amount"]})
    await notify(r["user_id"], "email", "settlement", "Settlement completed",
                 f"Your settlement of ₹{r['amount']:.2f} has been transferred. Ref: {body.reference}.")
    return {"message": "Settlement completed.", "status": "completed"}


@router.post("/admin/settlements/{sid}/reject")
async def admin_reject_settlement(sid: str, body: dict = None, user=Depends(admin_dep)):
    r = await db.settlements.find_one({"id": sid})
    if not r:
        raise HTTPException(404, "Settlement not found")
    if r["status"] == "completed":
        raise HTTPException(400, "Cannot reject a completed settlement.")
    await db.settlements.update_one({"id": sid}, {"$set": {"status": "rejected",
                                                           "admin_note": (body or {}).get("note"), "updated_at": now_iso()}})
    await audit_log(user["id"], "settlement.rejected", "settlement", sid)
    return {"message": "Settlement request rejected."}
