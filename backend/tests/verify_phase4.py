import os, requests, json

BASE = os.environ.get("BASE") or "http://localhost:8001"
API = f"{BASE}/api"

def login(email, pw):
    r = requests.post(f"{API}/auth/login", json={"email": email, "password": pw}, timeout=30)
    r.raise_for_status()
    return r.json()["token"]

org = login("organizer@eventra.example", "Organizer@123")
H = {"Authorization": f"Bearer {org}"}
results = []

def check(name, cond, extra=""):
    results.append((name, cond, extra))
    print(("PASS" if cond else "FAIL"), name, extra)

# Wallet
r = requests.get(f"{API}/organizer/wallet", headers=H, timeout=30)
check("GET wallet", r.status_code == 200, str(r.status_code))
w = r.json()
check("wallet has balance", "balance" in w and w["balance"] >= 0, f"balance={w.get('balance')}")
check("wallet pricing present", w.get("pricing", {}).get("whatsapp_message") == 0.5, str(w.get("pricing")))
start_bal = w["balance"]

# Recharge order (razorpay enabled -> should return order)
r = requests.post(f"{API}/organizer/wallet/recharge/order", json={"amount": 500}, headers=H, timeout=30)
check("recharge order", r.status_code == 200, str(r.status_code) + " " + r.text[:120])
check("recharge order id", ("order_id" in r.json()) or r.json().get("credited"), r.text[:120])

# WA templates
r = requests.get(f"{API}/organizer/wa-templates", headers=H, timeout=30)
check("GET wa-templates", r.status_code == 200 and len(r.json().get("templates", [])) == 3, str(r.status_code))

r = requests.put(f"{API}/organizer/wa-templates/booking",
                 json={"body": "Hi {name}, your booking for {event} is confirmed. View: {link}"}, headers=H, timeout=60)
check("PUT wa-template (clean)", r.status_code == 200, str(r.status_code) + " " + r.text[:150])

r = requests.put(f"{API}/organizer/wa-templates/booking",
                 json={"body": "WIN FREE MONEY NOW!!! Click http://scam.xyz claim your prize urgent act fast guaranteed cash"}, headers=H, timeout=60)
check("PUT wa-template (spam blocked)", r.status_code == 400, str(r.status_code) + " " + r.text[:150])

# Attendees
r = requests.get(f"{API}/organizer/attendees", headers=H, timeout=30)
check("GET attendees", r.status_code == 200, str(r.status_code))
att = r.json()
check("attendees stats", "stats" in att and "total" in att["stats"], str(att.get("stats")))
check("attendees events list", len(att.get("events", [])) > 0, f"events={len(att.get('events', []))}")
print("attendee count:", att["stats"]["total"])

# Export CSV / XLSX / PDF
for fmt, magic in [("csv", None), ("xlsx", b"PK"), ("pdf", b"%PDF")]:
    r = requests.get(f"{API}/organizer/attendees/export?format={fmt}", headers=H, timeout=30)
    ok = r.status_code == 200 and len(r.content) > 20
    if magic:
        ok = ok and r.content[:4].startswith(magic)
    check(f"export {fmt}", ok, f"{r.status_code} bytes={len(r.content)}")

# AI insights
r = requests.post(f"{API}/organizer/attendees/insights", json={"query": "How many people have checked in?"}, headers=H, timeout=90)
check("attendee insights", r.status_code == 200 and "answer" in r.json(), str(r.status_code) + " " + r.text[:150])
print("insight:", r.json().get("answer"))

# Onboarding mobile OTP flow
r = requests.post(f"{API}/organizer/onboarding/mobile/request", json={"mobile": "+919812345678"}, headers=H, timeout=30)
check("onboarding mobile request", r.status_code == 200 and r.json().get("dev_otp"), str(r.status_code) + " " + r.text[:120])
otp = r.json().get("dev_otp")
r = requests.post(f"{API}/organizer/onboarding/mobile/verify", json={"mobile": "+919812345678", "otp": otp}, headers=H, timeout=30)
check("onboarding mobile verify", r.status_code == 200 and r.json().get("mobile_verified"), str(r.status_code) + " " + r.text[:120])
# invalid +91
r = requests.post(f"{API}/organizer/onboarding/mobile/request", json={"mobile": "12345"}, headers=H, timeout=30)
check("onboarding invalid mobile rejected", r.status_code == 400, str(r.status_code))

failed = [n for n, c, e in results if not c]
print("\n=== SUMMARY ===")
print(f"{len(results) - len(failed)}/{len(results)} passed")
if failed:
    print("FAILED:", failed)
