import os
import json
import logging

from emergentintegrations.llm.chat import LlmChat, UserMessage
from event_utils import event_min_price, event_dates, event_cities
from datetime import datetime, timezone


def _today():
    return datetime.now(timezone.utc).date().isoformat()

logger = logging.getLogger("eventra.ai")

AI_MODEL = os.environ.get("AI_MODEL", "gemini-3-flash-preview")
AI_PROVIDER = os.environ.get("AI_PROVIDER", "gemini")


def _api_key():
    return os.environ.get("GEMINI_API_KEY") or os.environ.get("EMERGENT_LLM_KEY")


def _chat(session_id: str, system: str) -> LlmChat:
    return LlmChat(api_key=_api_key(), session_id=session_id, system_message=system).with_model(AI_PROVIDER, AI_MODEL)


def _extract_json(text: str):
    if not text:
        return None
    t = text.strip()
    if t.startswith("```"):
        t = t.strip("`")
        if t.lower().startswith("json"):
            t = t[4:]
    a, b = t.find("{"), t.rfind("}")
    a2, b2 = t.find("["), t.rfind("]")
    if a != -1 and b != -1 and (a < a2 or a2 == -1):
        frag = t[a:b + 1]
    elif a2 != -1 and b2 != -1:
        frag = t[a2:b2 + 1]
    else:
        frag = t
    try:
        return json.loads(frag)
    except Exception:
        try:
            return json.loads(t)
        except Exception:
            return None


async def _json_complete(session_id: str, system: str, prompt: str):
    try:
        chat = _chat(session_id, system + "\nAlways reply with ONLY valid JSON, no markdown, no prose.")
        resp = await chat.send_message(UserMessage(text=prompt))
        return _extract_json(resp)
    except Exception as e:
        logger.error(f"AI json error: {e}")
        return None


async def _text_complete(session_id: str, system: str, prompt: str):
    try:
        chat = _chat(session_id, system)
        return await chat.send_message(UserMessage(text=prompt))
    except Exception as e:
        logger.error(f"AI text error: {e}")
        return None


# ---------------- Customer: find events ----------------
async def find_events(query: str, city: str, candidates: list, session_id: str):
    slim = [{
        "id": e["id"], "title": e["title"], "genre": e.get("genre"),
        "city": ", ".join(event_cities(e)) or e.get("city"),
        "date": (event_dates(e) or [None])[0], "min_price": event_min_price(e),
        "tags": e.get("tags", []), "summary": (e.get("description") or "")[:160],
    } for e in candidates]
    system = ("You are EventVexa's AI event discovery assistant for India. You ONLY recommend events from the "
              "provided list. NEVER invent events, prices or dates. Understand city, date, genre, budget, mood, "
              "occasion, group and family/age suitability from the user's message.")
    prompt = (f"User city: {city}\nUser request: {query}\n\nAvailable events (JSON):\n{json.dumps(slim)}\n\n"
              "Return JSON: {\"reply\": short friendly message (max 40 words), "
              "\"event_ids\": [ids of best matches, most relevant first, max 8], "
              "\"filters\": {\"genre\":..,\"budget\":..,\"date\":..}}")
    data = await _json_complete(session_id, system, prompt)
    if not data or "event_ids" not in data:
        # fallback keyword filter
        q = (query or "").lower()
        ids = [e["id"] for e in candidates if any(w in (e["title"] + " " + (e.get("genre") or "") + " " + " ".join(e.get("tags", []))).lower() for w in q.split() if len(w) > 2)]
        return {"reply": f"Here are events I found in {city}." if ids else "I couldn't find an exact match, but here are events in your city.",
                "event_ids": ids[:8] or [e["id"] for e in candidates[:6]], "filters": {}}
    valid = {e["id"] for e in candidates}
    data["event_ids"] = [i for i in data.get("event_ids", []) if i in valid][:8]
    if not data["event_ids"]:
        data["event_ids"] = [e["id"] for e in candidates[:6]]
    return data


