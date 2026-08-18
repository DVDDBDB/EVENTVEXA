import os
from datetime import date, timedelta

from core import db, gen_id, gen_pin, gen_code, now_iso, hash_password, verify_password, logger

SEED_VERSION = "phase4-v1"


def img(photo_id):
    return f"https://images.unsplash.com/photo-{photo_id}?w=1200&q=80&auto=format&fit=crop"


def d(offset):
    return (date.today() + timedelta(days=offset)).isoformat()


def _weekend():
    today = date.today()
    sat = today + timedelta((5 - today.weekday()) % 7)
    return sat.isoformat()


GENRES = [
    ("Comedy", "Microphone", "#E63946"), ("Music", "MusicNotes", "#1D3557"),
    ("Concert", "Guitar", "#E63946"), ("Garba", "Confetti", "#F4A261"),
    ("Theatre", "MaskHappy", "#2A9D8F"), ("Sports", "SoccerBall", "#1D3557"),
    ("Kids", "Baby", "#E76F51"), ("Workshops", "Chalkboard", "#264653"),
    ("Business", "Briefcase", "#457B9D"), ("Others", "DotsThreeCircle", "#6B6B70"),
]

CITIES = ["Ahmedabad", "Mumbai", "Delhi", "Bengaluru", "Pune", "Surat",
          "Hyderabad", "Chennai", "Kolkata", "Jaipur"]

SERVICES = [
    ("Event Listing & Online Ticketing", "Ticketing", "Ticket", "List your event and sell tickets online instantly.",
     "commission", 0, "Publish your event, manage inventory and sell M-tickets with QR entry. Platform commission applies per ticket."),
    ("QR / M-Ticketing", "Ticketing", "QrCode", "Secure QR tickets with duplicate-scan protection.",
     "per_ticket", 5, "Unique, tamper-proof QR codes per ticket with real-time validation at the gate."),
    ("Featured Homepage Listing", "Marketing", "Star", "Get premium placement on the discovery homepage.",
     "fixed", 4999, "Your event appears in the Featured carousel and top of city listings for higher visibility."),
    ("Social Media Marketing", "Marketing", "ShareNetwork", "Instagram & Facebook promotion managed for you.",
     "package", 14999, "A managed 2-week social campaign with creatives, targeting and reporting."),
    ("WhatsApp Marketing", "Marketing", "WhatsappLogo", "Reach past attendees on WhatsApp.",
     "per_attendee", 2, "Broadcast event updates and offers to opted-in audiences via WhatsApp."),
    ("Email Campaigns", "Marketing", "EnvelopeSimple", "Targeted email blasts to relevant audiences.",
     "package", 5999, "Designed email campaigns to city and interest-based subscriber lists."),
    ("AI Marketing Copilot", "Marketing", "Sparkle", "AI-written promo copy and smart pricing suggestions.",
     "subscription", 2999, "AI generates campaign copy, suggests pricing and recommends the next best action."),
    ("Gate Management & QR Scanning", "Operations", "ScanSmiley", "On-ground scanning app and staff.",
     "per_event", 7999, "Fast multi-gate QR scanning with live check-in dashboards."),
    ("Registration Desk & Staff", "Operations", "Users", "Trained on-ground staff for your event.",
     "per_day", 4999, "Professional registration desk staff for smooth attendee entry."),
    ("POS & Cashless", "Operations", "CreditCard", "Point-of-sale and cashless payments on-ground.",
     "per_event", 9999, "Cashless F&B and merchandise POS with settlement reports."),
    ("RFID / NFC Access", "Operations", "Broadcast", "RFID wristbands and turnstile-ready access.",
     "quotation", 0, "RFID/NFC access control and turnstile integration (custom quotation)."),
    ("Food & Beverage / Stall Management", "Additional", "ForkKnife", "Vendor and stall management.",
     "per_event", 6999, "Manage F&B vendors, stalls and vendor settlements."),
    ("Analytics & Smart Pricing", "Additional", "ChartLineUp", "Advanced analytics and dynamic pricing.",
     "subscription", 3999, "Deep sales analytics, category performance and AI smart-pricing."),
]


