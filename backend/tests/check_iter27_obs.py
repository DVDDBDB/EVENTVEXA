"""Iteration 27 observations: draft-event gate access and public-ingress forwarded host. Cleans up by id."""
import os
import uuid
from pathlib import Path
from urllib.parse import parse_qs, urlparse

import jwt as pyjwt
import requests
from dotenv import load_dotenv
from pymongo import MongoClient

ROOT = Path(__file__).resolve().parents[1]
load_dotenv(ROOT / ".env")
load_dotenv(ROOT.parent / "frontend" / ".env")
PUBLIC = os.environ["REACT_APP_BACKEND_URL"].rstrip("/") + "/api"
DB = MongoClient(os.environ["MONGO_URL"])[os.environ["DB_NAME"]]
S = uuid.uuid4().hex[:8]

r = requests.get(f"{PUBLIC}/auth/google/mobile/start", allow_redirects=False,
                 headers={"X-Forwarded-Host": "eventvexa.com", "X-Forwarded-Proto": "https"})
q = parse_qs(urlparse(r.headers["location"]).query)
print("public start w/ X-Forwarded-Host eventvexa.com -> redirect_uri", q["redirect_uri"])
DB.mobile_google_states.delete_one({"nonce": pyjwt.decode(q["state"][0], options={"verify_signature": False})["nonce"]})

org = requests.post(f"{PUBLIC}/auth/login", json={"email": "organizer@eventra.example", "password": "Organizer@123"}).json()
oh = {"Authorization": f"Bearer {org['token']}"}
eid, cp, tid, code = f"evt_TEST_i27obs_{S}", f"cp_TEST_obs_{S}", f"tkt_TEST_obs_{S}", f"TEST-OBS-{S.upper()}"
occ = {"id": f"occ_TEST_obs_{S}", "label": "x", "date": "2030-01-01"}
DB.events.insert_one({"id": eid, "organizer_id": org["user"]["id"], "title": "TEST obs", "status": "draft",
                      "occurrences": [occ], "checkpoints": [{"id": cp, "name": "Main"}]})
DB.tickets.insert_one({"id": tid, "code": code, "event_id": eid, "occurrence_id": occ["id"], "status": "valid",
                       "category": "General", "checked_in": False, "scans": []})
sid = None
try:
    s = requests.post(f"{PUBLIC}/gate/staff", headers=oh, json={"name": "TEST obs", "email": f"test-obs-{S}@example.com",
                      "pin": "4567", "event_ids": [eid]}).json()["staff"]
    sid = s["id"]
    h = {"Authorization": "Bearer " + requests.post(f"{PUBLIC}/checkin/login", json={"mode": "staff",
         "email": f"test-obs-{S}@example.com", "pin": "4567"}).json()["token"]}
    print("staff/events (draft only):", requests.get(f"{PUBLIC}/gate/staff/events", headers=h).json())
    print("checkin/context on draft:", [e["id"] for e in requests.get(f"{PUBLIC}/checkin/context", headers=h).json()["events"]])
    rr = requests.post(f"{PUBLIC}/gate/scan/qr", headers=h, json={"event_id": eid, "checkpoint_id": cp, "qr_payload": code})
    print("gate scan on assigned DRAFT event ->", rr.status_code, rr.json().get("status"))
finally:
    if sid:
        DB.checkers.delete_one({"id": sid})
        DB.audit_logs.delete_many({"entity_id": sid})
    DB.tickets.delete_one({"id": tid})
    DB.events.delete_one({"id": eid})

print("LEFTOVERS:",
      DB.users.count_documents({"email": {"$regex": "^test_i2[567]_"}}),
      DB.events.count_documents({"id": {"$regex": "^evt_TEST_i2[567]"}}),
      DB.tickets.count_documents({"id": {"$regex": "^tkt_TEST_(i27|obs)"}}),
      DB.checkers.count_documents({"email": {"$regex": "^test-(i2[567]|obs)-"}}),
      DB.mobile_google_exchanges.count_documents({"token": {"$exists": True}}),
      DB.mobile_google_states.count_documents({"expires_at": {"$not": {"$type": "date"}}}))