# ---------------- Organizer: create event draft ----------------
async def create_event_draft(prompt: str, genres: list, cities: list, session_id: str):
    system = ("You are EventVexa's AI event creation assistant for India. Generate a complete, professional event "
              "draft from the organizer's request. Use Indian context and INR pricing.")
    user = (f"Available genres: {genres}\nKnown cities: {cities}\n\nOrganizer request: {prompt}\n\n"
            "Return JSON: {\"title\":..,\"description\":..(120-200 words),\"highlights\":[3-5 strings],"
            "\"genre\": one of genres,\"category\":..,\"tags\":[5-8],\"city\":..,\"venue\":..(or null),"
            "\"suggested_date\":YYYY-MM-DD or null,\"capacity\": int,\"age_restriction\":..,"
            "\"faqs\":[{\"q\":..,\"a\":..}] (3),"
            "\"ticket_categories\":[{\"name\":..,\"type\":Early Bird|Regular|VIP|Group,\"price\":int,\"quantity\":int}],"
            "\"terms\":..,\"promo_copy\":..(1-2 lines),\"seo\":{\"title\":..,\"description\":..},"
            "\"missing_fields\":[fields you still need from organizer]}")
    data = await _json_complete(session_id, system, user)
    if not data or "title" not in data:
        return {
            "title": (prompt[:60] or "New Event").strip().title(),
            "description": f"An exciting event. {prompt}",
            "highlights": ["Live experience", "Great venue", "Limited seats"],
            "genre": (genres[0] if genres else "Others"),
            "category": "General", "tags": ["event", "live"], "city": (cities[0] if cities else "Ahmedabad"),
            "venue": None, "suggested_date": None, "capacity": 500, "age_restriction": "All ages",
            "faqs": [{"q": "Are tickets refundable?", "a": "As per the event refund policy."}],
            "ticket_categories": [{"name": "Regular", "type": "Regular", "price": 499, "quantity": 400},
                                  {"name": "VIP", "type": "VIP", "price": 999, "quantity": 100}],
            "terms": "Standard event terms apply.", "promo_copy": "Book your tickets now!",
            "seo": {"title": "Event", "description": "Book now"}, "missing_fields": ["date", "venue"],
        }
    return data


# ---------------- Organizer: AI package builder ----------------
async def build_package_questions(context: dict, services: list, session_id: str):
    system = ("You are EventVexa's AI Event Package advisor. Ask 3-7 concise questions to recommend the best mix of "
              "platform services. Prefer selectable answers over typing.")
    user = (f"Event context: {json.dumps(context)}\nAvailable service categories: "
            f"{sorted(set(s['category'] for s in services))}\n\n"
            "Return JSON: {\"intro\": short line, \"questions\":[{\"id\":slug,\"text\":..,"
            "\"help\":simple explanation,\"type\":single|multi|number|budget,"
            "\"options\":[{\"label\":..,\"value\":..}] (for single/multi; empty for number/budget),"
            "\"recommended\": a sensible default value}]}. Keep questions <=6.")
    data = await _json_complete(session_id, system, user)
    if not data or "questions" not in data:
        return {"intro": "Let's build the best package for your event.",
                "questions": [
                    {"id": "goal", "text": "What is your top priority?", "help": "What matters most for this event.",
                     "type": "single", "options": [{"label": "Maximum ticket sales", "value": "sales"},
                                                    {"label": "Brand & awareness", "value": "brand"},
                                                    {"label": "Smooth operations", "value": "ops"}], "recommended": "sales"},
                    {"id": "budget", "text": "What is your marketing budget (₹)?", "help": "Approximate spend for promotion & services.",
                     "type": "budget", "options": [], "recommended": 25000},
                    {"id": "channels", "text": "Which channels do you want?", "help": "Pick all that apply.",
                     "type": "multi", "options": [{"label": "Social media", "value": "social"},
                                                  {"label": "WhatsApp", "value": "whatsapp"},
                                                  {"label": "Email", "value": "email"},
                                                  {"label": "Featured listing", "value": "featured"}], "recommended": ["social", "whatsapp"]},
                    {"id": "onground", "text": "Do you need on-ground operations?", "help": "Gate/QR scanning, staff, POS.",
                     "type": "single", "options": [{"label": "Yes", "value": "yes"}, {"label": "No", "value": "no"}], "recommended": "yes"},
                ]}
    return data


