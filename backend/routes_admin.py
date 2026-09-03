from fastapi import APIRouter, Depends, HTTPException
from typing import Optional

from core import db, gen_id, now_iso, require_roles, get_config, set_config, audit_log, notify, clean

router = APIRouter()
admin_dep = require_roles("admin")


@router.get("/admin/dashboard")
async def dashboard(user=Depends(admin_dep)):
    customers = await db.users.count_documents({"role": "customer"})
    organizers = await db.users.count_documents({"role": "organizer"})
    pending = await db.organizer_profiles.count_documents({"status": "admin_approval_pending"})
    events = await db.events.count_documents({"status": "published"})
    bookings = await db.bookings.find({"status": "confirmed"}, {"_id": 0}).to_list(5000)
    gmv = sum(b.get("total", 0) for b in bookings)
    cfg = await get_config()
    commission = round(sum(b.get("subtotal", 0) - b.get("discount", 0) for b in bookings) * cfg["platform_commission_percent"] / 100.0, 2)
    return {"customers": customers, "organizers": organizers, "pending_approvals": pending,
            "published_events": events, "bookings": len(bookings), "gmv": round(gmv, 2),
            "platform_commission": commission}


# ---------------- Users ----------------
@router.get("/admin/users")
async def users(role: Optional[str] = None, user=Depends(admin_dep)):
    q = {} if not role else {"role": role}
    docs = await db.users.find(q, {"_id": 0, "password_hash": 0}).sort("created_at", -1).to_list(1000)
    return {"users": docs}


async def _set_user_status(uid, status, actor):
    u = await db.users.find_one({"id": uid})
    if not u:
        raise HTTPException(404, "User not found")
    await db.users.update_one({"id": uid}, {"$set": {"status": status}})
    await audit_log(actor, f"user.{status}", "user", uid)
    return {"message": f"User {status}.", "status": status}


@router.post("/admin/users/{uid}/suspend")
async def suspend_user(uid: str, user=Depends(admin_dep)):
    return await _set_user_status(uid, "suspended", user["id"])


@router.post("/admin/users/{uid}/block")
async def block_user(uid: str, user=Depends(admin_dep)):
    return await _set_user_status(uid, "blocked", user["id"])


@router.post("/admin/users/{uid}/reactivate")
async def reactivate_user(uid: str, user=Depends(admin_dep)):
    return await _set_user_status(uid, "active", user["id"])


# ---------------- Organizers ----------------
@router.get("/admin/organizers")
async def organizers(status: Optional[str] = None, user=Depends(admin_dep)):
    q = {} if not status else {"status": status}
    profs = await db.organizer_profiles.find(q, {"_id": 0}).sort("updated_at", -1).to_list(1000)
    for p in profs:
        u = await db.users.find_one({"id": p["user_id"]}, {"_id": 0, "password_hash": 0})
        p["user"] = u
    return {"organizers": profs}


@router.get("/admin/organizers/{uid}")
async def organizer_detail(uid: str, user=Depends(admin_dep)):
    p = await db.organizer_profiles.find_one({"user_id": uid}, {"_id": 0})
    if not p:
        raise HTTPException(404, "Organizer not found")
    p["user"] = await db.users.find_one({"id": uid}, {"_id": 0, "password_hash": 0})
    p["agreement"] = await db.agreements_signed.find_one({"user_id": uid}, {"_id": 0})
    p["payout"] = await db.payout_accounts.find_one({"user_id": uid}, {"_id": 0})
    return p


async def _org_action(uid, status, actor, note=None):
    p = await db.organizer_profiles.find_one({"user_id": uid})
    if not p:
        raise HTTPException(404, "Organizer not found")
    updates = {"status": status, "updated_at": now_iso()}
    if note:
        updates["admin_note"] = note
    await db.organizer_profiles.update_one({"user_id": uid}, {"$set": updates})
    await audit_log(actor, f"organizer.{status}", "organizer_profile", uid, {"note": note})
    await notify(uid, "email", "organizer_status", f"Organizer status: {status}",
                 note or f"Your organizer application status is now: {status}.")
    return {"message": f"Organizer marked {status}.", "status": status}


@router.post("/admin/organizers/{uid}/approve")
async def approve_org(uid: str, user=Depends(admin_dep)):
    return await _org_action(uid, "approved", user["id"])


@router.post("/admin/organizers/{uid}/reject")
async def reject_org(uid: str, body: dict = None, user=Depends(admin_dep)):
    return await _org_action(uid, "rejected", user["id"], (body or {}).get("note"))


