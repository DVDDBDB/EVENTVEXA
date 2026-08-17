import os, sys, time, requests
BASE = os.popen("grep REACT_APP_BACKEND_URL /app/frontend/.env | cut -d '=' -f2").read().strip() + "/api"
SEC = os.popen("grep WEBHOOK_CRON_SECRET /app/backend/.env | cut -d '=' -f2").read().strip()
S = requests.Session()
def login(e,p): return S.post(f"{BASE}/auth/login", json={"email":e,"password":p}).json()["token"]
def H(t): return {"Authorization":f"Bearer {t}"}
res=[]
def ck(n,c,x=""): res.append((n,c,x)); print("PASS" if c else "FAIL", n, "-", x)

cust=login("customer@eventra.example","Customer@123")

# find a bookable public occurrence + category
evs=S.get(f"{BASE}/events?city=Ahmedabad").json()["events"]
book=None
for e in evs:
    d=S.get(f"{BASE}/events/{e['id']}").json()
    for occ in d.get("occurrences",[]):
        if occ.get("mode","public")!="public": continue
        for cat in occ.get("ticket_categories",[]):
            if cat.get("quantity",0)-cat.get("sold",0)>0:
                book=(e["id"],occ["id"],cat["id"]); break
        if book: break
    if book: break
ck("found bookable occurrence", book is not None, str(book))

if book:
    eid,oid,cid=book
    r=S.post(f"{BASE}/bookings", headers=H(cust), json={"event_id":eid,"occurrence_id":oid,"items":[{"category_id":cid,"qty":1}]})
    ck("create booking 200", r.status_code==200, str(r.status_code)+" "+r.text[:120])
    bid=r.json().get("id")
    # PDF endpoint
    p=S.get(f"{BASE}/bookings/{bid}/ticket.pdf", headers=H(cust))
    ck("ticket.pdf content-type", p.headers.get("content-type","").startswith("application/pdf"), p.headers.get("content-type",""))
    ck("ticket.pdf is a PDF", p.content[:4]==b"%PDF", str(p.content[:8]))
    # delivery (background) — poll booking doc
    delivered=False
    for _ in range(12):
        b=S.get(f"{BASE}/bookings/{bid}", headers=H(cust)).json()
        if b.get("delivery"): delivered=True; break
        time.sleep(1)
    b=S.get(f"{BASE}/bookings/{bid}", headers=H(cust)).json()
    ck("booking has delivery record", bool(b.get("delivery")), str(b.get("delivery")))
    ck("booking has whatsapp_link", bool(b.get("whatsapp_link")), str(b.get("whatsapp_link"))[:60])

# cron auth
u=S.post(f"{BASE}/cron/reminders")
ck("cron rejects no-auth (401)", u.status_code==401, str(u.status_code))
rid="test-run-"+str(int(time.time()))
a=S.post(f"{BASE}/cron/reminders", headers={"Authorization":f"Bearer {SEC}","X-Webhook-Id":rid})
ck("cron accepts with secret", a.status_code==200 and a.json().get("status")=="accepted", str(a.json()))
d=S.post(f"{BASE}/cron/reminders", headers={"Authorization":f"Bearer {SEC}","X-Webhook-Id":rid})
ck("cron idempotent (duplicate)", d.json().get("status")=="duplicate", str(d.json()))

print("\n==== SUMMARY ====")
f=[r for r in res if not r[1]]
print(f"{len(res)-len(f)}/{len(res)} passed")
for n,c,x in f: print("  FAIL:",n,"|",x)
sys.exit(1 if f else 0)