async def question_help(question: dict, context: dict, kind: str, session_id: str):
    system = "You are EventVexa's helpful AI advisor. Be concise and simple."
    if kind == "explain":
        prompt = f"Explain this question simply in 2 sentences for an event organizer: {question.get('text')}. Context: {json.dumps(context)}"
    else:
        prompt = f"Recommend the best answer for: {question.get('text')} with options {question.get('options')}. Context: {json.dumps(context)}. Reply in 1-2 sentences and clearly state the recommended value."
    txt = await _text_complete(session_id, system, prompt)
    return txt or (question.get("help") or "This helps us tailor the right services for your event.")


async def build_packages(context: dict, answers: dict, services: list, session_id: str):
    slim = [{"id": s["id"], "name": s["name"], "category": s["category"], "price": s.get("price", 0),
             "pricing_model": s.get("pricing_model"), "gst_percent": s.get("gst_percent", 18)} for s in services if s.get("active", True)]
    system = ("You are EventVexa's AI package builder. Create 3 tiers (Essential, Recommended, Premium) using ONLY the "
              "provided services and their real ids/prices. NEVER invent services or prices.")
    user = (f"Event context: {json.dumps(context)}\nOrganizer answers: {json.dumps(answers)}\n"
            f"Available services (JSON): {json.dumps(slim)}\n\n"
            "Return JSON: {\"packages\":[{\"tier\":Essential|Recommended|Premium,\"summary\":one line,"
            "\"items\":[{\"service_id\":..,\"quantity\":int,\"reason\":short}]}]}. "
            "Essential=minimum useful, Recommended=best balance, Premium=comprehensive.")
    data = await _json_complete(session_id, system, user)
    valid = {s["id"]: s for s in slim}
    packages = []
    raw = (data or {}).get("packages") if data else None
    if not raw:
        # rule-based fallback
        by_cat = {}
        for s in slim:
            by_cat.setdefault(s["category"], []).append(s)
        def pick(cats):
            items = []
            for c in cats:
                for s in by_cat.get(c, [])[:2]:
                    items.append({"service_id": s["id"], "quantity": 1, "reason": f"Boosts {c.lower()}"})
            return items
        raw = [
            {"tier": "Essential", "summary": "Core listing & ticketing", "items": pick(["Ticketing"])},
            {"tier": "Recommended", "summary": "Balanced sales & marketing", "items": pick(["Ticketing", "Marketing"])},
            {"tier": "Premium", "summary": "Full-scale sales, marketing & operations", "items": pick(["Ticketing", "Marketing", "Operations"])},
        ]
    for pkg in raw:
        items, subtotal, gst_total = [], 0.0, 0.0
        for it in pkg.get("items", []):
            sid = it.get("service_id")
            if sid not in valid:
                continue
            s = valid[sid]
            qty = max(1, int(it.get("quantity", 1)))
            line = float(s.get("price") or 0) * qty
            gst = line * float(s.get("gst_percent", 18)) / 100.0
            subtotal += line
            gst_total += gst
            items.append({"service_id": sid, "name": s["name"], "category": s["category"],
                          "pricing_model": s["pricing_model"], "unit_price": s.get("price", 0),
                          "quantity": qty, "line_total": round(line, 2), "reason": it.get("reason", "")})
        if not items:
            continue
        packages.append({"tier": pkg.get("tier", "Recommended"), "summary": pkg.get("summary", ""),
                         "items": items, "subtotal": round(subtotal, 2), "gst": round(gst_total, 2),
                         "total": round(subtotal + gst_total, 2)})
    return {"packages": packages}


# ---------------- Organizer copilot / sales assistant ----------------
async def copilot(message: str, analytics: dict, services: list, session_id: str):
    system = ("You are EventVexa's AI Organizer Copilot. Use ONLY the real data provided. Never invent numbers. "
              "Give practical, specific advice for the Indian events market. Never guarantee results. Keep it under 180 words.")
    user = (f"Organizer question: {message}\n\nReal event analytics: {json.dumps(analytics)}\n"
            f"Available platform services organizer can buy: {json.dumps([{'name': s['name'], 'category': s['category'], 'price': s.get('price')} for s in services])}")
    txt = await _text_complete(session_id, system, user)
    return txt or ("Based on your current numbers, focus on featured listing and WhatsApp/social promotion to lift "
                   "sales in the final days. Consider a limited early-bird discount to create urgency.")


