import os, requests
API = os.popen("grep REACT_APP_BACKEND_URL /app/frontend/.env | cut -d '=' -f2").read().strip() + "/api"

def login(e, p): return requests.post(f"{API}/auth/login", json={"email": e, "password": p}, timeout=30).json()["token"]
org = login("organizer@eventra.example", "Organizer@123")
adm = login("jaineel014@gmail.com", "Admin@12345")
OH = {"Authorization": f"Bearer {org}"}; AH = {"Authorization": f"Bearer {adm}"}
res = []
def ck(n, c, x=""): res.append((n, c)); print(("PASS" if c else "FAIL"), n, x)

# Find the RSVP birthday event with issued Guest Pass tickets
evs = requests.get(f"{API}/organizer/events", headers=OH, timeout=30).json()["events"]
target = None
import requests as R
# find a ticket + its event owned by organizer, plus a checkpoint
tk = None
for e in evs:
    # get any valid ticket for this event
    pass

# Use DB-free approach: pick event that has checkpoints; create checker restricted to a category that does NOT match existing tickets
# Get a valid ticket code via organizer attendees? tickets aren't exposed with code. Use checkin: we need a real code.
# Instead: create checker with category 'VIP' on an event whose issued tickets are 'Guest Pass', then scan -> expect 403.
import pymongo, os as _os
# fallback: query mongo directly for a valid ticket
from dotenv import load_dotenv
load_dotenv("/app/backend/.env")
from pymongo import MongoClient
mc = MongoClient(_os.environ["MONGO_URL"])
dbn = _os.environ["DB_NAME"]
db = mc[dbn]
org_id = db.users.find_one({"email": "organizer@eventra.example"})["id"]
ticket = db.tickets.find_one({"status": "valid"})
ev = db.events.find_one({"id": ticket["event_id"]}) if ticket else None
ck("found a valid ticket + event", bool(ticket and ev), f"cat={ticket.get('category') if ticket else None}")

if ticket and ev:
    cat = ticket.get("category")
    other_cat = "VIP" if cat != "VIP" else "Regular-Only-XYZ"
    cp_id = (ev.get("checkpoints") or [{}])[0].get("id")
    # create checker restricted to a category the ticket is NOT
    c = requests.post(f"{API}/organizer/checkers", headers=OH, json={
        "name": "CatTest", "email": "cattest@x.com", "pin": "9911",
        "event_ids": [ev["id"]], "checkpoint_ids": [cp_id] if cp_id else [], "category_names": [other_cat]}, timeout=30)
    ck("create restricted checker", c.status_code == 200, str(c.status_code))
    chk_id = c.json().get("id") if c.status_code == 200 else None
    # checker login
    li = requests.post(f"{API}/checkin/login", json={"email": "cattest@x.com", "pin": "9911", "mode": "staff"}, timeout=30)
    ck("checker login", li.status_code == 200 and li.json().get("token"), f"{li.status_code} {li.text[:120]}")
    if li.status_code == 200:
        ctok = li.json()["token"]
        CH = {"Authorization": f"Bearer {ctok}"}
        scan = requests.post(f"{API}/checkin/scan", headers=CH, json={"event_id": ev["id"], "code": ticket["code"], "checkpoint_id": cp_id}, timeout=30)
        ck("unauthorized category BLOCKED (403)", scan.status_code == 403, f"{scan.status_code} {scan.text[:160]}")
        detail = scan.json().get("detail") if scan.headers.get("content-type","").startswith("application/json") else None
        code = detail.get("code") if isinstance(detail, dict) else None
        ck("403 detail code CATEGORY_NOT_AUTHORIZED", code == "CATEGORY_NOT_AUTHORIZED", str(code))
        # ensure ticket NOT redeemed
        fresh = db.tickets.find_one({"id": ticket["id"]})
        ck("ticket NOT redeemed", not fresh.get("checked_in"), f"checked_in={fresh.get('checked_in')}")
        # now allow the ticket's own category -> should redeem
        requests.put(f"{API}/organizer/checkers/{chk_id}", headers=OH, json={}) if False else None
        db.checkers.update_one({"id": chk_id}, {"$set": {"category_names": [cat]}})
        scan2 = requests.post(f"{API}/checkin/scan", headers=CH, json={"event_id": ev["id"], "code": ticket["code"], "checkpoint_id": cp_id}, timeout=30)
        ck("authorized category ALLOWED", scan2.status_code == 200, f"{scan2.status_code} {scan2.text[:120]}")
        # reset ticket
        db.tickets.update_one({"id": ticket["id"]}, {"$set": {"checked_in": False, "scans": []}})
    if chk_id:
        requests.delete(f"{API}/organizer/checkers/{chk_id}", headers=OH, timeout=30)

# Settlement reject endpoint
sreq = requests.post(f"{API}/organizer/settlement/request", headers=OH, json={"amount": 1}, timeout=30)
# likely 400 (no available); create a settlement doc directly to test reject
db.settlements.insert_one({"id": "stl_rejtest", "user_id": org_id, "user_name": "Org", "amount": 100.0, "status": "requested", "created_at": "2026-06-01T00:00:00+00:00"})
rj = requests.post(f"{API}/admin/settlements/stl_rejtest/reject", headers=AH, json={"note": "test"}, timeout=30)
ck("admin reject settlement", rj.status_code == 200, f"{rj.status_code} {rj.text[:100]}")
db.settlements.delete_many({"id": "stl_rejtest"})

fails = [n for n,c in res if not c]
print(f"\n=== {len(res)-len(fails)}/{len(res)} passed ===")
if fails: print("FAILED:", fails)