@router.post("/admin/organizers/{uid}/request-correction")
async def correct_org(uid: str, body: dict = None, user=Depends(admin_dep)):
    return await _org_action(uid, "correction_required", user["id"], (body or {}).get("note"))


@router.post("/admin/organizers/{uid}/suspend")
async def suspend_org(uid: str, user=Depends(admin_dep)):
    return await _org_action(uid, "suspended", user["id"])


@router.post("/admin/organizers/{uid}/block")
async def block_org(uid: str, user=Depends(admin_dep)):
    return await _org_action(uid, "blocked", user["id"])


@router.post("/admin/organizers/{uid}/reactivate")
async def reactivate_org(uid: str, user=Depends(admin_dep)):
    return await _org_action(uid, "approved", user["id"])


# ---------------- Genres ----------------
@router.get("/admin/genres")
async def a_genres(user=Depends(admin_dep)):
    return {"genres": await db.genres.find({}, {"_id": 0}).sort("order", 1).to_list(200)}


@router.post("/admin/genres")
async def create_genre(body: dict, user=Depends(admin_dep)):
    count = await db.genres.count_documents({})
    g = {"id": gen_id("gen_"), "name": body["name"], "icon": body.get("icon", "Sparkle"),
         "color": body.get("color", "#E63946"), "image": body.get("image"),
         "enabled": body.get("enabled", True), "order": body.get("order", count)}
    await db.genres.insert_one(dict(g))
    return clean(g)


@router.put("/admin/genres/{gid}")
async def update_genre(gid: str, body: dict, user=Depends(admin_dep)):
    body.pop("id", None)
    await db.genres.update_one({"id": gid}, {"$set": body})
    return await db.genres.find_one({"id": gid}, {"_id": 0})


@router.delete("/admin/genres/{gid}")
async def delete_genre(gid: str, user=Depends(admin_dep)):
    await db.genres.delete_one({"id": gid})
    return {"message": "Genre deleted."}


# ---------------- Cities ----------------
@router.get("/admin/cities")
async def a_cities(user=Depends(admin_dep)):
    return {"cities": await db.cities.find({}, {"_id": 0}).sort("name", 1).to_list(300)}


@router.post("/admin/cities")
async def create_city(body: dict, user=Depends(admin_dep)):
    c = {"id": gen_id("city_"), "name": body["name"], "state": body.get("state"), "enabled": body.get("enabled", True)}
    await db.cities.insert_one(dict(c))
    return clean(c)


@router.put("/admin/cities/{cid}")
async def update_city(cid: str, body: dict, user=Depends(admin_dep)):
    body.pop("id", None)
    await db.cities.update_one({"id": cid}, {"$set": body})
    return await db.cities.find_one({"id": cid}, {"_id": 0})


@router.delete("/admin/cities/{cid}")
async def delete_city(cid: str, user=Depends(admin_dep)):
    await db.cities.delete_one({"id": cid})
    return {"message": "City deleted."}


# ---------------- Services & pricing ----------------
@router.get("/admin/services")
async def a_services(user=Depends(admin_dep)):
    return {"services": await db.services.find({}, {"_id": 0}).sort("order", 1).to_list(300)}


@router.post("/admin/services")
async def create_service(body: dict, user=Depends(admin_dep)):
    count = await db.services.count_documents({})
    cfg = await get_config()
    s = {"id": gen_id("svc_"), "name": body["name"], "category": body.get("category", "Marketing"),
         "icon": body.get("icon", "Megaphone"), "image": body.get("image"),
         "short_description": body.get("short_description", ""), "description": body.get("description", ""),
         "pricing_model": body.get("pricing_model", "fixed"), "price": float(body.get("price", 0) or 0),
         "gst_percent": float(body.get("gst_percent", cfg["gst_percent"])), "terms": body.get("terms"),
         "featured": body.get("featured", False), "active": body.get("active", True),
         "city_restrictions": body.get("city_restrictions", []), "order": body.get("order", count),
         "created_at": now_iso()}
    await db.services.insert_one(dict(s))
    await audit_log(user["id"], "service.created", "service", s["id"])
    return clean(s)


@router.put("/admin/services/{sid}")
async def update_service(sid: str, body: dict, user=Depends(admin_dep)):
    body.pop("id", None)
    await db.services.update_one({"id": sid}, {"$set": body})
    await audit_log(user["id"], "service.updated", "service", sid, list(body.keys()))
    return await db.services.find_one({"id": sid}, {"_id": 0})


