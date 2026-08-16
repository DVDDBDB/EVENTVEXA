import os
from datetime import date, timedelta

from core import db, gen_id, now_iso, hash_password, verify_password, logger


def img(photo_id, ar="landscape"):
    fit = "crop"
    return f"https://images.unsplash.com/photo-{photo_id}?w=1200&q=80&auto=format&fit={fit}"


def d(offset):
    return (date.today() + timedelta(days=offset)).isoformat()


def _upcoming_weekend():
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

    # ---- config ----
    if not await db.config.find_one({"key": "platform"}):
        await db.config.insert_one({"key": "platform", "brand_name": "Eventra"})

    # ---- cities ----
    if await db.cities.count_documents({}) == 0:
        await db.cities.insert_many([{"id": gen_id("city_"), "name": c, "enabled": True} for c in CITIES])

    # ---- genres ----
    if await db.genres.count_documents({}) == 0:
        await db.genres.insert_many([{"id": gen_id("gen_"), "name": n, "icon": ic, "color": col,
                                      "enabled": True, "order": i} for i, (n, ic, col) in enumerate(GENRES)])

    # ---- services ----
    if await db.services.count_documents({}) == 0:
        docs = []
        for i, (name, cat, icon, short, model, price, desc) in enumerate(SERVICES):
            docs.append({"id": gen_id("svc_"), "name": name, "category": cat, "icon": icon,
                         "short_description": short, "description": desc, "pricing_model": model,
                         "price": float(price), "gst_percent": 18.0, "featured": i in (2, 3, 6),
                         "active": True, "city_restrictions": [], "order": i, "created_at": now_iso()})
        await db.services.insert_many(docs)

    # ---- legal ----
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

    # ---- agreement template ----
    if await db.agreement_templates.count_documents({}) == 0:
        await db.agreement_templates.insert_one({
            "id": gen_id("agr_"), "version": "1.0", "title": "Eventra Organizer Agreement",
            "content": ("<h3>Eventra Organizer Agreement (v1.0)</h3>"
                        "<p>This agreement governs the relationship between the Organizer and Eventra. By signing, the Organizer agrees to:</p>"
                        "<ul><li>Provide accurate KYC, GST and PAN information.</li>"
                        "<li>Honour all confirmed bookings and stated refund policies.</li>"
                        "<li>Accept platform commission and settlement terms.</li>"
                        "<li>Comply with venue safety, tax and content regulations.</li>"
                        "<li>Allow Eventra to process payments and settle net proceeds to the verified payout account.</li></ul>"
                        "<p>Eventra reserves the right to moderate, suspend or remove events that violate these terms.</p>"),
            "active": True, "created_at": now_iso()})

    # ---- coupons ----
    if await db.coupons.count_documents({}) == 0:
        await db.coupons.insert_many([
            {"id": gen_id("cpn_"), "code": "WELCOME10", "type": "percent", "value": 10, "min_amount": 500,
             "max_discount": 200, "usage_limit": None, "used_count": 0, "active": True,
             "description": "10% off your first booking (max ₹200)", "created_at": now_iso()},
            {"id": gen_id("cpn_"), "code": "FLAT100", "type": "flat", "value": 100, "min_amount": 800,
             "max_discount": None, "usage_limit": None, "used_count": 0, "active": True,
             "description": "Flat ₹100 off on orders above ₹800", "created_at": now_iso()},
        ])

    # ---- faqs ----
    if await db.faqs.count_documents({}) == 0:
        await db.faqs.insert_many([
            {"id": gen_id("faq_"), "question": "How do I get my tickets?", "answer": "After payment, your QR M-tickets appear instantly under My Tickets and are emailed to you.", "category": "Booking", "audience": "customer", "published": True, "created_at": now_iso()},
            {"id": gen_id("faq_"), "question": "Can I cancel a booking?", "answer": "Yes, if the event allows it. Go to My Bookings and choose Cancel. Refunds follow the event's policy.", "category": "Refunds", "audience": "customer", "published": True, "created_at": now_iso()},
            {"id": gen_id("faq_"), "question": "How do I become an organizer?", "answer": "Sign up as an organizer, complete KYC, sign the agreement and get admin approval to publish events.", "category": "Organizer", "audience": "organizer", "published": True, "created_at": now_iso()},
            {"id": gen_id("faq_"), "question": "How are settlements calculated?", "answer": "Gross sales minus refunds, gateway charges, platform commission and applicable taxes equals your settlement.", "category": "Payments", "audience": "organizer", "published": True, "created_at": now_iso()},
        ])

    # ---- competitors ----
    if await db.competitors.count_documents({}) == 0:
        await db.competitors.insert_many([
            {"id": gen_id("cmp_"), "competitor": "BookMyShow", "service": "Ticketing", "fee": "₹30-50/ticket",
             "commission": "~7-10%", "convenience_charge": "Yes", "source": "Public checkout", "last_verified": now_iso()[:10],
             "notes": "Convenience fee varies by event", "created_at": now_iso()},
            {"id": gen_id("cmp_"), "competitor": "AllEvents", "service": "Listing", "fee": "Varies",
             "commission": "~5-8%", "convenience_charge": "Yes", "source": "Public site", "last_verified": now_iso()[:10],
             "notes": "Free basic listing available", "created_at": now_iso()},
        ])

    # ---- cms ----
    if not await db.cms.find_one({"key": "home"}):
        await db.cms.insert_one({"key": "home",
                                 "hero_title": "Discover events you'll love.",
                                 "shortcuts": ["Today", "Weekend", "Comedy", "Music", "Trending", "Near Me"],
                                 "support": {"phone": "+91 79000 00000", "whatsapp": "+91 79000 00000",
                                             "email": "support@eventra.example", "hours": "Mon-Sat, 10am - 7pm IST"}})

    # ---- demo customer ----
    if not await db.users.find_one({"email": "customer@eventra.example"}):
        await db.users.insert_one({
            "id": gen_id("user_"), "email": "customer@eventra.example", "password_hash": hash_password("Customer@123"),
            "role": "customer", "name": "Aarav Shah", "first_name": "Aarav", "last_name": "Shah",
            "mobile": "+919800000001", "email_verified": True, "mobile_verified": True, "google_linked": False,
            "status": "active", "rewards_balance": 100, "created_at": now_iso(), "updated_at": now_iso()})

    # ---- demo organizer + events ----
    org = await db.users.find_one({"email": "organizer@eventra.example"})
    if not org:
        org_id = gen_id("user_")
        await db.users.insert_one({
            "id": org_id, "email": "organizer@eventra.example", "password_hash": hash_password("Organizer@123"),
            "role": "organizer", "name": "Rangmanch Productions", "first_name": "Rangmanch", "last_name": "Productions",
            "mobile": "+919800000002", "email_verified": True, "mobile_verified": True, "google_linked": False,
            "status": "active", "rewards_balance": 0, "created_at": now_iso(), "updated_at": now_iso()})
        await db.organizer_profiles.insert_one({
            "id": gen_id(), "user_id": org_id, "status": "approved", "company_name": "Rangmanch Productions Pvt Ltd",
            "business_type": "Private Limited", "registered_address": "Navrangpura, Ahmedabad, Gujarat",
            "contact_email": "organizer@eventra.example", "contact_phone": "+919800000002",
            "gst_number": "24AAACR1234A1Z5", "pan_number": "AAACR1234A", "authorized_signatory": "R. Mehta",
            "gst_verified": True, "pan_verified": True, "business_verified": True,
            "verification_note": "Verified (seed)", "created_at": now_iso(), "updated_at": now_iso()})
        await db.agreements_signed.insert_one({"id": gen_id(), "user_id": org_id, "version": "1.0",
                                               "signature": "R. Mehta", "accepted": True, "signed_at": now_iso(),
                                               "signatory": "Rangmanch Productions"})
        await db.payout_accounts.insert_one({"user_id": org_id, "account_holder": "Rangmanch Productions Pvt Ltd",
                                             "account_number": "stored_securely", "account_number_masked": "••••4582",
                                             "ifsc": "HDFC0000123", "bank_name": "HDFC Bank", "status": "verified",
                                             "updated_at": now_iso()})
        await _seed_events(org_id)


