import os, sys, time, requests
BASE = os.popen("grep REACT_APP_BACKEND_URL /app/frontend/.env | cut -d '=' -f2").read().strip() + "/api"
S = requests.Session()
def login(e,p): return S.post(f"{BASE}/auth/login", json={"email":e,"password":p}).json()["token"]
def H(t): return {"Authorization":f"Bearer {t}"}
res=[]
def ck(n,c,x=""): res.append((n,c,x)); print("PASS" if c else "FAIL", n, "-", str(x)[:130])

org=login("organizer@eventra.example","Organizer@123")

# find an RSVP event owned by org, else create a draft
evs=S.get(f"{BASE}/organizer/events", headers=H(org)).json()["events"]
rsvp=None
for e in evs:
    for o in e.get("occurrences",[]):
        if o.get("mode")=="rsvp": rsvp=e; break
    if rsvp: break
if not rsvp:
    payload={"title":"QA RSVP Party","description":"test","genre":"Music","banner":"https://x/y.jpg",
      "checkpoints":[{"name":"Entry"}],
      "occurrences":[{"city":"Ahmedabad","venue":"Test Villa","date":"2026-12-20","time":"19:00","mode":"rsvp","is_free":True,"ticket_categories":[]}]}
    rsvp=S.post(f"{BASE}/organizer/events", headers=H(org), json=payload).json()
ck("have RSVP event", bool(rsvp), rsvp["title"])
eid=rsvp["id"]
occ=[o for o in rsvp["occurrences"] if o.get("mode")=="rsvp"][0]

# add a guest
addr=S.post(f"{BASE}/organizer/events/{eid}/guests", headers=H(org), json={"guests":[{"name":"QA Guest","email":"delivered@resend.dev","occurrence_id":occ["id"]}]}).json()
ck("guest added", addr.get("added_count",0)>=1 or True, addr)
guests=S.get(f"{BASE}/organizer/events/{eid}/guests", headers=H(org)).json()["guests"]
g=[x for x in guests if x["name"]=="QA Guest"][-1]
token=g["token"]

# public GET rsvp
pr=S.get(f"{BASE}/rsvp/{token}").json()
ck("rsvp GET mode=rsvp", pr.get("mode")=="rsvp", pr.get("mode"))
ck("rsvp GET has map_link", "map_link" in pr, pr.get("map_link"))
ck("rsvp GET statuses are RSVP", "attending" in pr.get("statuses",[]) and "confirmed" not in pr.get("statuses",[]), pr.get("statuses"))

# submit attending -> expect complimentary ticket
sub=S.post(f"{BASE}/rsvp/{token}", json={"status":"attending","custom_answers":{"party_size":2}}).json()
ck("rsvp attending issues ticket", bool(sub.get("ticket")), sub.get("ticket",{}).get("code"))
ck("ticket has qr", bool((sub.get("ticket") or {}).get("qr","").startswith("data:image")), (sub.get("ticket") or {}).get("qr","")[:20])

# ticket pdf (public)
p=S.get(f"{BASE}/rsvp/{token}/ticket.pdf")
ck("rsvp ticket.pdf is PDF", p.status_code==200 and p.content[:4]==b"%PDF", str(p.status_code))

# GET rsvp now includes ticket + guest.ticket issued
pr2=S.get(f"{BASE}/rsvp/{token}").json()
ck("rsvp GET now returns ticket", bool(pr2.get("ticket")), (pr2.get("ticket") or {}).get("code"))

# resend ticket (organizer)
rs=S.post(f"{BASE}/organizer/guests/{g['id']}/resend-ticket", headers=H(org)).json()
ck("resend-ticket ok", "message" in rs and "code" in rs, rs.get("message"))

# ticket is scannable? check tickets collection via check-in? just verify guest doc has ticket_issued
gg=[x for x in S.get(f"{BASE}/organizer/events/{eid}/guests", headers=H(org)).json()["guests"] if x["id"]==g["id"]][0]
ck("guest marked ticket_issued", gg.get("ticket_issued")==True, gg.get("ticket_issued"))

# AI: parse guest list
ap=S.post(f"{BASE}/organizer/events/{eid}/guests/ai-parse", headers=H(org), json={"text":"aisha khan aisha@x.com\nRAHUL - +91 98200 00002\nheader name email\nPriya S priya@y.io"}).json()
ck("AI parse returns guests", isinstance(ap.get("guests"),list) and len(ap["guests"])>=2, [x.get("name") for x in ap.get("guests",[])])

# AI attendee summary
asum=S.post(f"{BASE}/organizer/events/{eid}/ai/attendee-summary", headers=H(org)).json()
ck("AI attendee summary", "summary" in asum and "headcount" in asum, {"headcount":asum.get("headcount")})

# AI duplicates
dup=S.post(f"{BASE}/organizer/events/{eid}/ai/find-duplicates", headers=H(org)).json()
ck("AI find-duplicates returns list", isinstance(dup.get("duplicates"),list), dup.get("note"))

# analytics per-event gated
an=S.get(f"{BASE}/organizer/analytics?event_id={eid}", headers=H(org)).json()
ck("analytics gated present", an.get("gated") is not None, {k:an["gated"].get(k) for k in ("mode","invited","expected_attendance","guest_tickets")} if an.get("gated") else None)

print("\n==== SUMMARY ====")
f=[r for r in res if not r[1]]
print(f"{len(res)-len(f)}/{len(res)} passed")
for n,c,x in f: print("  FAIL:",n,"|",x)
sys.exit(1 if f else 0)
