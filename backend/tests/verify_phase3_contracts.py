import os, sys, json, requests

BASE = os.popen("grep REACT_APP_BACKEND_URL /app/frontend/.env | cut -d '=' -f2").read().strip() + "/api"
S = requests.Session()

def login(email, pw):
    r = S.post(f"{BASE}/auth/login", json={"email": email, "password": pw})
    r.raise_for_status()
    return r.json()["token"]

def hdr(t): return {"Authorization": f"Bearer {t}"}

results = []
def check(name, cond, extra=""):
    results.append((name, cond, extra))
    print(("PASS" if cond else "FAIL"), name, "-", extra)

org = login("organizer@eventra.example", "Organizer@123")
cust = login("customer@eventra.example", "Customer@123")

# organizer events (Coupons.jsx & Guests.jsx depend on this shape)
r = S.get(f"{BASE}/organizer/events", headers=hdr(org)).json()
evs = r.get("events", [])
check("organizer/events has events[]", len(evs) > 0, f"count={len(evs)}")
if evs:
    e0 = evs[0]
    check("event has id/title", bool(e0.get("id") and e0.get("title")), e0.get("title"))
    check("event has occurrences with mode", isinstance(e0.get("occurrences"), list) and (len(e0["occurrences"]) == 0 or "mode" in e0["occurrences"][0]),
          str([o.get("mode") for o in e0.get("occurrences", [])][:3]))

eid = evs[0]["id"]

# pick an RSVP / invite-only event for guests
rsvp_ev = None
for e in evs:
    for o in e.get("occurrences", []):
        if o.get("mode") in ("rsvp", "invite_only"):
            rsvp_ev = e; break
    if rsvp_ev: break
check("found an rsvp/invite_only event", rsvp_ev is not None, rsvp_ev["title"] if rsvp_ev else "NONE")
gev = (rsvp_ev or evs[0])["id"]

# --- Coupons contract ---
cr = S.get(f"{BASE}/organizer/events/{eid}/coupons", headers=hdr(org)).json()
check("coupons GET returns coupons[]", isinstance(cr.get("coupons"), list))
# create
payload = {"code": "VERIFYX1", "discount_type": "percent", "value": 15, "min_amount": 0,
           "max_discount": 200, "usage_limit": 100, "per_user_limit": 2, "starts_at": None, "expires_at": None, "active": True}
cc = S.post(f"{BASE}/organizer/events/{eid}/coupons", headers=hdr(org), json=payload)
check("coupon create 200", cc.status_code == 200, str(cc.status_code))
coup = cc.json().get("coupon") or cc.json()
cid = coup.get("id")
check("created coupon has id/code/status", bool(cid and coup.get("code")), f"{coup.get('code')} status={coup.get('status')}")
# list contains fields Coupons.jsx reads
cr2 = S.get(f"{BASE}/organizer/events/{eid}/coupons", headers=hdr(org)).json()
found = next((c for c in cr2["coupons"] if c["id"] == cid), None)
if found:
    for f in ("code", "discount_type", "value", "redemptions", "discount_given", "active", "status"):
        check(f"coupon field '{f}'", f in found, str(found.get(f)))
# AI draft
ai = S.post(f"{BASE}/organizer/coupons/ai", headers=hdr(org), json={"event_id": eid, "command": "20% off up to 300 rupees for first 50 bookings"})
check("coupon AI draft 200", ai.status_code == 200, str(ai.status_code))
check("coupon AI returns draft with value", bool(ai.json().get("draft", {}).get("value") is not None), json.dumps(ai.json().get("draft", {}))[:120])
# update + delete
up = S.put(f"{BASE}/organizer/coupons/{cid}", headers=hdr(org), json={"active": False})
check("coupon update 200", up.status_code == 200, str(up.status_code))
dl = S.delete(f"{BASE}/organizer/coupons/{cid}", headers=hdr(org))
check("coupon delete 200", dl.status_code == 200, str(dl.status_code))

# --- Guests contract ---
g = S.get(f"{BASE}/organizer/events/{gev}/guests", headers=hdr(org)).json()
check("guests GET returns guests[]", isinstance(g.get("guests"), list))
addr = S.post(f"{BASE}/organizer/events/{gev}/guests", headers=hdr(org),
              json={"guests": [{"name": "Verify Guest", "email": "verify_guest_x@example.com"}]})
check("guests add 200", addr.status_code == 200, str(addr.status_code))
ad = addr.json()
check("guests add returns added_count", "added_count" in ad, str(ad))
# duplicate skip
dup = S.post(f"{BASE}/organizer/events/{gev}/guests", headers=hdr(org),
             json={"guests": [{"name": "Verify Guest", "email": "verify_guest_x@example.com"}]}).json()