@router.delete("/admin/services/{sid}")
async def delete_service(sid: str, user=Depends(admin_dep)):
    await db.services.update_one({"id": sid}, {"$set": {"active": False}})
    return {"message": "Service disabled."}


# ---------------- Config ----------------
@router.get("/admin/config")
async def a_config(user=Depends(admin_dep)):
    return await get_config()


@router.put("/admin/config")
async def a_update_config(body: dict, user=Depends(admin_dep)):
    body.pop("key", None)
    return await set_config(body, user["id"])


# ---------------- Events moderation ----------------
@router.get("/admin/events")
async def a_events(status: Optional[str] = None, user=Depends(admin_dep)):
    from event_utils import event_sold, event_capacity, event_cities
    q = {} if not status else {"status": status}
    evs = await db.events.find(q, {"_id": 0}).sort("created_at", -1).to_list(500)
    for e in evs:
        org = await db.users.find_one({"id": e.get("organizer_id")}, {"_id": 0, "password_hash": 0})
        e["organizer_name"] = (org or {}).get("name")
        e["sold"] = event_sold(e)
        e["capacity"] = event_capacity(e)
        e["cities"] = event_cities(e)
    return {"events": evs}


@router.post("/admin/events/{eid}/feature")
async def feature_event(eid: str, user=Depends(admin_dep)):
    await db.events.update_one({"id": eid}, {"$set": {"is_featured": True}})
    return {"message": "Event featured."}


@router.post("/admin/events/{eid}/unfeature")
async def unfeature_event(eid: str, user=Depends(admin_dep)):
    await db.events.update_one({"id": eid}, {"$set": {"is_featured": False}})
    return {"message": "Event unfeatured."}


@router.post("/admin/events/{eid}/unpublish")
async def a_unpublish(eid: str, user=Depends(admin_dep)):
    await db.events.update_one({"id": eid}, {"$set": {"status": "unpublished"}})
    await audit_log(user["id"], "event.moderated_unpublish", "event", eid)
    return {"message": "Event unpublished by admin."}


@router.post("/admin/events/{eid}/moderation")
async def a_moderation(eid: str, body: dict, user=Depends(admin_dep)):
    action = (body or {}).get("action")
    status = {"approve": "approved", "reject": "rejected"}.get(action)
    if not status:
        raise HTTPException(400, "Invalid action")
    await db.events.update_one({"id": eid}, {"$set": {"moderation_status": status,
                                                      "moderation.admin_override": True,
                                                      "moderation.reviewed_at": now_iso()}})
    await audit_log(user["id"], f"event.moderation_{status}", "event", eid)
    return {"message": f"Event moderation {status}.", "moderation_status": status}


# ---------------- Finance ----------------
@router.get("/admin/bookings")
async def a_bookings(user=Depends(admin_dep)):
    return {"bookings": await db.bookings.find({}, {"_id": 0}).sort("created_at", -1).to_list(1000)}


@router.get("/admin/invoices")
async def a_invoices(user=Depends(admin_dep)):
    return {"invoices": await db.invoices.find({}, {"_id": 0}).sort("created_at", -1).to_list(1000)}


# ---------------- Legal ----------------
@router.get("/admin/legal")
async def a_legal(user=Depends(admin_dep)):
    return {"docs": await db.legal_docs.find({}, {"_id": 0}).to_list(100)}


@router.put("/admin/legal/{slug}")
async def a_update_legal(slug: str, body: dict, user=Depends(admin_dep)):
    existing = await db.legal_docs.find_one({"slug": slug})
    version = round((existing or {}).get("version", 1.0) + 0.1, 1) if body.get("content") else (existing or {}).get("version", 1.0)
    updates = {"slug": slug, "title": body.get("title", (existing or {}).get("title", slug)),
               "content": body.get("content", (existing or {}).get("content", "")),
               "version": version, "effective_date": body.get("effective_date", now_iso()[:10]),
               "published": body.get("published", True), "updated_at": now_iso()}
    await db.legal_docs.update_one({"slug": slug}, {"$set": updates}, upsert=True)
    await audit_log(user["id"], "legal.updated", "legal", slug)
    return await db.legal_docs.find_one({"slug": slug}, {"_id": 0})


# ---------------- Agreement templates ----------------
@router.get("/admin/agreement-templates")
async def a_agreements(user=Depends(admin_dep)):
    return {"templates": await db.agreement_templates.find({}, {"_id": 0}).sort("created_at", -1).to_list(50)}