async def run_seed():
    # ---- one-time reset for the Phase-2 occurrence schema ----
    marker = await db.config.find_one({"key": "seed_version"})
    if not marker or marker.get("value") != SEED_VERSION:
        for coll in ("events", "bookings", "tickets", "invoices", "waitlists", "invites",
                     "approval_requests", "checkers", "service_orders", "ai_sessions",
                     "guests", "reviews", "likes", "wishlists", "event_coupons", "coupon_redemptions",
                     "wallet_transactions", "wa_templates"):
            await db[coll].delete_many({})
        await db.config.update_one({"key": "seed_version"}, {"$set": {"value": SEED_VERSION}}, upsert=True)
        logger.info(f"Seed reset for {SEED_VERSION}")

    # ---- admin ----
    admin_email = os.environ.get("ADMIN_EMAIL", "admin@eventra.example").lower()
    admin_pw = os.environ.get("ADMIN_PASSWORD", "Admin@12345")
    existing = await db.users.find_one({"email": admin_email})
    if not existing:
        await db.users.insert_one({
            "id": gen_id("user_"), "email": admin_email, "password_hash": hash_password(admin_pw),
            "role": "admin", "name": "Eventra Admin", "first_name": "Eventra", "last_name": "Admin",
            "email_verified": True, "mobile_verified": False, "google_linked": False, "status": "active",
            "rewards_balance": 0, "created_at": now_iso(), "updated_at": now_iso()})
    elif not verify_password(admin_pw, existing.get("password_hash") or ""):
        await db.users.update_one({"email": admin_email}, {"$set": {"password_hash": hash_password(admin_pw), "role": "admin"}})

    if not await db.config.find_one({"key": "platform"}):
        await db.config.insert_one({"key": "platform", "brand_name": "Eventra"})

    if await db.cities.count_documents({}) == 0:
        await db.cities.insert_many([{"id": gen_id("city_"), "name": c, "enabled": True} for c in CITIES])

    if await db.genres.count_documents({}) == 0:
        await db.genres.insert_many([{"id": gen_id("gen_"), "name": n, "icon": ic, "color": col,
                                      "enabled": True, "header": i < 5, "order": i} for i, (n, ic, col) in enumerate(GENRES)])

    if await db.services.count_documents({}) == 0:
        docs = []
        for i, (name, cat, icon, short, model, price, desc) in enumerate(SERVICES):
            docs.append({"id": gen_id("svc_"), "name": name, "category": cat, "icon": icon,
                         "short_description": short, "description": desc, "pricing_model": model,
                         "price": float(price), "gst_percent": 18.0, "featured": i in (2, 3, 6),
                         "active": True, "city_restrictions": [], "order": i, "created_at": now_iso()})
        await db.services.insert_many(docs)

    if await db.legal_docs.count_documents({}) == 0:
        legal = [
            ("privacy-policy", "Privacy Policy", "<p>Eventra respects your privacy. We collect only the data needed to provide ticketing, discovery and organizer services, and we protect sensitive documents (GST, PAN, bank) with encryption and role-based access.</p>"),
            ("customer-terms", "Customer Terms", "<p>By booking on Eventra you agree to event-specific refund and cancellation rules, valid ticket usage, and fair use of AI discovery features.</p>"),
            ("organizer-terms", "Organizer Terms", "<p>Organizers must complete KYC, sign the platform agreement, and comply with settlement, tax and content policies before publishing events.</p>"),
            ("refund-policy", "Refund Policy", "<p>Refunds follow each event's stated policy. Convenience fees may be non-refundable. Cancelled events are refunded in full.</p>"),
            ("cancellation-policy", "Cancellation Policy", "<p>Customers may cancel eligible bookings before the event's cancellation cut-off. Rewards earned are reversed on cancellation.</p>"),
        ]
        await db.legal_docs.insert_many([{"id": gen_id(), "slug": s, "title": t, "content": c, "version": 1.0,
                                          "effective_date": now_iso()[:10], "published": True,
                                          "updated_at": now_iso()} for s, t, c in legal])

    if await db.agreement_templates.count_documents({}) == 0:
        await db.agreement_templates.insert_one({
            "id": gen_id("agr_"), "version": "1.0", "title": "Eventra Organizer Agreement",
            "content": ("<h3>Eventra Organizer Agreement (v1.0)</h3>"
                        "<p>This agreement governs the relationship between the Organizer and Eventra. By signing, the Organizer agrees to:</p>"
                        "<ul><li>Provide accurate KYC, GST and PAN information.</li>"
                        "<li>Honour all confirmed bookings and stated refund policies.</li>"
                        "<li>Accept platform commission and settlement terms.</li>"
                        "<li>Comply with venue safety, tax and content regulations.</li></ul>"),
            "active": True, "created_at": now_iso()})

    if await db.coupons.count_documents({}) == 0:
        await db.coupons.insert_many([
            {"id": gen_id("cpn_"), "code": "WELCOME10", "type": "percent", "value": 10, "min_amount": 500,
             "max_discount": 200, "usage_limit": None, "used_count": 0, "active": True,
             "description": "10% off your first booking (max ₹200)", "created_at": now_iso()},
            {"id": gen_id("cpn_"), "code": "FLAT100", "type": "flat", "value": 100, "min_amount": 800,
             "max_discount": None, "usage_limit": None, "used_count": 0, "active": True,
             "description": "Flat ₹100 off on orders above ₹800", "created_at": now_iso()},
        ])

    if await db.faqs.count_documents({}) == 0:
        await db.faqs.insert_many([
            {"id": gen_id("faq_"), "question": "How do I get my tickets?", "answer": "After payment, your QR M-tickets appear instantly under My Tickets and are emailed to you. Open a ticket to show its full-screen QR at the gate.", "category": "Booking", "audience": "customer", "published": True, "created_at": now_iso()},
            {"id": gen_id("faq_"), "question": "Can I cancel a booking?", "answer": "Yes, if the event allows it. Go to My Bookings and choose Cancel. Refunds follow the event's policy and rewards are reversed.", "category": "Refunds", "audience": "customer", "published": True, "created_at": now_iso()},
            {"id": gen_id("faq_"), "question": "What are checkpoints on my ticket?", "answer": "Some events have multiple access points like Entry, Dinner and VIP Lounge. Your ticket category decides which checkpoints you can access — shown as badges on your ticket.", "category": "Tickets", "audience": "customer", "published": True, "created_at": now_iso()},
            {"id": gen_id("faq_"), "question": "How do invite-only and RSVP events work?", "answer": "Invite-only shows need a private invite link. RSVP shows let you confirm attendance, and approval shows need the organizer to approve your request first.", "category": "Booking", "audience": "customer", "published": True, "created_at": now_iso()},
            {"id": gen_id("faq_"), "question": "How do I become an organizer?", "answer": "Sign up as an organizer, complete KYC, sign the agreement and get admin approval to publish events.", "category": "Organizer", "audience": "organizer", "published": True, "created_at": now_iso()},
            {"id": gen_id("faq_"), "question": "How do ticket checkers work?", "answer": "From your dashboard, add checkers with a name, email and PIN, and assign them to events and checkpoints. They sign in at the Checker portal with email+PIN or your event's shared code+PIN and scan QR tickets.", "category": "Operations", "audience": "organizer", "published": True, "created_at": now_iso()},
        ])

    if await db.competitors.count_documents({}) == 0:
        await db.competitors.insert_many([
            {"id": gen_id("cmp_"), "competitor": "BookMyShow", "service": "Ticketing", "fee": "₹30-50/ticket",
             "commission": "~7-10%", "convenience_charge": "Yes", "source": "Public checkout", "last_verified": now_iso()[:10],
             "notes": "Convenience fee varies by event", "created_at": now_iso()},
        ])

    if not await db.cms.find_one({"key": "home"}):
        await db.cms.insert_one({"key": "home", "hero_title": "Discover events you'll love.",
                                 "shortcuts": ["Today", "Weekend", "Comedy", "Music", "Trending", "Near Me"],
                                 "support": {"phone": "+91 79000 00000", "whatsapp": "+91 79000 00000",
                                             "email": "support@eventra.example", "hours": "Mon-Sat, 10am - 7pm IST"}})

    # ---- demo customer (mobile set for mobile-OTP demo) ----
    if not await db.users.find_one({"email": "customer@eventra.example"}):
        await db.users.insert_one({
            "id": gen_id("user_"), "email": "customer@eventra.example", "password_hash": hash_password("Customer@123"),
            "role": "customer", "name": "Aarav Shah", "first_name": "Aarav", "last_name": "Shah",
            "mobile": "+919800000001", "email_verified": True, "mobile_verified": True, "google_linked": False,
            "status": "active", "rewards_balance": 100, "created_at": now_iso(), "updated_at": now_iso()})

    # ---- demo organizer ----
    org = await db.users.find_one({"email": "organizer@eventra.example"})
    if not org:
        org_id = gen_id("user_")
        await db.users.insert_one({
            "id": org_id, "email": "organizer@eventra.example", "password_hash": hash_password("Organizer@123"),
            "role": "organizer", "name": "Rangmanch Productions", "first_name": "Rangmanch", "last_name": "Productions",
            "mobile": "+919800000002", "email_verified": True, "mobile_verified": True, "google_linked": False,
            "status": "active", "rewards_balance": 0, "wallet_balance": 500.0, "created_at": now_iso(), "updated_at": now_iso()})
        await db.organizer_profiles.insert_one({
            "id": gen_id(), "user_id": org_id, "status": "approved", "company_name": "Rangmanch Productions Pvt Ltd",
            "business_type": "Private Limited", "registered_address": "Navrangpura, Ahmedabad, Gujarat",
            "contact_email": "organizer@eventra.example", "contact_phone": "+919800000002",
            "gst_number": "24AAACR1234A1Z5", "pan_number": "AAACR1234A", "authorized_signatory": "R. Mehta",
            "gst_verified": True, "pan_verified": True, "business_verified": True, "mobile_verified": True,
            "mobile": "+919800000002",
            "verification_note": "Verified (seed)", "created_at": now_iso(), "updated_at": now_iso()})
        await db.agreements_signed.insert_one({"id": gen_id(), "user_id": org_id, "version": "1.0",
                                               "signature": "R. Mehta", "accepted": True, "signed_at": now_iso(),
                                               "signatory": "Rangmanch Productions"})
        await db.payout_accounts.insert_one({"user_id": org_id, "account_holder": "Rangmanch Productions Pvt Ltd",
                                             "account_number": "stored_securely", "account_number_masked": "••••4582",
                                             "ifsc": "HDFC0000123", "bank_name": "HDFC Bank", "status": "verified",
                                             "updated_at": now_iso()})
    else:
        org_id = org["id"]

    # ensure Phase-4 fields on the demo organizer
    org_doc = await db.users.find_one({"id": org_id}, {"_id": 0})
    if org_doc.get("wallet_balance") is None:
        await db.users.update_one({"id": org_id}, {"$set": {"wallet_balance": 500.0}})
    await db.organizer_profiles.update_one({"user_id": org_id},
                                           {"$set": {"mobile_verified": True, "mobile": "+919800000002"}})

    # ---- events (seed if empty) ----
    if await db.events.count_documents({}) == 0:
        events = await _seed_events(org_id)
        # demo checker on the multi-checkpoint concert
        concert = next((e for e in events if "Sufi" in e["title"]), events[0])
        if await db.checkers.count_documents({}) == 0:
            await db.checkers.insert_one({
                "id": gen_id("chk_"), "organizer_id": org_id, "name": "Gate Team A",
                "email": "checker@eventra.example", "pin": "1234",
                "event_ids": [concert["id"]], "checkpoint_ids": [], "active": True,
                "created_by": "seed", "created_at": now_iso(), "updated_at": now_iso()})
        await _seed_phase3(org_id, events)