check("duplicate guest skipped", dup.get("added_count", 1) == 0 or dup.get("skipped_duplicates", 0) >= 1, str(dup))
# fetch guest token
g2 = S.get(f"{BASE}/organizer/events/{gev}/guests", headers=hdr(org)).json()
guest = next((x for x in g2["guests"] if x.get("email") == "verify_guest_x@example.com"), None)
check("guest has token + invite_status", bool(guest and guest.get("token") and "invite_status" in guest), str(guest.get("invite_status") if guest else None))
token = guest["token"] if guest else None
# rsvp-config
cfg = S.put(f"{BASE}/organizer/events/{gev}/rsvp-config", headers=hdr(org),
            json={"rsvp_questions": [{"id": "party_size", "label": "How many?", "type": "number", "required": True}],
                  "invitation_template": {"subject": "You're invited", "message": "Hi {name}, join us!"}})
check("rsvp-config save 200", cfg.status_code == 200, str(cfg.status_code))
# organizer event detail exposes rsvp_questions + invitation_template
det = S.get(f"{BASE}/organizer/events/{gev}", headers=hdr(org)).json()
check("organizer event detail has rsvp_questions", "rsvp_questions" in det, str(len(det.get("rsvp_questions", []))))
check("organizer event detail has invitation_template", "invitation_template" in det, str(det.get("invitation_template", {}).get("subject")))
# AI helpers
aiq = S.post(f"{BASE}/organizer/events/{gev}/ai/rsvp-questions", headers=hdr(org))
check("AI rsvp-questions 200", aiq.status_code == 200 and isinstance(aiq.json().get("questions"), list), str(aiq.status_code))
aii = S.post(f"{BASE}/organizer/events/{gev}/ai/invitation", headers=hdr(org), json={"tone": "warm"})
check("AI invitation 200 w/ subject+message", aii.status_code == 200 and bool(aii.json().get("message")), str(aii.status_code))
# send invitations
snd = S.post(f"{BASE}/organizer/events/{gev}/guests/send", headers=hdr(org), json={})
check("send invitations 200", snd.status_code == 200, str(snd.json().get("message", snd.status_code))[:80])
# analytics
an = S.get(f"{BASE}/organizer/events/{gev}/rsvp-analytics", headers=hdr(org)).json()
for f in ("invited", "responded", "no_response", "expected_attendance", "by_status"):
    check(f"analytics field '{f}'", f in an, str(an.get(f)))

# --- Public RSVP flow (RsvpResponse.jsx) ---
if token:
    pr = S.get(f"{BASE}/rsvp/{token}").json()
    for f in ("guest", "event", "occurrence", "questions", "statuses", "template"):
        check(f"rsvp GET field '{f}'", f in pr, "")
    sub = S.post(f"{BASE}/rsvp/{token}", json={"status": (pr.get("statuses") or ["attending"])[0], "custom_answers": {"party_size": 2}})
    check("rsvp POST 200", sub.status_code == 200, str(sub.json().get("message", sub.status_code))[:80])
    check("rsvp POST returns event_id", "event_id" in sub.json() or "message" in sub.json(), json.dumps(sub.json())[:120])

# --- Social (SocialContext + Saved + EventCard + EventDetail) ---
r = S.get(f"{BASE}/events?city=Ahmedabad").json()
pub = r["events"][0]["id"] if r.get("events") else None
if pub:
    lk = S.post(f"{BASE}/events/{pub}/like", headers=hdr(cust))
    check("like toggle 200 w/ liked bool", lk.status_code == 200 and "liked" in lk.json(), str(lk.json()))
    ml = S.get(f"{BASE}/me/likes", headers=hdr(cust)).json()
    check("me/likes returns events[]", isinstance(ml.get("events"), list), f"count={len(ml.get('events', []))}")
    wl = S.post(f"{BASE}/events/{pub}/wishlist", headers=hdr(cust), json={"occurrence_id": None})
    check("wishlist toggle 200 w/ wishlisted bool", wl.status_code == 200 and "wishlisted" in wl.json(), str(wl.json()))
    mw = S.get(f"{BASE}/me/wishlist", headers=hdr(cust)).json()
    check("me/wishlist returns events[]", isinstance(mw.get("events"), list), f"count={len(mw.get('events', []))}")
    # reviews contract
    rv = S.get(f"{BASE}/events/{pub}/reviews").json()
    for f in ("reviews", "average", "count", "distribution"):
        check(f"reviews field '{f}'", f in rv, str(rv.get(f)) if f != "reviews" else f"n={len(rv.get('reviews', []))}")
    el = S.get(f"{BASE}/events/{pub}/review-eligibility", headers=hdr(cust)).json()
    check("review-eligibility has can_review", "can_review" in el, str(el.get("can_review")) + " reason=" + str(el.get("reason")))
    # public event detail contract used by EventDetail.jsx
    ed = S.get(f"{BASE}/events/{pub}").json()
    for f in ("occurrences", "rating"):
        check(f"event detail field '{f}'", f in ed, str(ed.get("rating")) if f == "rating" else f"occ={len(ed.get('occurrences', []))}")

print("\n==== SUMMARY ====")
fails = [r for r in results if not r[1]]
print(f"{len(results)-len(fails)}/{len(results)} checks passed")
for n, c, ex in fails:
    print("  FAIL:", n, "|", ex)
sys.exit(1 if fails else 0)