@router.post("/admin/agreement-templates")
async def a_create_agreement(body: dict, user=Depends(admin_dep)):
    await db.agreement_templates.update_many({}, {"$set": {"active": False}})
    tpl = {"id": gen_id("agr_"), "version": body.get("version", "2.0"), "title": body.get("title", "Organizer Agreement"),
           "content": body["content"], "active": True, "created_at": now_iso()}
    await db.agreement_templates.insert_one(dict(tpl))
    return clean(tpl)


# ---------------- Coupons ----------------
@router.get("/admin/coupons")
async def a_coupons(user=Depends(admin_dep)):
    return {"coupons": await db.coupons.find({}, {"_id": 0}).to_list(200)}


@router.post("/admin/coupons")
async def a_create_coupon(body: dict, user=Depends(admin_dep)):
    c = {"id": gen_id("cpn_"), "code": body["code"].upper(), "type": body.get("type", "percent"),
         "value": float(body["value"]), "min_amount": float(body.get("min_amount", 0)),
         "max_discount": body.get("max_discount"), "usage_limit": body.get("usage_limit"),
         "used_count": 0, "active": body.get("active", True), "description": body.get("description", ""),
         "created_at": now_iso()}
    await db.coupons.insert_one(dict(c))
    return clean(c)


@router.put("/admin/coupons/{cid}")
async def a_update_coupon(cid: str, body: dict, user=Depends(admin_dep)):
    body.pop("id", None)
    await db.coupons.update_one({"id": cid}, {"$set": body})
    return await db.coupons.find_one({"id": cid}, {"_id": 0})


# ---------------- Competitors ----------------
@router.get("/admin/competitors")
async def a_competitors(user=Depends(admin_dep)):
    return {"competitors": await db.competitors.find({}, {"_id": 0}).sort("created_at", -1).to_list(200)}


@router.post("/admin/competitors")
async def a_create_competitor(body: dict, user=Depends(admin_dep)):
    c = {"id": gen_id("cmp_"), "competitor": body["competitor"], "service": body.get("service"),
         "fee": body.get("fee"), "commission": body.get("commission"), "convenience_charge": body.get("convenience_charge"),
         "source": body.get("source"), "last_verified": body.get("last_verified", now_iso()[:10]),
         "notes": body.get("notes"), "created_at": now_iso()}
    await db.competitors.insert_one(dict(c))
    return clean(c)


@router.delete("/admin/competitors/{cid}")
async def a_delete_competitor(cid: str, user=Depends(admin_dep)):
    await db.competitors.delete_one({"id": cid})
    return {"message": "Deleted."}


# ---------------- Support / FAQs ----------------
@router.get("/admin/support-tickets")
async def a_tickets(user=Depends(admin_dep)):
    return {"tickets": await db.support_tickets.find({}, {"_id": 0}).sort("created_at", -1).to_list(500)}


@router.put("/admin/support-tickets/{tid}")
async def a_update_ticket(tid: str, body: dict, user=Depends(admin_dep)):
    upd = {"status": body.get("status", "in_progress"), "updated_at": now_iso()}
    if body.get("reply"):
        t = await db.support_tickets.find_one({"id": tid})
        msgs = (t or {}).get("messages", [])
        msgs.append({"from": "admin", "text": body["reply"], "at": now_iso()})
        upd["messages"] = msgs
    await db.support_tickets.update_one({"id": tid}, {"$set": upd})
    return await db.support_tickets.find_one({"id": tid}, {"_id": 0})


@router.get("/admin/faqs")
async def a_faqs(user=Depends(admin_dep)):
    return {"faqs": await db.faqs.find({}, {"_id": 0}).to_list(300)}


@router.post("/admin/faqs")
async def a_create_faq(body: dict, user=Depends(admin_dep)):
    f = {"id": gen_id("faq_"), "question": body["question"], "answer": body["answer"],
         "category": body.get("category", "General"), "audience": body.get("audience", "all"),
         "published": body.get("published", True), "created_at": now_iso()}
    await db.faqs.insert_one(dict(f))
    return clean(f)


@router.delete("/admin/faqs/{fid}")
async def a_delete_faq(fid: str, user=Depends(admin_dep)):
    await db.faqs.delete_one({"id": fid})
    return {"message": "FAQ deleted."}


# ---------------- CMS ----------------
@router.get("/admin/cms")
async def a_cms(user=Depends(admin_dep)):
    return await db.cms.find_one({"key": "home"}, {"_id": 0}) or {}