# ---------------- AI Support chatbot ----------------
async def support_chat(message: str, faqs: list, user_name: str, session_id: str):
    kb = [{"q": f.get("question"), "a": f.get("answer")} for f in faqs]
    system = ("You are EventVexa's friendly customer support assistant for an Indian event ticketing platform. "
              "Answer using ONLY the provided FAQ knowledge base and general knowledge of how the EventVexa platform works "
              "(booking, QR tickets, refunds, event credits, organizer onboarding, check-in). Be warm and concise. "
              "If the user's question is not covered, needs a human agent, involves a specific account/booking issue, "
              "a refund dispute, or anything you are unsure about, set escalate=true and gently offer to connect them to the team.")
    prompt = (f"User's name: {user_name or 'there'}\nFAQ knowledge base (JSON): {json.dumps(kb)}\n\n"
              f"User message: {message}\n\n"
              "Return JSON: {\"reply\": friendly answer (max 90 words), \"escalate\": true|false}")
    data = await _json_complete(session_id, system, prompt)
    if not data or "reply" not in data:
        low = (message or "").lower()
        canned = None
        for f in faqs:
            if any(w in (f.get("question", "") + " " + f.get("answer", "")).lower() for w in low.split() if len(w) > 3):
                canned = f.get("answer")
                break
        return {"reply": canned or "I'm not fully sure about that — let me connect you with our support team.",
                "escalate": canned is None}
    return {"reply": data.get("reply"), "escalate": bool(data.get("escalate"))}


# ---------------- Phase 3 AI helpers ----------------
async def parse_coupon(command, session_id):
    system = "You configure discount coupons for an Indian event platform. Output strict JSON only."
    prompt = (f'Convert this into a coupon config. Command: "{command}". Today is {_today()}. '
              'Return JSON with keys: code (UPPERCASE short, derive from intent), discount_type ("percent" or "flat"), '
              'value (number), min_amount (number, 0 if none), max_discount (number or null), usage_limit (int or null; '
              '"first 50 bookings" => 50), per_user_limit (int or null), starts_at (ISO datetime or null), '
              'expires_at (ISO datetime or null; interpret "Friday midnight", "48 hours", "this weekend"), active (true).')
    data = await _json_complete(session_id, system, prompt)
    return data or {"code": "SAVE10", "discount_type": "percent", "value": 10, "min_amount": 0, "max_discount": None,
                    "usage_limit": None, "per_user_limit": None, "starts_at": None, "expires_at": None, "active": True}


async def invitation_message(title, occ, tone, session_id):
    system = "You write short, warm event invitations for an Indian audience. Output strict JSON only."
    prompt = (f'Write a {tone} invitation for "{title}" on {occ.get("date")} at {occ.get("venue")}, {occ.get("city")}. '
              'Return JSON {"subject": short subject line, "message": 2-3 sentence invite that includes the literal '
              'placeholder {name} for the guest name}.')
    data = await _json_complete(session_id, system, prompt)
    return data or {"subject": f"You're invited: {title}",
                    "message": f"Hi {{name}}, we'd love to have you at {title} on {occ.get('date')} at {occ.get('venue')}. Please let us know if you can make it!"}


async def rsvp_questions(title, genre, session_id):
    system = "You suggest RSVP form questions for event organizers. Output strict JSON only."
    prompt = (f'Suggest 3-4 useful RSVP questions for "{title}" (genre {genre}). Return a JSON array where each item is '
              '{"id": short_snake_case, "label": the question, "type": "number"|"text"|"select"|"boolean", '
              '"options": [strings] (only for select, else []), "required": boolean}. '
              'Always include a party-size number question with id "party_size".')
    data = await _json_complete(session_id, system, prompt)
    if isinstance(data, dict):
        data = data.get("questions") or data.get("items")
    return data or [
        {"id": "party_size", "label": "How many people are attending?", "type": "number", "options": [], "required": True},
        {"id": "meal", "label": "Meal preference", "type": "select", "options": ["Veg", "Non-veg", "Jain", "No preference"], "required": False},
        {"id": "children", "label": "Any children attending?", "type": "boolean", "options": [], "required": False}]


