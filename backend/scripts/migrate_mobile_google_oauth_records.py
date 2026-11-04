"""Add expiry timestamps and remove legacy tokens from mobile Google OAuth records."""
import os
from datetime import datetime, timezone
from pathlib import Path

from dotenv import load_dotenv
from pymongo import MongoClient


ROOT = Path(__file__).resolve().parents[1]
load_dotenv(ROOT / ".env")


def expiry_datetime(record):
    expires_ts = record.get("expires_ts")
    if expires_ts:
        return datetime.fromtimestamp(expires_ts, tz=timezone.utc)
    return datetime.now(timezone.utc)


def migrate_collection(collection):
    migrated = 0
    for record in collection.find({"expires_at": {"$exists": False}}, {"_id": 0}):
        collection.update_one(
            {"id": record["id"]},
            {"$set": {"expires_at": expiry_datetime(record)}},
        )
        migrated += 1
    return migrated


def main():
    db = MongoClient(os.environ["MONGO_URL"])[os.environ["DB_NAME"]]
    state_count = migrate_collection(db.mobile_google_states)
    exchange_count = migrate_collection(db.mobile_google_exchanges)
    token_result = db.mobile_google_exchanges.update_many(
        {"token": {"$exists": True}},
        {"$unset": {"token": ""}},
    )
    print(
        "Migrated mobile Google OAuth records: "
        f"states={state_count}, exchanges={exchange_count}, tokens_removed={token_result.modified_count}."
    )


if __name__ == "__main__":
    main()