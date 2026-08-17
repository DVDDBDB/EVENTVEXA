import os, sys, time, requests
BASE = os.popen("grep REACT_APP_BACKEND_URL /app/frontend/.env | cut -d '=' -f2").read().strip() + "/api"
S = requests.Session()
def login(e,p): return S.post(f"{BASE}/auth/login", json={"email":e,"password":p}).json()["token"]
def H(t): return {"Authorization":f"Bearer {t}"}
res=[]
def ck(n,c,x=""): res.append((n,c,x)); print("PASS" if c else "FAIL", n, "-", str(x)[:130])

org=login("organizer@eventra.example","Organizer@123")
cust=login("customer@eventra.example","Customer@123")
evs=S.get(f"{BASE}/organizer/events", headers=H(org)).json()["events"]

# ---------- APPROVAL lifecycle ----------
appr_ev=None; appr_occ=None
for e in [x for x in evs if x.get("status")=="published"]:
    for o in e.get("occurrences",[]):
        if o.get("mode")=="approval" and (o.get("ticket_categories")):
            appr_ev, appr_occ = e, o; break
    if appr_ev: break
if appr_ev:
    eid, oid = appr_ev["id"], appr_occ["id"]
    cat = appr_occ["ticket_categories"][0]["id"]
    # customer requests
    rq=S.post(f"{BASE}/approval-request", headers=H(cust), json={"event_id":eid,"occurrence_id":oid,"qty":1})
    ck("approval request created", rq.status_code==200, rq.text[:100])
    apprs=S.get(f"{BASE}/organizer/events/{eid}/approvals", headers=H(org)).json()["approvals"]
    mine=[a for a in apprs if a.get("status")=="pending"]
    ck("organizer sees pending request", len(mine)>=1, f"pending={len(mine)}")
    rid=mine[0]["id"]
    ap=S.post(f"{BASE}/organizer/approvals/{rid}/approve", headers=H(org)).json()
    ck("approve returns payment message", "payment" in ap.get("message","").lower(), ap.get("message"))
    # customer pays
    bk=S.post(f"{BASE}/bookings", headers=H(cust), json={"event_id":eid,"occurrence_id":oid,"items":[{"category_id":cat,"qty":1}]})
    ck("approved customer can book", bk.status_code==200, bk.text[:120])
    bid=bk.json().get("id")
    # approval flips to paid
    apprs2=S.get(f"{BASE}/organizer/events/{eid}/approvals", headers=H(org)).json()["approvals"]
    paid=[a for a in apprs2 if a.get("id")==rid and a.get("status")=="paid"]
    ck("approval flips to paid/ticketed", len(paid)==1, paid[0] if paid else "not paid")
    # ticket has map_link
    bd=S.get(f"{BASE}/bookings/{bid}", headers=H(cust)).json()
    t0=(bd.get("tickets") or [{}])[0]
    ck("paid ticket has map_link", bool(t0.get("map_link")), t0.get("map_link"))
    # analytics gated for approval
    an=S.get(f"{BASE}/organizer/analytics?event_id={eid}", headers=H(org)).json().get("gated")
    ck("approval analytics gated", an and an.get("mode")=="approval", {k:an.get(k) for k in ("mode","paid","pending_approvals")} if an else None)
else:
    ck("approval event available", False, "no approval event owned by org (skipping)")

# ---------- INVITE-ONLY confirm (paid, no free ticket) ----------
inv_ev=None; inv_occ=None
for e in [x for x in evs if x.get("status")=="published"]:
    for o in e.get("occurrences",[]):
        if o.get("mode")=="invite_only":
            inv_ev, inv_occ = e, o; break
    if inv_ev: break
if inv_ev:
    eid=inv_ev["id"]
    S.post(f"{BASE}/organizer/events/{eid}/guests", headers=H(org), json={"guests":[{"name":"Invite QA","email":"delivered@resend.dev","occurrence_id":inv_occ["id"]}]})
    gl=S.get(f"{BASE}/organizer/events/{eid}/guests", headers=H(org)).json()["guests"]
    g=[x for x in gl if x["name"]=="Invite QA"][-1]
    pr=S.get(f"{BASE}/rsvp/{g['token']}").json()
    ck("invite-only statuses are confirm/decline", "confirmed" in pr.get("statuses",[]) and "attending" not in pr.get("statuses",[]), pr.get("statuses"))
    sub=S.post(f"{BASE}/rsvp/{g['token']}", json={"status":"confirmed","custom_answers":{}}).json()
    ck("invite confirm -> allow_ticket (payment)", sub.get("allow_ticket")==True and sub.get("ticket") is None, {"allow":sub.get("allow_ticket"),"ticket":sub.get("ticket")})
else:
    ck("invite-only event available", False, "no invite_only event owned by org (skipping)")

print("\n==== SUMMARY ====")
f=[r for r in res if not r[1]]
print(f"{len(res)-len(f)}/{len(res)} passed")
for n,c,x in f: print("  FAIL:",n,"|",x)
sys.exit(1 if f else 0)