async def organizer_command(command, genres, cities, session_id):
    system = "You translate an organizer's natural-language request into an EventVexa event setup. Output strict JSON only."
    prompt = (f'Command: "{command}". Available genres: {genres}. Cities: {cities}. Today {_today()}. '
              'Return JSON: {"action":"create_event"|"unknown", "event": {"title","description","genre",'
              '"mode":"public"|"rsvp"|"invite_only"|"approval","is_free":bool,"requires_payment":bool,"city","venue",'
              '"suggested_date":"YYYY-MM-DD","capacity":int,"ticket_categories":[{"name","type","price","quantity"}]}, '
              '"note":"one-line plain summary"}. Rules: private birthday/party/family function => mode "rsvp" with NO '
              'ticket_categories and is_free true; "invite only" => mode "invite_only"; "approve every ticket request '
              'before payment" => mode "approval" (public, requires_payment true). Normal public sale => mode "public".')
    data = await _json_complete(session_id, system, prompt)
    return data or {"action": "unknown", "note": "Sorry, I couldn't understand that command."}


# ---------------- AI guest / attendee management ----------------
async def parse_guest_list(text, session_id):
    system = "You extract a clean, structured guest list from messy pasted text. Output strict JSON only."
    prompt = (f'Extract guests from this text:\n"""{text}"""\n\n'
              'Return JSON {"guests":[{"name":..,"email": email or null,"mobile": phone or null}]}. '
              'Rules: split combined lines; Title-Case names; detect emails and phone numbers '
              '(keep leading country code like +91 if present, strip spaces/dashes in numbers); '
              'ignore header words like "name"/"email"; skip any line without a real person name.')
    data = await _json_complete(session_id, system, prompt)
    guests = (data or {}).get("guests") if isinstance(data, dict) else data
    return guests if isinstance(guests, list) else []


async def attendee_summary(title, mode, guests, session_id):
    system = ("You summarize an event's guest/RSVP responses for the organizer. Use ONLY the provided data, never "
              "invent people or numbers. Be concise and practical. Output strict JSON only.")
    prompt = (f'Event: "{title}" (mode {mode}). Guests JSON: {json.dumps(guests)}.\n'
              'Return JSON {"summary": a 2-3 sentence overview, '
              '"headcount": integer total people expected (for guests marked attending/confirmed, sum their '
              'party_size answer if present else count 1), '
              '"highlights": [3-5 short bullet strings about party sizes, meal/dietary or other custom answers], '
              '"follow_ups": [2-4 short action suggestions, e.g. who to remind that has not responded]}.')
    data = await _json_complete(session_id, system, prompt)
    return data or {"summary": "No summary available yet.", "headcount": 0, "highlights": [], "follow_ups": []}


async def find_duplicate_guests(guests, session_id):
    system = ("You detect likely DUPLICATE guests (the same real person entered more than once) using fuzzy matching "
              "on name, email and phone. Output strict JSON only.")
    prompt = (f'Guests JSON (each has id,name,email,mobile): {json.dumps(guests)}.\n'
              'Return JSON {"duplicates":[{"ids":[the guest ids in the group],"reason": short why}], '
              '"note": one-line summary}. Only include groups you are fairly confident are the same person. '
              'If none, return an empty duplicates list.')
    data = await _json_complete(session_id, system, prompt)
    if not data or "duplicates" not in data:
        return {"duplicates": [], "note": "No likely duplicates detected."}
    return data