def _cat(name, typ, price, qty, sold, cp_ids, per_user=6, per_txn=6, low=15, waitlist=False):
    return {"id": gen_id("cat_"), "name": name, "type": typ, "price": float(price), "quantity": qty,
            "sold": sold, "per_user_limit": per_user, "per_txn_limit": per_txn,
            "low_stock_threshold": low, "waitlist_enabled": waitlist, "checkpoint_ids": cp_ids}


async def _seed_events(org_id):
    wknd = _weekend()
    docs = []

    def build(title, genre, banner, images, desc, tags, age, featured, checkpoint_names, occ_specs):
        cps = [{"id": gen_id("cp_"), "name": n, "order": i} for i, n in enumerate(checkpoint_names)]
        cp_ids = [c["id"] for c in cps]

        def cp(idxs):
            return [cp_ids[i] for i in idxs] if idxs is not None else list(cp_ids)

        occurrences = []
        for spec in occ_specs:
            cats = []
            for c in spec["cats"]:
                cats.append(_cat(c["name"], c.get("type", "Regular"), c["price"], c["qty"], c["sold"],
                                 cp(c.get("cp")), c.get("per_user", 6), c.get("per_txn", 6),
                                 c.get("low", 15), c.get("waitlist", False)))
            occurrences.append({
                "id": gen_id("occ_"), "label": spec.get("label", ""), "date": spec["date"],
                "time": spec.get("time", "19:00"), "venue": spec["venue"], "address": f"{spec['venue']}, {spec['city']}",
                "city": spec["city"], "status": "scheduled", "mode": spec.get("mode", "public"),
                "requires_payment": spec.get("requires_payment", True), "is_free": spec.get("is_free", False),
                "on_sale": spec.get("on_sale", True), "ticket_categories": cats})
        return {
            "id": gen_id("evt_"), "organizer_id": org_id, "title": title, "description": desc,
            "highlights": ["Live experience", "Great venue", "Limited seats available"],
            "banner": banner, "images": images, "video": None, "genre": genre, "category": genre,
            "age_restriction": age, "tags": tags,
            "terms": "Entry subject to security check. No outside food or drinks. Tickets non-transferable.",
            "faqs": [{"q": "Is re-entry allowed?", "a": "Yes, with a valid wristband."},
                     {"q": "Are tickets refundable?", "a": "As per the event refund policy."}],
            "refund_policy": "Full refund up to 48 hours before the event.",
            "cancellation_policy": "Cancellations allowed up to 24 hours before the event.",
            "checkpoints": cps, "occurrences": occurrences, "is_featured": featured, "status": "published",
            "moderation_status": "approved",
            "promo_copy": "Book now — limited seats!", "seo": {"title": title, "description": desc[:150]},
            "checkin_code": gen_code(6), "checkin_pin": gen_pin(4),
            "created_at": now_iso(), "updated_at": now_iso(), "published_at": now_iso()}

    docs.append(build(
        "Standup Comedy Tour: Live", "Comedy", img("1521424159246-e4a66f267e4b"), [img("1511671782779-c97d3d27a1d4")],
        "A national tour of Gujarat's funniest comedians. Same show, two cities — pick your date and venue.",
        ["comedy", "standup", "tour", "weekend"], "16+", True, ["Entry", "VIP Lounge"],
        [{"label": "Ahmedabad Show", "city": "Ahmedabad", "venue": "YMCA Club Auditorium", "date": d(2),
          "cats": [{"name": "Early Bird", "type": "Early Bird", "price": 399, "qty": 200, "sold": 200, "cp": [0], "waitlist": True},
                   {"name": "Regular", "type": "Regular", "price": 599, "qty": 300, "sold": 120, "cp": [0]},
                   {"name": "VIP", "type": "VIP", "price": 1299, "qty": 50, "sold": 20, "cp": [0, 1], "per_user": 4}]},
         {"label": "Mumbai Show", "city": "Mumbai", "venue": "The Habitat, Khar", "date": d(4),
          "cats": [{"name": "Regular", "type": "Regular", "price": 699, "qty": 250, "sold": 90, "cp": [0]},
                   {"name": "VIP", "type": "VIP", "price": 1499, "qty": 40, "sold": 12, "cp": [0, 1]}]}]))

    docs.append(build(
        "Sufi Nights: Live Concert", "Music", img("1565035010268-a3816f98589a"), [img("1459749411175-04bf5292ceea")],
        "A soulful evening of Sufi and fusion music by the riverfront. Choose Regular, Gold (with dinner) or Platinum (VIP lounge).",
        ["music", "concert", "sufi", "weekend", "night"], "All ages", True, ["Entry", "Dinner", "VIP Lounge"],
        [{"city": "Ahmedabad", "venue": "Riverfront Event Ground", "date": wknd,
          "cats": [{"name": "Regular", "type": "Regular", "price": 799, "qty": 600, "sold": 380, "cp": [0]},
                   {"name": "Gold (+Dinner)", "type": "VIP", "price": 1999, "qty": 150, "sold": 90, "cp": [0, 1]},
                   {"name": "Platinum", "type": "VIP", "price": 3499, "qty": 60, "sold": 25, "cp": [0, 1, 2], "per_user": 4}]}]))

    docs.append(build(
        "Navratri Garba Utsav 2026", "Garba", img("1603646315107-acbf16a28c6e"), [img("1700539690091-fb8d1678f101")],
        "The grandest Garba experience with live dhol and thousands of dancers — across two nights.",
        ["garba", "navratri", "dance", "festival"], "All ages", True, ["Entry"],
        [{"label": "Night 1", "city": "Surat", "venue": "Vesu Party Plot", "date": d(5),
          "cats": [{"name": "Daily Pass", "type": "Regular", "price": 499, "qty": 500, "sold": 300, "cp": None},
                   {"name": "VIP Lounge", "type": "VIP", "price": 4999, "qty": 80, "sold": 25, "cp": None}]},
         {"label": "Night 2", "city": "Surat", "venue": "Vesu Party Plot", "date": d(6),
          "cats": [{"name": "Daily Pass", "type": "Regular", "price": 499, "qty": 500, "sold": 210, "cp": None},
                   {"name": "VIP Lounge", "type": "VIP", "price": 4999, "qty": 80, "sold": 18, "cp": None}]}]))

    docs.append(build(
        "TechForward: Startup Summit", "Business", img("1594122230689-45899d9e6f69"), [img("1540575467063-178a50c2df87")],
        "India's fastest-growing founders and investors under one roof. Attendance is by organizer approval.",
        ["business", "startup", "conference", "networking"], "18+", False, ["Entry"],
        [{"city": "Bengaluru", "venue": "KTPO Convention Centre", "date": d(9), "mode": "approval", "requires_payment": True,
          "cats": [{"name": "Delegate", "type": "Regular", "price": 1499, "qty": 400, "sold": 210, "cp": None},
                   {"name": "Investor", "type": "VIP", "price": 4999, "qty": 100, "sold": 40, "cp": None}]}]))

    docs.append(build(
        "Midnight Gala (Invite Only)", "Concert", img("1470229722913-7c0e2dbbafd3"), [img("1533174072545-7a4b6ad7a6c3")],
        "An exclusive, invite-only night. Accessible only through a private invite link — complimentary for invitees.",
        ["exclusive", "gala", "invite", "night"], "21+", False, ["Entry", "VIP Lounge"],
        [{"city": "Mumbai", "venue": "The Terrace, Bandra", "date": d(7), "mode": "invite_only",
          "requires_payment": False, "is_free": True,
          "cats": [{"name": "Invitee", "type": "VIP", "price": 0, "qty": 120, "sold": 30, "cp": None, "per_user": 2}]}]))

    docs.append(build(
        "Kids Carnival & Fun Fest", "Kids", img("1636717944794-858fe2fea698"), [img("1536331014686-7c8210a64010")],
        "A magical day of games, rides and shows for families. Free entry — just RSVP to confirm your spot.",
        ["kids", "family", "carnival", "weekend"], "All ages", False, ["Entry"],
        [{"city": "Pune", "venue": "Amanora Park", "date": wknd, "is_free": True,
          "cats": [{"name": "Family RSVP", "type": "Regular", "price": 0, "qty": 500, "sold": 220, "cp": None, "per_user": 6}]}]))

    docs.append(build(
        "Premier League Cricket Finals", "Sports", img("1594470117722-de4b9a02ebed"), [],
        "Witness the electrifying finals live at the world's largest cricket stadium.",
        ["sports", "cricket", "finals", "stadium"], "All ages", True, ["Entry"],
        [{"city": "Ahmedabad", "venue": "Narendra Modi Stadium", "date": d(12),
          "cats": [{"name": "General Stand", "type": "Regular", "price": 999, "qty": 5000, "sold": 3200, "cp": None},
                   {"name": "Premium Stand", "type": "VIP", "price": 3999, "qty": 1000, "sold": 700, "cp": None},
                   {"name": "Corporate Box", "type": "VIP", "price": 12999, "qty": 50, "sold": 30, "cp": None, "per_user": 10}]}]))

    docs.append(build(
        "Indie Music Festival", "Concert", img("1470229722913-7c0e2dbbafd3"), [img("1533174072545-7a4b6ad7a6c3")],
        "Two stages, twelve indie bands, food trucks and great vibes. The capital's favourite music weekend.",
        ["music", "indie", "festival", "today"], "16+", False, ["Entry", "Backstage"],
        [{"city": "Delhi", "venue": "JLN Stadium Grounds", "date": d(1),
          "cats": [{"name": "Early Bird", "type": "Early Bird", "price": 899, "qty": 800, "sold": 600, "cp": [0]},
                   {"name": "Regular", "type": "Regular", "price": 1299, "qty": 700, "sold": 250, "cp": [0]},
                   {"name": "VIP + Backstage", "type": "VIP", "price": 2999, "qty": 200, "sold": 120, "cp": [0, 1]}]}]))

    docs.append(build(
        "Improv Comedy Workshop", "Workshops", img("1511671782779-c97d3d27a1d4"), [],
        "Learn improv from professional comedians in this hands-on, beginner-friendly workshop. RSVP + pay to reserve.",
        ["workshop", "comedy", "improv", "learn"], "18+", False, ["Entry"],
        [{"city": "Ahmedabad", "venue": "The Comedy Lab", "date": d(3), "requires_payment": True,
          "cats": [{"name": "Participant", "type": "Regular", "price": 799, "qty": 40, "sold": 22, "cp": None, "per_user": 2}]}]))

    await db.events.insert_many([dict(e) for e in docs])
    logger.info(f"Seeded {len(docs)} demo events (occurrence schema)")
    return docs


