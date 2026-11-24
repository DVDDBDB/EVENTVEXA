"""Give an account every EventVexa feature for life (or take it away). Run on the server:

    python scripts/grant_full_access.py grant ai.jaineel@gmail.com
    python scripts/grant_full_access.py revoke ai.jaineel@gmail.com

grant: sets users.full_access, makes the account an organizer if it was a customer (admin stays admin),
and approves its organizer profile so events can be published. Paid services (WhatsApp, SMS…) are
complimentary for this account. Touches no other account."""
import os
import sys
import uuid
from datetime import datetime, timezone
from pathlib import Path

from dotenv import load_dotenv
from pymongo import MongoClient

ROOT = Path(__file__).resolve().parents[1]
load_dotenv(ROOT / ".env")


def main(action: str, email: str) -> int:
    db = MongoClient(os.environ["MONGO_URL"])[os.environ["DB_NAME"]]
    email = email.strip().lower()
    user = db.users.find_one({"email": email})
    if not user:
        print(f"No account for {email}. Sign up (and verify the email) first, then run this again.")
        return 1
    now = datetime.now(timezone.utc).isoformat()
    if action == "revoke":
        db.users.update_one({"id": user["id"]}, {"$unset": {"full_access": "", "full_access_granted_at": ""}})
    else:
        updates = {"full_access": True, "full_access_granted_at": now, "updated_at": now}
        if user.get("role") == "customer":
            updates["role"] = "organizer"
        if not user.get("email_verified"):
            print("Note: the email isn't verified yet — full access starts once it is.")
        db.users.update_one({"id": user["id"]}, {"$set": updates})
        db.organizer_profiles.update_one({"user_id": user["id"]},
                                         {"$set": {"status": "approved", "approved_at": now, "updated_at": now},
                                          "$setOnInsert": {"id": uuid.uuid4().hex, "user_id": user["id"], "created_at": now}},
                                         upsert=True)
    db.audit_logs.insert_one({"id": uuid.uuid4().hex, "actor_id": "server-script", "action": f"user.full_access.{action}",
                              "entity_type": "user", "entity_id": user["id"], "created_at": now})
    print(f"Full access {'granted' if action == 'grant' else 'revoked'} for {email}. Log out and back in to refresh the session.")
    return 0


if __name__ == "__main__":
    if len(sys.argv) != 3 or sys.argv[1] not in ("grant", "revoke"):
        print(__doc__)
        sys.exit(2)
    sys.exit(main(sys.argv[1], sys.argv[2]))
