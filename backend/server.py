from fastapi import FastAPI, APIRouter
from dotenv import load_dotenv
from pathlib import Path
from starlette.middleware.cors import CORSMiddleware
import os
import logging

ROOT_DIR = Path(__file__).parent
load_dotenv(ROOT_DIR / '.env')

logging.basicConfig(level=logging.INFO,
                    format='%(asctime)s - %(name)s - %(levelname)s - %(message)s')
logger = logging.getLogger("eventra")

from core import db
import seed
import routes_auth, routes_profile, routes_catalog, routes_booking
import routes_organizer, routes_ai, routes_admin, routes_support, routes_checkin
import routes_guests, routes_coupons, routes_social, routes_cron
import routes_wallet, routes_attendees
import routes_media, routes_finance
import routes_public, routes_chat, routes_tutorial, routes_push
import routes_gate

app = FastAPI(title="EventVexa API")
api_router = APIRouter(prefix="/api")


@api_router.get("/")
async def root():
    return {"message": "EventVexa API is running", "status": "ok"}


for mod in (routes_auth, routes_catalog, routes_profile, routes_booking,
            routes_organizer, routes_ai, routes_admin, routes_support, routes_checkin,
            routes_guests, routes_coupons, routes_social, routes_cron,
            routes_wallet, routes_attendees,
            routes_media, routes_finance,
            routes_public, routes_chat, routes_tutorial, routes_push, routes_gate):
    api_router.include_router(mod.router)

app.include_router(api_router)

# Origins that are ALWAYS allowed, regardless of the CORS_ORIGINS secret.
_ALWAYS_ALLOW = [
    "https://eventvexa.com",
    "https://www.eventvexa.com",
    "https://ticker-phone-app.preview.emergentagent.com",
]
_cors_env = os.environ.get('CORS_ORIGINS', '*').strip()
_cors_kwargs = dict(allow_credentials=True, allow_methods=["*"], allow_headers=["*"])
if _cors_env == '*' or not _cors_env:
    # Echo back any Origin so credentialed CORS works for every domain (incl. https://eventvexa.com).
    _cors_kwargs["allow_origin_regex"] = ".*"
else:
    _origins = [o.strip() for o in _cors_env.split(',') if o.strip()]
    for _o in _ALWAYS_ALLOW:
        if _o not in _origins:
            _origins.append(_o)
    _cors_kwargs["allow_origins"] = _origins
app.add_middleware(CORSMiddleware, **_cors_kwargs)


@app.on_event("startup")
async def startup():
    try:
        await db.users.create_index("email", unique=True)
        await db.users.create_index("id", unique=True)
        await db.events.create_index("status")
        await db.tickets.create_index("code")
        await db.tickets.create_index("share_token")
        await db.invites.create_index("token")
        await db.guests.create_index("token")
        await db.event_coupons.create_index("event_id")
        await db.reviews.create_index("event_id")
        await db.wishlists.create_index("user_id")
        await db.likes.create_index("user_id")
        await db.mobile_google_states.create_index("nonce", unique=True)
        await db.mobile_google_states.create_index("expires_at", expireAfterSeconds=0)
        await db.mobile_google_exchanges.create_index("code", unique=True)
        await db.mobile_google_exchanges.create_index("expires_at", expireAfterSeconds=0)
    except Exception as e:
        logger.warning(f"Index setup: {e}")
    await seed.run_seed()
    logger.info("EventVexa startup complete")


@app.on_event("shutdown")
async def shutdown():
    from core import client
    client.close()