async def _seed_phase3(org_id, docs):
    """Private RSVP + invite guests, event coupon, reviews, coming-soon (wishlist) demo."""
    coupon_exp = (date.today() + timedelta(days=7)).isoformat() + "T23:59:59"

    # Private RSVP birthday event (hidden guest-list)
    bday_occ = gen_id("occ_")
    bday = {
        "id": gen_id("evt_"), "organizer_id": org_id, "title": "Aarav's 30th Birthday Bash",
        "description": "A private birthday celebration — RSVP only for family and close friends.",
        "highlights": ["Dinner & drinks", "Live DJ", "Midnight cake"], "banner": img("1530103862676-de8c9debad1d"),
        "images": [], "video": None, "genre": "Others", "category": "Others", "age_restriction": "All ages",
        "tags": ["private", "birthday", "rsvp"], "terms": "Private event. RSVP required.",
        "faqs": [], "refund_policy": None, "cancellation_policy": None,
        "checkpoints": [{"id": gen_id("cp_"), "name": "Entry", "order": 0}],
        "occurrences": [{"id": bday_occ, "label": "", "date": d(8), "time": "19:30", "venue": "The Grand Ballroom",
                         "address": "The Grand Ballroom, Ahmedabad", "city": "Ahmedabad", "status": "scheduled",
                         "mode": "rsvp", "requires_payment": False, "is_free": True, "on_sale": True, "ticket_categories": []}],
        "rsvp_questions": [
            {"id": "party_size", "label": "How many people are attending?", "type": "number", "options": [], "required": True},
            {"id": "meal", "label": "Meal preference", "type": "select", "options": ["Veg", "Non-veg", "Jain"], "required": False},
            {"id": "song", "label": "Any song request for the DJ?", "type": "text", "options": [], "required": False}],
        "invitation_template": {"subject": "You're invited to Aarav's 30th!",
                                "message": "Hi {name}, you're invited to Aarav's 30th Birthday Bash on " + d(8) + " at The Grand Ballroom. Please RSVP!"},
        "is_featured": False, "status": "published", "promo_copy": "", "seo": {},
        "moderation_status": "approved",
        "checkin_code": gen_code(6), "checkin_pin": gen_pin(4), "rating_avg": 0, "rating_count": 0,
        "created_at": now_iso(), "updated_at": now_iso(), "published_at": now_iso()}
    await db.events.insert_one(dict(bday))
    for name, mob, em, st, ans in [
        ("Priya Patel", "+919820000011", "priya@example.com", "attending", {"party_size": 2, "meal": "Veg"}),
        ("Rahul Mehta", "+919820000012", "rahul@example.com", "maybe", {}),
        ("Sana Khan", "+919820000013", "sana@example.com", None, None),
        ("Vikram Rao", "+919820000014", "vikram@example.com", "not_attending", {})]:
        resp = {"status": st, "custom_answers": ans or {}, "responded_at": now_iso()} if st else None
        await db.guests.insert_one({"id": gen_id("gst_"), "organizer_id": org_id, "event_id": bday["id"],
                                    "occurrence_id": bday_occ, "name": name, "mobile": mob, "email": em,
                                    "token": gen_id() + gen_id()[:6], "invite_status": "responded" if st else "sent",
                                    "response": resp, "sent_at": now_iso(), "created_at": now_iso(), "updated_at": now_iso()})

    # Invite-only Gala: add template + guests
    gala = next((e for e in docs if "Gala" in e["title"]), None)
    if gala:
        gocc = gala["occurrences"][0]["id"]
        await db.events.update_one({"id": gala["id"]}, {"$set": {
            "invitation_template": {"subject": "Your exclusive invitation",
                                    "message": "Hi {name}, you're personally invited to the Midnight Gala. Please confirm your spot."},
            "rsvp_questions": [{"id": "party_size", "label": "Number attending", "type": "number", "options": [], "required": True}]}})
        for name, mob, em in [("Ananya Iyer", "+919820000021", "ananya@example.com"),
                              ("Karan Singh", "+919820000022", "karan@example.com")]:
            await db.guests.insert_one({"id": gen_id("gst_"), "organizer_id": org_id, "event_id": gala["id"],
                                        "occurrence_id": gocc, "name": name, "mobile": mob, "email": em,
                                        "token": gen_id() + gen_id()[:6], "invite_status": "sent", "response": None,
                                        "sent_at": now_iso(), "created_at": now_iso(), "updated_at": now_iso()})

    # Event coupon for Sufi Nights + reviews
    sufi = next((e for e in docs if "Sufi" in e["title"]), None)
    if sufi:
        await db.event_coupons.insert_one({"id": gen_id("ecp_"), "organizer_id": org_id, "event_id": sufi["id"],
                                           "code": "SUFI20", "discount_type": "percent", "value": 20, "categories": [],
                                           "min_amount": 0, "max_discount": 500, "usage_limit": 100, "per_user_limit": 2,
                                           "starts_at": None, "expires_at": coupon_exp, "active": True, "used_count": 0,
                                           "created_at": now_iso(), "updated_at": now_iso()})
        for name, rating, text in [("Aarav Shah", 5, "Magical evening — the Platinum lounge was worth it!"),
                                   ("Meera Joshi", 4, "Great music and atmosphere by the riverfront.")]:
            await db.reviews.insert_one({"id": gen_id("rev_"), "event_id": sufi["id"], "user_id": gen_id("user_"),
                                         "user_name": name, "rating": rating, "text": text, "status": "published",
                                         "reports": [], "created_at": now_iso(), "updated_at": now_iso()})
        await db.events.update_one({"id": sufi["id"]}, {"$set": {"rating_avg": 4.5, "rating_count": 2}})

    # Coming-soon event (tickets not yet on sale) for wishlist / notify-me
    soon_occ = gen_id("occ_")
    soon = {
        "id": gen_id("evt_"), "organizer_id": org_id, "title": "Arijit Singh Live — India Tour",
        "description": "The wait is almost over. Tickets open soon — add to your wishlist to be notified first.",
        "highlights": ["Full live band", "2.5 hour set"], "banner": img("1493225457124-a3eb161ffa5f"),
        "images": [], "video": None, "genre": "Concert", "category": "Concert", "age_restriction": "All ages",
        "tags": ["concert", "coming soon", "music"], "terms": "Tickets on sale soon.",
        "faqs": [], "refund_policy": None, "cancellation_policy": None,
        "checkpoints": [{"id": gen_id("cp_"), "name": "Entry", "order": 0}],
        "occurrences": [{"id": soon_occ, "label": "", "date": d(40), "time": "19:00", "venue": "DY Patil Stadium",
                         "address": "DY Patil Stadium, Mumbai", "city": "Mumbai", "status": "scheduled", "mode": "public",
                         "requires_payment": True, "is_free": False, "on_sale": False,
                         "ticket_categories": [_cat("General", "Regular", 1999, 5000, 0, [], 6, 6, 100, True)]}],
        "rsvp_questions": [], "invitation_template": {}, "is_featured": True, "status": "published",
        "moderation_status": "approved",
        "promo_copy": "Coming soon!", "seo": {}, "checkin_code": gen_code(6), "checkin_pin": gen_pin(4),
        "rating_avg": 0, "rating_count": 0, "created_at": now_iso(), "updated_at": now_iso(), "published_at": now_iso()}
    soon["occurrences"][0]["ticket_categories"][0]["checkpoint_ids"] = [soon["checkpoints"][0]["id"]]
    await db.events.insert_one(dict(soon))
    logger.info("Seeded Phase 3 demo data (RSVP guests, invite guests, coupon, reviews, coming-soon)")