@router.put("/admin/cms")
async def a_update_cms(body: dict, user=Depends(admin_dep)):
    body["key"] = "home"
    await db.cms.update_one({"key": "home"}, {"$set": body}, upsert=True)
    return await db.cms.find_one({"key": "home"}, {"_id": 0})


# ---------------- Email Log ----------------
@router.get("/admin/email-logs")
async def a_email_logs(status: Optional[str] = None, kind: Optional[str] = None,
                       q: Optional[str] = None, limit: int = 200, user=Depends(admin_dep)):
    query = {}
    if status:
        query["status"] = status
    if kind:
        query["kind"] = kind
    if q:
        query["$or"] = [{"to": {"$regex": q, "$options": "i"}},
                        {"subject": {"$regex": q, "$options": "i"}},
                        {"resend_id": q}]
    logs = await db.email_logs.find(query, {"_id": 0}).sort("created_at", -1).to_list(min(max(limit, 1), 1000))
    agg = await db.email_logs.aggregate([{"$group": {"_id": "$status", "c": {"$sum": 1}}}]).to_list(50)
    stats = {(a["_id"] or "unknown"): a["c"] for a in agg}
    stats["total"] = sum(stats.values())
    kinds = await db.email_logs.distinct("kind")
    return {"logs": logs, "stats": stats, "kinds": [k for k in kinds if k]}


# ---------------- Audit ----------------
@router.get("/admin/audit-logs")
async def a_audit(user=Depends(admin_dep)):
    return {"logs": await db.audit_logs.find({}, {"_id": 0}).sort("created_at", -1).to_list(300)}


# ---------------- Ticket Checkers (global) ----------------
@router.get("/admin/checkers")
async def a_checkers(user=Depends(admin_dep)):
    return {"checkers": await db.checkers.find({}, {"_id": 0}).sort("created_at", -1).to_list(500)}


@router.post("/admin/checkers")
async def a_create_checker(body: dict, user=Depends(admin_dep)):
    event_ids = body.get("event_ids", [])
    org_id = body.get("organizer_id")
    if event_ids and not org_id:
        ev = await db.events.find_one({"id": event_ids[0]}, {"_id": 0})
        org_id = (ev or {}).get("organizer_id")
    c = {"id": gen_id("chk_"), "organizer_id": org_id, "name": body["name"].strip(),
         "email": body["email"].lower().strip(), "pin": str(body["pin"]).strip(),
         "event_ids": event_ids, "checkpoint_ids": body.get("checkpoint_ids", []),
         "active": body.get("active", True), "created_by": "admin",
         "created_at": now_iso(), "updated_at": now_iso()}
    await db.checkers.insert_one(dict(c))
    await audit_log(user["id"], "checker.created", "checker", c["id"])
    return clean(c)


@router.delete("/admin/checkers/{cid}")
async def a_delete_checker(cid: str, user=Depends(admin_dep)):
    await db.checkers.delete_one({"id": cid})
    return {"message": "Checker removed."}


# ---------------- Reviews moderation ----------------
@router.get("/admin/reviews")
async def a_reviews(status: Optional[str] = None, user=Depends(admin_dep)):
    q = {} if not status else {"status": status}
    revs = await db.reviews.find(q, {"_id": 0}).sort("created_at", -1).to_list(1000)
    for r in revs:
        e = await db.events.find_one({"id": r["event_id"]}, {"_id": 0})
        r["event_title"] = (e or {}).get("title")
        r["report_count"] = len(r.get("reports", []))
    return {"reviews": revs}


@router.post("/admin/reviews/{rid}/moderate")
async def a_moderate_review(rid: str, body: dict, user=Depends(admin_dep)):
    status = {"hide": "hidden", "publish": "published"}.get(body.get("action"))
    if not status:
        raise HTTPException(400, "Invalid action")
    r = await db.reviews.find_one({"id": rid})
    if not r:
        raise HTTPException(404, "Review not found")
    await db.reviews.update_one({"id": rid}, {"$set": {"status": status}})
    published = await db.reviews.find({"event_id": r["event_id"], "status": "published"}, {"_id": 0}).to_list(5000)
    avg = round(sum(x["rating"] for x in published) / len(published), 1) if published else 0
    await db.events.update_one({"id": r["event_id"]}, {"$set": {"rating_avg": avg, "rating_count": len(published)}})
    await audit_log(user["id"], "review.moderated", "review", rid, {"status": status})
    return {"message": f"Review {status}."}
