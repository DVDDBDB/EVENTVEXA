"""Unified Organizer Services Wallet.

Central balance used to pay for platform services (WhatsApp messages, QR ticket
generation, marketing). Balance lives on the user document (`wallet_balance`);
every movement is logged in `wallet_transactions`. Per-action pricing comes from
admin-editable config (`service_pricing`).
"""
import logging

from fastapi import HTTPException

from core import db, gen_id, now_iso, get_config

logger = logging.getLogger("eventra.wallet")


async def get_balance(user_id: str) -> float:
    u = await db.users.find_one({"id": user_id}, {"_id": 0, "wallet_balance": 1})
    return round(float((u or {}).get("wallet_balance") or 0), 2)


async def get_pricing() -> dict:
    cfg = await get_config()
    return cfg.get("service_pricing", {})


async def _log(user_id, kind, amount, balance_after, reason, meta=None):
    doc = {"id": gen_id("wtx_"), "user_id": user_id, "type": kind, "amount": round(amount, 2),
           "balance_after": round(balance_after, 2), "reason": reason, "meta": meta or {},
           "created_at": now_iso()}
    await db.wallet_transactions.insert_one(dict(doc))
    doc.pop("_id", None)
    return doc


async def credit(user_id: str, amount: float, reason: str, meta=None):
    amount = round(float(amount), 2)
    await db.users.update_one({"id": user_id}, {"$inc": {"wallet_balance": amount}})
    bal = await get_balance(user_id)
    return await _log(user_id, "credit", amount, bal, reason, meta)


async def debit(user_id: str, amount: float, reason: str, meta=None):
    amount = round(float(amount), 2)
    res = await db.users.update_one({"id": user_id, "wallet_balance": {"$gte": amount}},
                                    {"$inc": {"wallet_balance": -amount}})
    if res.modified_count == 0:
        raise HTTPException(400, "Insufficient wallet balance for this payout.")
    bal = await get_balance(user_id)
    return await _log(user_id, "debit", -amount, bal, reason, meta)


async def charge(user_id: str, unit_key: str, units: int, reason: str, meta=None, enforce: bool = True):
    """Deduct `units` × per-unit price for `unit_key`. Raises 402 when balance is
    low and `enforce` is True; otherwise returns without charging."""
    pricing = await get_pricing()
    rate = round(float(pricing.get(unit_key, 0) or 0), 2)
    amount = round(rate * int(units or 0), 2)
    if amount <= 0:
        return {"charged": False, "amount": 0.0, "balance": await get_balance(user_id)}
    from core import has_full_access
    if has_full_access(await db.users.find_one({"id": user_id}, {"_id": 0, "password_hash": 0})):
        # Lifetime full-access account: the service is free. Logged at zero so usage stays visible.
        bal = await get_balance(user_id)
        tx = await _log(user_id, "complimentary", 0.0, bal, f"{reason} (complimentary — full access)",
                        {**(meta or {}), "unit_key": unit_key, "units": int(units), "rate": rate, "waived_amount": amount})
        return {"charged": False, "complimentary": True, "amount": 0.0, "waived": amount, "balance": bal, "tx": tx}
    res = await db.users.update_one({"id": user_id, "wallet_balance": {"$gte": amount}},
                                    {"$inc": {"wallet_balance": -amount}})
    if res.modified_count == 0:
        bal = await get_balance(user_id)
        if enforce:
            raise HTTPException(402, f"Insufficient wallet balance. This action needs ₹{amount:.2f} "
                                     f"but your Services Wallet has ₹{bal:.2f}. Please recharge to continue.")
        return {"charged": False, "amount": amount, "balance": bal, "insufficient": True}
    new_bal = await get_balance(user_id)
    tx = await _log(user_id, "debit", -amount, new_bal, reason,
                    {**(meta or {}), "unit_key": unit_key, "units": int(units), "rate": rate})
    return {"charged": True, "amount": amount, "balance": new_bal, "tx": tx}
