"""Iter25 read-only DB check: TTL/unique indexes and expires_at/token presence on mobile OAuth records."""
import os
from pathlib import Path
from dotenv import load_dotenv
from pymongo import MongoClient

load_dotenv(Path(__file__).resolve().parents[1] / ".env")
db = MongoClient(os.environ["MONGO_URL"])[os.environ["DB_NAME"]]
for name in ("mobile_google_states", "mobile_google_exchanges"):
    c = db[name]
    print(name, "indexes:", {k: {kk: vv for kk, vv in v.items() if kk in ("key", "unique", "expireAfterSeconds")}
                             for k, v in c.index_information().items()})
    print("  total", c.count_documents({}), "missing expires_at", c.count_documents({"expires_at": {"$exists": False}}),
          "non-date expires_at", c.count_documents({"expires_at": {"$exists": True, "$not": {"$type": "date"}}}),
          "with token", c.count_documents({"token": {"$exists": True}}))
