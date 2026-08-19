import os, requests, io, time
API = os.popen("grep REACT_APP_BACKEND_URL /app/frontend/.env | cut -d '=' -f2").read().strip() + "/api"

def login(e, p):
    return requests.post(f"{API}/auth/login", json={"email": e, "password": p}, timeout=30).json()["token"]

org = login("organizer@eventra.example", "Organizer@123")
adm = login("jaineel014@gmail.com", "Admin@12345")
OH = {"Authorization": f"Bearer {org}"}
AH = {"Authorization": f"Bearer {adm}"}
res = []
def ck(n, c, x=""): res.append((n, c)); print(("PASS" if c else "FAIL"), n, x)

# 1) Admin service rates: add sms, update rate, organizer sees it
cfg = requests.get(f"{API}/admin/config", headers=AH, timeout=30).json()
sp = cfg.get("service_pricing", {})
ck("config has sms rate", sp.get("sms") == 0.25, str(sp))
sp2 = {**sp, "whatsapp_message": 0.75}
r = requests.put(f"{API}/admin/config", headers=AH, json={"service_pricing": sp2}, timeout=30)
ck("admin update rate", r.status_code == 200, str(r.status_code))
w = requests.get(f"{API}/organizer/wallet", headers=OH, timeout=30).json()
ck("organizer sees new rate live", w["pricing"].get("whatsapp_message") == 0.75, str(w["pricing"]))
# restore
requests.put(f"{API}/admin/config", headers=AH, json={"service_pricing": sp}, timeout=30)

# 2) Templates: 7 types
t = requests.get(f"{API}/organizer/wa-templates", headers=OH, timeout=30).json()
types = {x["type"] for x in t["templates"]}
ck("7 template types", len({"booking_confirmation","qr_issued","booking_modified","event_modified","reminder","cancellation","refund"} & types) == 7, str(types))

# 3) Wallet analytics + export
a = requests.get(f"{API}/organizer/wallet/analytics", headers=OH, timeout=30)
ck("wallet analytics", a.status_code == 200 and "by_service" in a.json(), str(a.status_code))
for fmt, magic in [("csv", None), ("xlsx", b"PK"), ("pdf", b"%PDF")]:
    r = requests.get(f"{API}/organizer/wallet/export?format={fmt}", headers=OH, timeout=30)
    ok = r.status_code == 200 and (magic is None or r.content[:4].startswith(magic))
    ck(f"wallet export {fmt}", ok, f"{r.status_code} {len(r.content)}b")

# 4) Wallet refund request -> admin complete
rr = requests.post(f"{API}/organizer/wallet/refund-request", headers=OH, json={"amount": 150, "payment_details": "UPI test@upi"}, timeout=30)
ck("wallet refund request", rr.status_code == 200, f"{rr.status_code} {rr.text[:100]}")
al = requests.get(f"{API}/admin/wallet-refunds", headers=AH, timeout=30).json()
ck("admin sees refund", len(al["requests"]) >= 1, str(len(al["requests"])))
if rr.status_code == 200:
    rid = rr.json()["request"]["id"]
    bal_before = requests.get(f"{API}/organizer/wallet", headers=OH, timeout=30).json()["balance"]
    cp = requests.post(f"{API}/admin/wallet-refunds/{rid}/complete", headers=AH, json={"reference": "TESTTXN1"}, timeout=30)
    ck("admin complete refund", cp.status_code == 200, f"{cp.status_code} {cp.text[:100]}")
    bal_after = requests.get(f"{API}/organizer/wallet", headers=OH, timeout=30).json()["balance"]
    ck("refund deducted from wallet", abs((bal_before - bal_after) - 150) < 0.01, f"{bal_before}->{bal_after}")

# 5) Settlement summary + request
s = requests.get(f"{API}/organizer/settlement", headers=OH, timeout=30)
ck("settlement summary", s.status_code == 200 and all(k in s.json() for k in ["gross","net_total","settled","pending","available"]), str(s.status_code))
print("   settlement:", {k: s.json().get(k) for k in ["gross","net_total","available","pending"]} if s.status_code==200 else s.text[:120])

# 6) Media upload (image) + serve + moderation
png = bytes.fromhex("89504e470d0a1a0a0000000d49484452000000010000000108060000001f15c4890000000d49444154789c6360000002000100" + "05fe02fea7"*1 + "0000000049454e44ae426082")
files = {"file": ("test.png", io.BytesIO(png), "image/png")}
m = requests.post(f"{API}/media/upload", headers=OH, files=files, timeout=90)
ck("media upload", m.status_code == 200 and m.json().get("url"), f"{m.status_code} {m.text[:150]}")
if m.status_code == 200:
    url = m.json()["url"]
    g = requests.get(API.replace('/api','') + url, timeout=60)
    ck("media serve", g.status_code == 200 and len(g.content) > 10, f"{g.status_code} {len(g.content)}b")
    print("   moderation:", m.json().get("moderation"))

# 7) Checker category permission
evs = requests.get(f"{API}/organizer/events", headers=OH, timeout=30).json()["events"]
ev = next((e for e in evs if e.get("occurrences")), evs[0])
c = requests.post(f"{API}/organizer/checkers", headers=OH, json={"name":"VIP Gate","email":"vipgate@test.com","pin":"4321","event_ids":[ev["id"]],"category_names":["VIP"]}, timeout=30)
ck("create checker with category", c.status_code == 200 and c.json().get("category_names") == ["VIP"], f"{c.status_code} {c.text[:120]}")
if c.status_code == 200:
    requests.delete(f"{API}/organizer/checkers/{c.json()['id']}", headers=OH, timeout=30)

# 8) Event deadlines: create draft, set past ticket deadline, ensure quote blocked would need publish; just check field persists
ne = requests.post(f"{API}/organizer/events", headers=OH, json={"title":"Deadline Test","deadlines":{"tickets":"2020-01-01T00:00:00Z","rsvp":"2020-01-01T00:00:00Z"}}, timeout=30)
ck("event stores deadlines", ne.status_code == 200 and ne.json().get("deadlines",{}).get("tickets"), f"{ne.status_code}")

fails = [n for n,c in res if not c]
print(f"\n=== {len(res)-len(fails)}/{len(res)} passed ===")
if fails: print("FAILED:", fails)