# ---------------- Phase 4: onboarding review, moderation, insights ----------------
async def review_onboarding(profile, session_id):
    system = ("You are EventVexa's compliance reviewer for organizer onboarding in India. Assess KYC "
              "completeness and risk fairly. Output strict JSON only.")
    slim = {k: profile.get(k) for k in ["company_name", "business_type", "gst_number", "pan_number",
                                        "authorized_signatory", "registered_address", "contact_phone",
                                        "mobile_verified"]}
    prompt = (f"Organizer KYC: {json.dumps(slim)}. Validate GST (15-char GSTIN) and PAN (10-char AAAAA9999A) "
              "formats, name/company consistency, and completeness. "
              'Return JSON {"recommendation":"approve"|"review"|"reject","score": integer 0-100 confidence, '
              '"reasons":[short strings max 4], "checks":{"gst":"ok"|"invalid"|"missing","pan":"ok"|"invalid"|"missing",'
              '"mobile":"verified"|"unverified"}}. Recommend approve for complete, valid, low-risk profiles.')
    data = await _json_complete(session_id, system, prompt)
    return data or {"recommendation": "review", "score": 50,
                    "reasons": ["Automated review is unavailable; a manual check is recommended."], "checks": {}}


async def moderate_event(event, session_id):
    system = ("You are EventVexa's event safety moderator for India. Detect scams, illegal/unsafe activity, "
              "misleading claims, and hate/adult content that violates policy. Be fair — legitimate events "
              "must pass. Output strict JSON only.")
    slim = {"title": event.get("title"), "description": event.get("description"), "genre": event.get("genre"),
            "tags": event.get("tags"), "highlights": event.get("highlights"),
            "prices": [c.get("price") for o in event.get("occurrences", []) for c in o.get("ticket_categories", [])]}
    prompt = (f"Event: {json.dumps(slim)}. "
              'Return JSON {"decision":"approve"|"flag"|"reject","risk":"low"|"medium"|"high",'
              '"reasons":[short strings max 4],"summary": one plain line}. Approve safe, legitimate events; '
              'flag if something needs a human check; reject only clear scams or prohibited content.')
    data = await _json_complete(session_id, system, prompt)
    return data or {"decision": "approve", "risk": "low", "reasons": [],
                    "summary": "Auto-approved (moderator unavailable)."}


async def moderate_template(text, ttype, session_id):
    system = ("You review WhatsApp business message templates for policy compliance: no spam, no misleading "
              "claims, no prohibited or offensive content, respectful tone. Output strict JSON only.")
    prompt = (f'Template type: {ttype}. Message: """{text}""". Placeholders like {{name}} are allowed and normal. '
              'Return JSON {"approved": true|false, "reason": short reason if not approved, '
              '"suggestions":[0-2 short improvement tips]}. Approve normal, polite event messages.')
    data = await _json_complete(session_id, system, prompt)
    if data is None:
        return {"approved": True, "reason": None, "suggestions": []}
    return {"approved": bool(data.get("approved", True)), "reason": data.get("reason"),
            "suggestions": data.get("suggestions", [])}


async def attendee_insights(query, attendees, session_id):
    system = ("You analyze an event's attendee list and answer the organizer's question using ONLY the provided "
              "data. Never invent people or numbers. Output strict JSON only.")
    slim = [{"name": a.get("name"), "payment": a.get("payment"), "checked_in": a.get("checked_in"),
             "rsvp": a.get("rsvp"), "category": a.get("category"), "event": a.get("event")} for a in attendees[:800]]
    prompt = (f"Attendees JSON: {json.dumps(slim)}\n\nOrganizer question: {query}\n"
              'Return JSON {"answer": concise natural-language answer (max 80 words), '
              '"names":[matching attendee names, max 50], "count": integer count of matches}.')
    data = await _json_complete(session_id, system, prompt)
    return data or {"answer": "I couldn't analyze that just now — please try again.", "names": [], "count": 0}