def _cat(name, typ, price, qty, sold):
    return {"id": gen_id("cat_"), "name": name, "type": typ, "price": float(price),
            "quantity": qty, "sold": sold, "per_user_limit": 6}


async def _seed_events(org_id):
    wknd = _upcoming_weekend()
    events = [
        {"title": "Standup Night Live: Comedy Blast", "genre": "Comedy", "city": "Ahmedabad",
         "venue": "YMCA Club Auditorium", "banner": img("1521424159246-e4a66f267e4b"),
         "images": [img("1511671782779-c97d3d27a1d4")], "date": d(2), "featured": True,
         "desc": "An electric night of the funniest comedians in Gujarat. Non-stop laughter guaranteed with fresh sets and crowd work.",
         "tags": ["comedy", "standup", "live", "weekend"], "age": "16+",
         "cats": [_cat("Early Bird", "Early Bird", 399, 200, 150), _cat("Regular", "Regular", 599, 300, 120), _cat("VIP", "VIP", 1299, 50, 20)]},
        {"title": "Sufi Nights: Live Concert", "genre": "Music", "city": "Ahmedabad",
         "venue": "Riverfront Event Ground", "banner": img("1565035010268-a3816f98589a"),
         "images": [img("1459749411175-04bf5292ceea")], "date": wknd, "featured": True,
         "desc": "A soulful evening of Sufi and fusion music under the stars by the riverfront. Bring your friends and feel the vibe.",
         "tags": ["music", "concert", "sufi", "weekend", "night"], "age": "All ages",
         "cats": [_cat("Regular", "Regular", 799, 600, 380), _cat("Gold", "VIP", 1999, 150, 90), _cat("Group of 4", "Group", 2799, 100, 30)]},
        {"title": "Navratri Garba Utsav 2026", "genre": "Garba", "city": "Surat",
         "venue": "Vesu Party Plot", "banner": img("1603646315107-acbf16a28c6e"),
         "images": [img("1700539690091-fb8d1678f101")], "date": d(5), "featured": True,
         "desc": "The grandest Garba experience with live dhol, traditional attire and thousands of dancers. A Gujarat must-attend.",
         "tags": ["garba", "navratri", "dance", "festival"], "age": "All ages",
         "cats": [_cat("Season Pass", "Regular", 2499, 1000, 640), _cat("Daily Pass", "Regular", 499, 500, 300), _cat("VIP Lounge", "VIP", 4999, 80, 25)]},
        {"title": "Shakespeare Reimagined: Theatre", "genre": "Theatre", "city": "Mumbai",
         "venue": "Prithvi Theatre", "banner": img("1503095396549-807759245b35"),
         "images": [img("1514306191717-452ec28c7814")], "date": d(6), "featured": False,
         "desc": "A modern retelling of a Shakespeare classic by an award-winning ensemble. Powerful, moving theatre.",
         "tags": ["theatre", "drama", "play"], "age": "12+",
         "cats": [_cat("Balcony", "Regular", 499, 120, 60), _cat("Orchestra", "VIP", 999, 100, 70)]},
        {"title": "TechForward: Startup Summit", "genre": "Business", "city": "Bengaluru",
         "venue": "KTPO Convention Centre", "banner": img("1594122230689-45899d9e6f69"),
         "images": [img("1540575467063-178a50c2df87")], "date": d(9), "featured": False,
         "desc": "India's fastest-growing founders, investors and operators under one roof. Keynotes, panels and networking.",
         "tags": ["business", "startup", "conference", "networking"], "age": "18+",
         "cats": [_cat("Delegate", "Regular", 1499, 400, 210), _cat("Investor", "VIP", 4999, 100, 40)]},
        {"title": "Kids Carnival & Fun Fest", "genre": "Kids", "city": "Pune",
         "venue": "Amanora Park", "banner": img("1636717944794-858fe2fea698"),
         "images": [img("1536331014686-7c8210a64010")], "date": wknd, "featured": False,
         "desc": "A magical day of games, rides, face painting and shows for children and families. Fun for all ages.",
         "tags": ["kids", "family", "carnival", "weekend"], "age": "All ages",
         "cats": [_cat("Child Entry", "Regular", 299, 500, 220), _cat("Family Pack", "Group", 999, 200, 80)]},
        {"title": "Premier League Cricket Finals", "genre": "Sports", "city": "Ahmedabad",
         "venue": "Narendra Modi Stadium", "banner": img("1594470117722-de4b9a02ebed"),
         "images": [], "date": d(12), "featured": True,
         "desc": "Witness the electrifying finals live at the world's largest cricket stadium. Unmatched atmosphere.",
         "tags": ["sports", "cricket", "finals", "stadium"], "age": "All ages",
         "cats": [_cat("General Stand", "Regular", 999, 5000, 3200), _cat("Premium Stand", "VIP", 3999, 1000, 700), _cat("Corporate Box", "VIP", 12999, 50, 30)]},
        {"title": "Indie Music Festival", "genre": "Concert", "city": "Delhi",
         "venue": "JLN Stadium Grounds", "banner": img("1470229722913-7c0e2dbbafd3"),
         "images": [img("1533174072545-7a4b6ad7a6c3")], "date": d(1), "featured": False,
         "desc": "Two stages, twelve indie bands, food trucks and great vibes. The capital's favourite music weekend.",
         "tags": ["music", "indie", "festival", "today"], "age": "16+",
         "cats": [_cat("Early Bird", "Early Bird", 899, 800, 600), _cat("Regular", "Regular", 1299, 700, 250), _cat("VIP", "VIP", 2999, 200, 120)]},
        {"title": "Improv Comedy Workshop", "genre": "Workshops", "city": "Ahmedabad",
         "venue": "The Comedy Lab", "banner": img("1511671782779-c97d3d27a1d4"),
         "images": [], "date": d(3), "featured": False,
         "desc": "Learn the art of improv from professional comedians in this hands-on beginner-friendly workshop.",
         "tags": ["workshop", "comedy", "improv", "learn"], "age": "18+",
         "cats": [_cat("Participant", "Regular", 799, 40, 22)]},
    ]
    docs = []
    for e in events:
        docs.append({
            "id": gen_id("evt_"), "organizer_id": org_id, "title": e["title"], "description": e["desc"],
            "highlights": ["Live experience", "Great venue", "Limited seats available"],
            "banner": e["banner"], "images": e["images"], "video": None, "venue": e["venue"],
            "address": f"{e['venue']}, {e['city']}", "city": e["city"], "genre": e["genre"],
            "category": e["genre"], "age_restriction": e["age"], "tags": e["tags"],
            "terms": "Entry subject to security check. No outside food or drinks. Tickets non-transferable.",
            "faqs": [{"q": "Is re-entry allowed?", "a": "Yes, with a valid wristband."},
                     {"q": "Are tickets refundable?", "a": "As per the event refund policy."}],
            "refund_policy": "Full refund up to 48 hours before the event.",
            "cancellation_policy": "Cancellations allowed up to 24 hours before the event.",
            "is_free": False, "ticket_categories": e["cats"],
            "shows": [{"id": gen_id("show_"), "date": e["date"], "time": "19:00", "capacity": sum(c["quantity"] for c in e["cats"])}],
            "is_featured": e["featured"], "status": "published", "promo_copy": "Book now — limited seats!",
            "seo": {"title": e["title"], "description": e["desc"][:150]},
            "created_at": now_iso(), "updated_at": now_iso(), "published_at": now_iso()})
    await db.events.insert_many(docs)
    logger.info(f"Seeded {len(docs)} demo events")
