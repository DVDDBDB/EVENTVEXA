# Local fixture for iter32 UI reset test: `python ui_fixture_iter32.py seed|clean`
import hashlib, os, sys, time, uuid
from pathlib import Path
import bcrypt
from dotenv import load_dotenv
from pymongo import MongoClient

load_dotenv(Path(__file__).resolve().parents[1] / ".env")
DB = MongoClient(os.environ.get("MONGO_URL"))[os.environ.get("DB_NAME")]
UID, EMAIL, CODE = "TEST_ui_iter32_user", "test_ui_iter32@eventra.example", "736251"

if sys.argv[1] == "seed":
    DB.users.delete_many({"id": UID})
    DB.users.insert_one({"id": UID, "email": EMAIL, "name": "TEST_UI Reset", "role": "customer",
                         "password_hash": bcrypt.hashpw(b"OldPass123", bcrypt.gensalt()).decode(),
                         "status": "active", "email_verified": True, "mobile": None, "mobile_verified": False,
                         "google_linked": False, "created_at": "2026-11-01T00:00:00+00:00"})
    DB.otps.insert_one({"id": f"TEST_{uuid.uuid4().hex}", "identifier": EMAIL, "purpose": "password_reset",
                        "channel": "email", "code_hash": hashlib.sha256(CODE.encode()).hexdigest(), "attempts": 0,
                        "used": False, "resend_count": 0, "created_at": "2099-01-01T00:00:00+00:00",
                        "expires_ts": time.time() + 1200, "last_sent_ts": time.time()})
    print("seeded")
else:
    DB.users.delete_many({"id": UID})
    DB.otps.delete_many({"identifier": EMAIL})
    DB.login_attempts.delete_many({"identifier": {"$regex": "test_ui_iter32@eventra.example$"}})
    print("cleaned")