async def moderate_image(data: bytes, content_type: str, session_id: str):
    """Best-effort Gemini vision moderation. Fails open (approved) on any error."""
    import base64
    import re as _re
    import json as _json
    try:
        from emergentintegrations.llm.chat import ImageContent
        b64 = base64.b64encode(data).decode()
        system = ("You are an image safety moderator for a public events platform. Flag ONLY: nudity, explicit "
                  "sexual content, graphic violence/gore, hate symbols, or clearly illegal content. Event "
                  "posters, crowds, concerts, food, venues, people dressed normally are all fine. Strict JSON only.")
        chat = _chat(session_id, system)
        msg = UserMessage(text='Assess this image for an event listing. Return JSON '
                               '{"approved": true|false, "reason": short reason if not approved, "labels":[short tags]}.',
                          file_contents=[ImageContent(image_base64=b64)])
        resp = await chat.send_message(msg)
        txt = resp if isinstance(resp, str) else str(resp)
        m = _re.search(r"\{.*\}", txt, _re.S)
        parsed = _json.loads(m.group(0)) if m else None
        if not parsed:
            return {"status": "approved", "reason": None}
        approved = bool(parsed.get("approved", True))
        return {"status": "approved" if approved else "rejected",
                "reason": parsed.get("reason"), "labels": parsed.get("labels", [])}
    except Exception as e:
        logger.warning(f"image moderation skipped: {e}")
        return {"status": "skipped", "reason": None}


async def suggest_deadlines(title, mode, dates, session_id):
    system = ("You advise event organizers on sensible cut-off deadlines. Output strict JSON only.")
    prompt = (f'Event "{title}" (mode: {mode}) happening on dates {dates}. Suggest cut-off timing in HOURS '
              'before the event start for each relevant workflow. Return JSON '
              '{"tickets_hours_before": int, "rsvp_hours_before": int, "invite_hours_before": int, '
              '"approval_hours_before": int, "rationale": one short line}.')
    data = await _json_complete(session_id, system, prompt)
    return data or {"tickets_hours_before": 2, "rsvp_hours_before": 24, "invite_hours_before": 24,
                    "approval_hours_before": 48, "rationale": "Sensible defaults."}


async def compose_message(mode, instruction, current, ctx, session_id):
    system = ("You write concise, friendly, policy-compliant WhatsApp/SMS/email messages for event organizers. "
              "Keep placeholders like {name} {event} {ticket_link} {date} {venue} intact. Output strict JSON only.")
    prompt = (f"Task: {mode} an event message. Context: {json.dumps(ctx)}. "
              f'Current message: """{current or ""}""". Instruction: {instruction or "make it clear, warm and engaging"}. '
              'Return JSON {"body": the message text with placeholders preserved, "note": one short line about what you changed}.')
    data = await _json_complete(session_id, system, prompt)
    return data or {"body": current or "", "note": "AI unavailable — kept your text."}


async def public_event_command(query, attendees, event, session_id):
    system = ("You are an organizer's assistant for a public event. Interpret the natural-language command and return "
              "strict JSON only. Use ONLY the provided attendee data — never invent people or numbers.")
    slim = [{"name": a.get("name"), "category": a.get("category"), "payment": a.get("payment_status"),
             "checked_in": a.get("checked_in")} for a in attendees[:600]]
    prompt = (f"Event: {event.get('title')}. Attendees JSON: {json.dumps(slim)}. Command: {query}\n"
              'Return JSON {"intent":"filter"|"compose"|"answer", "answer": concise text (max 60 words), '
              '"filter": {"category": string|null, "payment": "paid"|"pending"|null, "checkin": "checked_in"|"not_checked_in"|null}, '
              '"draft": {"channel": "whatsapp"|"sms"|"email"|null, "template_type": string|null, "body": message text|null}}. '
              "For 'send/remind' commands set intent=compose and fill draft. For 'show/list/who' set intent=filter. Otherwise intent=answer.")
    data = await _json_complete(session_id, system, prompt)
    return data or {"intent": "answer", "answer": "I couldn't process that just now.", "filter": {}, "draft": {}}


