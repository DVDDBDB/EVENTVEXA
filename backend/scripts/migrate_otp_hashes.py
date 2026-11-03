"""Migrate legacy OTP documents from plaintext codes to SHA-256 hashes."""
import hashlib
import os
from datetime import datetime, timezone
from pathlib import Path

from dotenv import load_dotenv
from pymongo import MongoClient


ROOT = Path(__file__).resolve().parents[1]
load_dotenv(ROOT / ".env")


def otp_hash(code):
    return hashlib.sha256(str(code).strip().encode("utf-8")).hexdigest()


def main():
    db = MongoClient(os.environ["MONGO_URL"])[os.environ["DB_NAME"]]
    migrated = 0
    for otp in db.otps.find({"code": {"$exists": True}}, {"_id": 0, "id": 1, "code": 1}):
        db.otps.update_one(
            {"id": otp["id"]},
            {
                "$set": {
                    "code_hash": otp_hash(otp["code"]),
                    "migrated_at": datetime.now(timezone.utc).isoformat(),
                },
                "$unset": {"code": ""},
            },
        )
        migrated += 1
    print(f"Migrated {migrated} OTP record(s) to hashed storage.")


if __name__ == "__main__":
    main()