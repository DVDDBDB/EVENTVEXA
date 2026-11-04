"""Observation: password login and existing sessions for a suspended user (self-cleaning TEST_ user)."""
import os, sys, uuid
from pathlib import Path
import requests
from dotenv import load_dotenv
from pymongo import MongoClient

ROOT = Path(__file__).resolve().parents[1]
load_dotenv(ROOT / ".env"); load_dotenv(ROOT.parent / "frontend" / ".env")
sys.path.insert(0, str(ROOT))
from core import hash_password, create_token  # noqa

PUBLIC = os.environ["REACT_APP_BACKEND_URL"].rstrip("/") + "/api"
DB = MongoClient(os.environ["MONGO_URL"])[os.environ["DB_NAME"]]
sfx = uuid.uuid4().hex[:8]
uid, email, pw = f"user_TEST_i26s_{sfx}", f"test_i26s_{sfx}@example.com", "TestPass@123"
DB.users.insert_one({"id": uid, "email": email, "role": "customer", "name": "TEST S", "status": "suspended",
                     "email_verified": True, "password_hash": hash_password(pw), "rewards_balance": 0})
try:
    r = requests.post(f"{PUBLIC}/auth/login", json={"email": email, "password": pw})
    print("password login suspended ->", r.status_code, r.text[:120])
    tok = create_token(uid, "customer", email)
    me = requests.get(f"{PUBLIC}/auth/me", headers={"Authorization": f"Bearer {tok}"})
    print("/auth/me suspended token ->", me.status_code)
finally:
    DB.login_attempts.delete_many({"identifier": {"$regex": email}})
    DB.audit_logs.delete_many({"$or": [{"user_id": uid}, {"entity_id": uid}]})
    DB.users.delete_one({"id": uid})
    print("leftover:", DB.users.count_documents({"id": uid}))