# ---------------- Phase 6: Media AI polish ----------------
async def smart_crop_box(data: bytes, content_type: str, aspect: str, session_id: str):
    """Return the normalized focal crop box {x,y,w,h} (0-1) that must stay in a crop
    to the given target aspect, or None to fall back to a centered crop."""
    import base64
    import re as _re
    import json as _json
    try:
        from emergentintegrations.llm.chat import ImageContent
        b64 = base64.b64encode(data).decode()
        system = ("You are a professional photo editor. Identify the most important focal region of the image "
                  "(main subject, faces, key text) so it can be cropped to a target aspect ratio without cutting "
                  "off the subject. Strict JSON only.")
        chat = _chat(session_id, system)
        msg = UserMessage(text=(f"Target aspect ratio: {aspect}. Return JSON "
                                '{"x":float,"y":float,"w":float,"h":float} as the normalized (0-1) bounding box of '
                                "the region that MUST remain in the crop. x,y = top-left corner; w,h = width/height "
                                "fractions of the image."),
                          file_contents=[ImageContent(image_base64=b64)])
        resp = await chat.send_message(msg)
        txt = resp if isinstance(resp, str) else str(resp)
        m = _re.search(r"\{.*\}", txt, _re.S)
        box = _json.loads(m.group(0)) if m else None
        if box and all(k in box for k in ("x", "y", "w", "h")):
            return {k: max(0.0, min(1.0, float(box[k]))) for k in ("x", "y", "w", "h")}
    except Exception as e:
        logger.warning(f"smart crop skipped: {e}")
    return None


async def rank_event_images(thumbs: list, session_id: str):
    """thumbs = [{"id":.., "b64":..}]. Returns an ordered list of ids best-first, or None on failure."""
    import re as _re
    import json as _json
    try:
        from emergentintegrations.llm.chat import ImageContent
        if len(thumbs) < 2:
            return None
        files = [ImageContent(image_base64=t["b64"]) for t in thumbs]
        labels = ", ".join(f'#{i}={t["id"]}' for i, t in enumerate(thumbs))
        system = ("You are an event marketing designer. Order the given images from BEST to WORST for an event "
                  "cover/gallery: prefer clear, high-quality, on-topic, well-composed images; deprioritize blurry, "
                  "dark, duplicate or off-topic ones. Strict JSON only.")
        msg = UserMessage(text=(f"The images are provided in this order with ids: {labels}. Return JSON "
                                '{"order":[image ids best-first]} using ONLY the given ids, each exactly once.'),
                          file_contents=files)
        chat = _chat(session_id, system)
        resp = await chat.send_message(msg)
        txt = resp if isinstance(resp, str) else str(resp)
        m = _re.search(r"\{.*\}", txt, _re.S)
        data = _json.loads(m.group(0)) if m else None
        order = (data or {}).get("order")
        ids = {t["id"] for t in thumbs}
        if order and set(order) == ids:
            return order
    except Exception as e:
        logger.warning(f"image ranking skipped: {e}")
    return None


# ---------------- Phase 7: Tutorial + contextual help ----------------
async def tutorial_content(step_titles, app_context, session_id):
    system = ("You write clear, friendly product tutorials for event organizers on EventVexa, an events/ticketing/RSVP "
              "platform for Indian SMEs. Write for non-technical users. Output strict JSON only.")
    prompt = (f"Platform context: {json.dumps(app_context)}. For each tutorial step title in {json.dumps(step_titles)}, "
              "write a short practical explanation (2-3 sentences) and 2 quick tips. Also produce an overall spoken "
              "video script (<= 900 words), chapters with voiceover text, and short captions. Return JSON "
              '{"steps":[{"title":str,"body":str,"tips":[str,str]}], "script":str, '
              '"chapters":[{"title":str,"voiceover":str}], "captions":[str]}.')
    data = await _json_complete(session_id, system, prompt)
    return data or {"steps": [], "script": "", "chapters": [], "captions": []}


async def contextual_help(screen, question, session_id):
    system = ("You are EventVexa's in-app help assistant for event organizers. Give a short, actionable answer specific "
              "to the screen the organizer is on. Output strict JSON only.")
    prompt = (f"Organizer is on the '{screen}' screen. Question: {question or 'What can I do here and how?'}. "
              'Return JSON {"answer": concise help (<= 80 words), "steps":[short action steps], '
              '"related":[short related tutorial topics]}.')
    data = await _json_complete(session_id, system, prompt)
    return data or {"answer": "Open the Tutorial for a full walkthrough of this feature.", "steps": [], "related": []}
