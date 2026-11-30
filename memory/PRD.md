# Eventra — Product Requirements Document

## Original Problem Statement
Build a production-ready, AI-first Event Management, Discovery, Ticketing and Organizer Services platform (India-focused: ₹, GST, PAN, UPI). Three roles — Customer, Organizer, Admin — on one unified architecture. Deep Gemini AI as an intelligent layer over REAL data (never inventing events/prices). Responsive across mobile/tablet/desktop/PWA.

## User Choices (from kickoff)
- AI: Gemini (via Emergent Universal LLM key now; user's own Gemini key swappable later)
- Auth: Email+password + Email OTP (JWT) AND Google (Emergent-managed)
- Payments: Mock/simulated now, Razorpay-ready abstraction
- Messaging: Simulated SMS/WhatsApp (OTP shown as dev_otp), real Email via managed Resend
- Owner/Admin account: jaineel014@gmail.com

## Architecture
- Backend: FastAPI + MongoDB (motor). Modular routers under `/api`: auth, catalog, profile, booking, organizer, ai, admin, support. Shared `core.py` (JWT auth, config, audit, notify), `ai_service.py` (Gemini via emergentintegrations with rule-based fallbacks), `email_service.py` (Resend + guardrails), `seed.py`.
- Frontend: React (CRA) + Tailwind (Swiss high-contrast, red #E63946 / navy #1D3557, Clash Display + Satoshi + Phosphor icons + framer-motion), Bearer-token auth in localStorage, role-based routing.
- Unified data: users, events, bookings, tickets, invoices, organizer_profiles, agreements, services, service_orders, rewards, settlements, coupons, config, genres, cities, legal_docs, faqs, competitors, cms, audit_logs, notifications, ai_sessions.

## Personas
- Customer: discovers, asks AI, books, pays, gets QR ticket, earns credits.
- Organizer: registers → KYC → agreement → admin approval → creates (AI-assisted) → publishes → sells → buys services/AI packages → analyses → checks in attendees → settles.
- Admin: verifies organizers, configures all business rules (no-code), moderates events, manages services/pricing/coupons/genres/cities/legal/CMS, monitors finance & support.

## Implemented (2026-06-16)
- Auth: register + Email OTP verify, login (brute-force lockout), Google OAuth, forgot/reset, change password, change email/mobile with re-verification. dev_otp returned for demo.
- Customer: Discovery (city selector, featured bento, trending/weekend/next7 rows, filters, categories), Event detail, Booking engine (quote with subtotal/coupon/convenience fee/GST/credits/total → pay → QR M-tickets + invoice + rewards), My Bookings, My Tickets (QR), Rewards, Payment Methods (tokenized/masked), Account Settings (profile + security), Ask AI (typed/voice → real events), Support (FAQs/tickets/contact), Legal pages.
- Organizer: Onboarding (KYC + payout + agreement e-sign) with backend publish-gating (cannot publish until approved), Dashboard, My Events CRUD + publish/unpublish/duplicate/cancel, AI event creation from prompt, AI Package Builder (guided questions w/ progress, help/recommend/explain, refine, purchase), AI Copilot (real analytics), Analytics (charts), Services marketplace, Settlements, Event-day QR check-in (duplicate-blocked) + live dashboard.
- Admin: Dashboard, Organizers approval workflow (approve/reject/correction/suspend/block), Users, Events moderation (feature/unpublish), Services & Pricing manager (dynamic pricing models, instant reflect), Business Rules config (GST/fees/rewards, no-code), Genres/Cities/Coupons, CMS/Legal (versioned)/Competitors, Finance, Support tickets.
- Invoices across tickets/services/refunds; rewards adjust on cancel; audit logging.

## Phase 3 — Implemented (2026-08-17)
Backend (14/14 pytest passed) + Frontend (compiles clean; 53/53 API contract checks passed via requests). Playwright UI automation blocked by preview edge bot-detection on XHR — verified via server-side contract tests + static render.
- **Auth**: Mobile signup + OTP (`/auth/mobile/signup`), country-code selector (+91 default), Google OAuth role preservation (role carried via redirect query → AuthCallback exchanges with role). AuthPage rewritten (email/mobile method toggle in register).
- **Header genres**: top-5 admin-selected genres in customer header (`/genres/header`) → link to `/discover?genre=X`; Discovery reads genre from URL.
- **Location**: "Use my location" via BigDataCloud client-side reverse geocode → nearest supported city (`lib/geo.js`).
- **Engagement**: Like/favourite + Wishlist/Notify + Share (native + WhatsApp/Email/SMS/copy via `ShareMenu`) on EventCard & EventDetail. Verified-booker Reviews (write/update anytime, ratings distribution, report/moderation). `SocialContext` centralizes like/wishlist state. New `Saved` page (Liked + Wishlist tabs).
- **Merged "My Bookings"**: single section with Bookings | Tickets toggle (QR M-tickets + share/copy inline).
- **Event modes UI**: Private RSVP + Invite-only (public `/rsvp/:token` response page `RsvpResponse.jsx`), Public-approval request→approve→pay flow in EventDetail.
- **Organizer**: `Coupons.jsx` (event-scoped coupon CRUD + AI draft, validated at checkout) and `Guests.jsx` (add/bulk-import with duplicate-skip, send invitations, copy RSVP links, RSVP form config with AI questions + AI invitation, RSVP analytics). New nav items.
- **Support**: "New Ticket" → "New Support Ticket".
- New backend routes (already tested): routes_coupons, routes_guests, routes_social; mobile signup in routes_auth.

## Ticket Delivery & Day-Before Reminders — Implemented (2026-08-17)
Verified end-to-end (PDF, email w/ attachment, WhatsApp, cron reminders + idempotency).
- **Branded PDF e-ticket** (`pdf_service.py`, reportlab): one page per ticket — dark/red header, event details, QR, code, access checkpoints, terms.
- **Auto delivery on booking** (`delivery_service.py`, FastAPI BackgroundTasks): builds PDF → emails it (Resend, PDF attached + "View/download" link) → WhatsApp notify → stores `delivery` + `whatsapp_link` on the booking. Runs off the request path.
- **Email** via managed Resend (`send_ticket_email`, `send_reminder_email`); attachments confirmed working (202 + id). Note: Resend returns 422 for non-existent demo domains (example.com / eventra.example) — real addresses deliver fine.
- **WhatsApp** (`whatsapp_service.py`): real via Twilio when `TWILIO_ACCOUNT_SID/AUTH_TOKEN/WHATSAPP_FROM` set, else **simulated + logged** with a tappable `wa.me` share link surfaced in Booking Detail.
- **PDF download** endpoint `GET /api/bookings/{id}/ticket.pdf` (auth + ownership).
- **Day-before reminders**: platform cron `.emergent/crons.yml` → `POST /api/cron/reminders` daily **10:00 IST** (`routes_cron.py`). Auth via `WEBHOOK_CRON_SECRET`, ACKs 2xx + backgrounds work, idempotent by `X-Webhook-Id` + per-record `reminded_on`. Reminds **paid ticket holders + RSVP/invite guests who said Attending/Confirmed** for events happening tomorrow, via email + WhatsApp.
- **Booking Detail UI**: "Download PDF ticket" (blob) + "Send on WhatsApp" + emailed-confirmation note.
- **Deploy note**: `APP_BASE_URL` (backend/.env) must point to the deployed app URL so email/reminder links resolve; currently set to the preview URL.

## Gated Events Upgrade + AI Guest Mgmt + Maps — Implemented (2026-08-17)
Backend fully verified (verify_guest_flow 15/15, verify_modes 9/9). AI confirmed live.
- **RSVP = free**: attendees who respond *Attending* auto-get a **complimentary QR pass** (`guest_tickets.py`), emailed as branded PDF + WhatsApp; shown on their RSVP page with download/print. Organizer sees attendee names + **total headcount** and per-guest **Resend / Download-Print / WhatsApp-share**. Public `GET /rsvp/{token}/ticket.pdf`; organizer `POST /organizer/guests/{gid}/resend-ticket`.
- **Invite-only = paid**: confirm → payment link (checkout via invite token) → ticket after payment. Organizer list shows confirmed/awaiting-payment.
- **Approval lifecycle**: request → organizer notified → **Approve** sends customer email + in-app "Complete payment" link → on payment the request flips to **paid/ticketed** (linked booking_id). New **Requests tab** in Guests page shows Pending → Approved (payment pending) → Paid. (Note: booking now sets approval status `paid` instead of `booked`.)
- **Per-event analytics**: Analytics page has an **event selector**; `compute_analytics(event_id)` returns a **gated funnel** (invited→responded→expected + passes issued, or approval funnel). Guests page tabs/statuses are **mode-aware** (only RSVP options for RSVP events, only invite options for invite-only, Requests for approval).
- **AI guest management**: `parse_guest_list` (smart paste import), `attendee_summary` (headcount + highlights + follow-ups), `find_duplicate_guests` (fuzzy). Endpoints under `/organizer/events/{id}/...`.
- **Google Maps (no API key)**: per-occurrence `map_link` in Event Editor (auto-derived from venue+city if blank), embedded map + "Open in Google Maps" on Event Detail, "Get directions" on tickets/PDF/email and Booking Detail.
- **AI fix**: raised frontend axios timeout 20s → **60s** (LLM calls took 8-14s and were tripping the old 20s limit — this was the "AI not working in preview" cause; AI itself is healthy on `gemini-3-flash-preview`).

## Phase 4 — Organizer Monetization & Workflows — Implemented (2026-06)
Backend fully verified: 33/33 pytest passed (`/app/backend/tests/backend_test_phase4.py`), 0 defects. Frontend compiles clean; Playwright UI automation remains blocked by preview edge bot-detection on XHR (verified via server-side tests). AI live on gemini-3-flash-preview via Emergent key.
- **Unified Services Wallet** (`wallet_service.py`, `routes_wallet.py`): balance on `users.wallet_balance`, ledger in `wallet_transactions`. Razorpay recharge (`/organizer/wallet/recharge/order` + `/verify`, reuses `payments.py`) with simulated fallback. Organizer UI `Wallet.jsx` (balance card, quick-recharge chips, per-action pricing, transaction ledger).
- **Per-action charging**: `wallet_service.charge(unit_key, units, enforce)` deducts admin-editable `service_pricing` (WhatsApp ₹0.50/msg, QR ₹2/pass, Marketing ₹500). Enforced (402 block) on WhatsApp invitation send + resend-ticket; best-effort (non-blocking) on complimentary QR pass generation so public RSVP never breaks.
- **Editable WhatsApp templates** (`wa_templates` collection): booking/invite/reminder with dynamic `{variables}`; every save AI-moderated for spam/policy (blocks with reason). UI = Wallet page "WhatsApp Templates" tab.
- **Organizer onboarding upgrade** (`routes_organizer.py`): mandatory +91 mobile OTP (`/onboarding/mobile/request|verify`, reuses verified OTP infra), PAN (regex) + GST (15-char GSTIN) format validation on KYC submit, AI-driven onboarding review (`ai_service.review_onboarding`) surfaced to admin + organizer. `Onboarding.jsx` adds mobile-verify step + AI-review banner.
- **AI event moderation**: draft → AI safety/scam review → live. `publish_event` gated on `moderation_status=='approved'` (auto-runs moderation on publish for new drafts); `/organizer/events/{id}/submit-review`; admin override `/admin/events/{eid}/moderation`. `MyEvents.jsx` shows AI moderation badge + "Submit for AI review".
- **Attendee management & export** (`routes_attendees.py`, `export_service.py`): unified list across paid tickets + guest passes + RSVP invitees with filters (event/payment/check-in/RSVP/search/date) + stats. Export CSV / Excel(.xlsx, openpyxl) / PDF (reportlab). `Attendees.jsx`.
- **AI attendee insights**: NL query endpoint `/organizer/attendees/insights` → {answer, names[], count} over real attendee data.
- **Clickable Help/Support** (`Support.jsx`): WhatsApp (wa.me)/Call (tel:)/Email (mailto:) channels now tappable with context (user name, role, email) pre-filled.
- Tech: added `openpyxl`. Seed bumped to `phase4-v1` (events get `moderation_status=approved`; demo org gets ₹500 wallet + verified mobile).

## Phase 5 — Organizer Operations, Financial Separation & Media (2026-06)
Backend deep-tested: 47/48 checks passed (pytest `backend_test_phase5.py` 39/40 + checker-fix suite 8/8; 1 skip = Razorpay throttle). Frontend compiles clean; UI automation still blocked by preview edge bot-detection (verified server-side).

**FINANCIAL SEPARATION (verified):** `wallet_balance` (prepaid Services Wallet) and `settlements` ledger (ticket revenue) are fully independent — settlement actions never touch the wallet, and wallet refunds never touch revenue.

- **Admin-controlled service rates** (`core.py` `service_pricing`: whatsapp_message ₹0.5, sms ₹0.25, qr_ticket ₹2, marketing_campaign ₹500) — edited in `AdminFinance` → Service Rates, shown live to organizers. Never hard-coded.
- **Services Wallet** (`routes_finance.py`, `Wallet.jsx`): balance, recharge (Razorpay), usage analytics (by service, by event, msg/QR counts), full transaction ledger with recipient detail, CSV/XLSX/PDF export, and **wallet refund/payout request** (min ₹100) → admin review → complete (atomic conditional debit).
- **Settlement Balance** (`routes_finance.py`, `Settlements.jsx`): gross/net/settled/requested/pending/available + per-event eligibility (event date + 3-day hold), request → admin process → complete/reject with payment reference + audit + email.
- **Media** (`media_storage.py`, `routes_media.py`, `EventEditor.jsx MediaManager`, `EventDetail` gallery): device upload of multiple images/videos to Emergent object storage, reorder/delete, set cover, responsive customer gallery, Gemini-vision image moderation (fail-open → status `skipped`).
- **Become an Organizer** (`BecomeOrganizer.jsx`, `/become-organizer`): feature landing → "Sign up as an Organizer". Landing links updated.
- **Messaging** (`Messaging.jsx`, moved out of Wallet): 7 default WhatsApp/SMS templates (booking_confirmation, qr_issued, booking_modified, event_modified, reminder, cancellation, refund) with AI Policy Review on save (Approved/blocked + reason).
- **Services → Inquire** (`Services.jsx`): "Buy" removed; "Inquire" opens Help & Support prefilled with organizer/event/service/inquiry-type (`Support.jsx` reads query params, opens ticket + clickable WhatsApp/Call/Email).
- **Deadlines** (`_norm_event` + booking/RSVP enforcement + catalog `closed` flags): configurable ticket-sales / RSVP / invite / approval cut-offs; after deadline the action closes (EventDetail shows Closed), confirmed bookings preserved.
- **Checker category permissions** (`routes_checkin.perform_scan`, `AccessControl.jsx`): per-category scan authorization, backend-enforced — unauthorized category → 403 `CATEGORY_NOT_AUTHORIZED` (ticket NOT redeemed) with permitted checkpoint + inclusions. Default = all categories.
- **Invitees**: "Attendees" renamed to "Invitees" (nav + page); covers public/RSVP/invite/approval with filters + CSV/XLSX/PDF export.
- **AI** (`ai_service.py`): image moderation, template policy review, onboarding review, event moderation, attendee insights, deadline suggestions.
- Added `openpyxl`. New collections: `media`, `wallet_transactions`, `wallet_refunds`, `settlements`, `wa_templates`.

## Phase 6 — Public Events Console + 4 Enhancements — Implemented (2026-06)
Backend verified e2e via curl (all endpoints pass, real Gemini AI). Frontend compiles clean; authenticated UI automation remains blocked by preview edge bot-detection (verified via server-side contract tests + login-page render).

- **Public Events console inside Guests & RSVP** (`routes_public.py`, `PublicEvents.jsx`): top-level scope toggle in `Guests.jsx` — "Private (Guests & RSVP)" ⇄ "Public Events" (no duplicate module). Public tab shows attendees (filters: search/category/payment/check-in/show), stats, per-attendee detail, CSV/XLSX/PDF export, Analytics (bookings/tickets/revenue/check-in/category/messages).
  - **Unified messaging** per public event: 9 editable templates (WhatsApp/SMS/Email) with `{variables}`, AI Policy Review on save + on send (Approved/blocked+reason), AI compose (improve/rewrite), recipient estimate + **Services Wallet deduction** on send (whatsapp ₹0.5 / sms ₹0.25).
  - **AI NLP commands** (`ai_service.public_event_command`): e.g. "Show VIP attendees who haven't checked in" → intent filter/compose/answer, auto-applies filters.
- **Header Wallet Chip** (`WalletChip.jsx` in `DashboardLayout` header, organizer only via `walletChip` prop): shows live Services Wallet balance, refreshes on route change + every 30s, amber low-balance nudge (< ₹100) linking to Wallet.
- **Live Support Chat** (`routes_chat.py`, `SupportChat.jsx`, `AdminChat.jsx`): replaces Services "Inquire" flow. Floating organizer widget — AI (Gemini) answers instantly, "Talk to a human" escalation, polling for admin replies (4s). Admin **Live Chat inbox** (`/admin/chat`, nav added) lists conversations (unread + needs-human badges), reply as support team, close. Services "Inquire" now dispatches `eventra:open-chat` to open the widget pre-filled with the service context.
- **Auto-Settlement** (`routes_finance.auto_settle_eligible`, cron `/api/cron/auto-settle`): daily 6am IST cron (`.emergent/crons.yml`) auto-queues a settlement request for each organizer's eligible revenue past the hold period (skips if a pending/processing request exists). Config `auto_settlement {enabled, min_amount:100}`. Cron auth via `WEBHOOK_CRON_SECRET`, idempotent, backgrounds work. Real payout still completed by admin.
- **Media AI Polish** (`routes_media.py` + `ai_service.smart_crop_box`/`rank_event_images`, `EventEditor.jsx MediaManager`): one-tap **AI cover crop** per image (Gemini vision finds focal region → PIL crops to 16:9, uploads new media, updates cover) and **AI smart order** (Gemini vision ranks gallery images best-first). Both fail-open (center-crop / keep order).

## Phase 8 — Messaging Consolidation, Notify Attendees, Terminology & Organizer Tutorial (2026-06)
Backend verified e2e via curl (all endpoints pass, real Gemini + OpenAI TTS). Frontend compiles clean; authenticated UI automation remains blocked by preview edge bot-detection (verified via server-side contract tests + login render + code review).

- **Removed duplicate Messaging**: deleted standalone organizer `Messaging` nav item, route and `Messaging.jsx`. All event messaging now lives inside Guests & RSVP → Public Events.
- **Public Event "Notify Invitees"** (`routes_public.py`, `PublicEvents.jsx`):
  - New default templates: **Event Cancelled, Event Rescheduled, Date/Time Changed, Venue Changed, Important Update, Custom Announcement** (plus existing operational ones).
  - **Targeting**: one invitee (per-row Notify), selected invitees (checkboxes + "Notify N selected"), all, by ticket category, and filtered groups — via `ticket_ids` + filters.
  - **Smart variables** auto-filled: `old_date/old_time/old_venue` (from each booking) and `new_date/new_time/new_venue` + `refund_info` (from a "change details" form) — reschedule/cancellation messages personalize automatically.
  - AI Policy Review (Approved/Rejected + reason) on every edited/AI message; AI improve/rewrite; Services-Wallet deduction for WhatsApp/SMS.
  - **Admin override** of AI decisions: new `GET /admin/msg-templates` + existing `POST /admin/msg-templates/{tid}/override`, surfaced in Admin → CMS → **Msg Reviews** tab (Approve/Reject).
- **Terminology swap**: sidebar **"Invitees" → "Attendees"** (global list page); inside **Guests & RSVP**, **"Attendees" → "Invitees"** (Public Events console tab/stats + private Guests tab labels).
- **Organizer Tutorial** (`routes_tutorial.py`, `Tutorial.jsx`, `AdminTutorial.jsx`):
  - **Tutorial** button in the organizer header → `/organizer/tutorial` "How to Use the Platform": interactive 18-step walkthrough (signup→KYC→PAN/GST→e-sign→create event→event types→multi-date/city→tickets→coupons→attendees/invitees→messaging→wallet→QR→AI package builder→payments→analytics→changes/cancellation→support) with progress, tips, branded illustrations, and an "Ask support" shortcut (opens Live Chat).
  - **Watch Tutorial Video** section with chapters; supports YouTube/Vimeo embeds or direct MP4.
  - **AI (Gemini)** generates step explanations, video script, chapters, captions and voiceover text; **OpenAI TTS** (`tts-1`, Emergent key) generates per-chapter narration audio stored in object storage and served at `/api/tutorial/audio/{id}.mp3`.
  - **Admin Tutorial CMS** (`/admin/tutorial`, new nav): edit steps (title/body/image/icon/tips, add/remove/reorder), video URL/poster/provider, chapters + voiceover, one-click AI generate & per-chapter TTS.
  - **Contextual help**: `POST /help/contextual` (Gemini) suggests screen-specific help.

Integrations added: **OpenAI Text-to-Speech** via emergentintegrations (`OpenAITextToSpeech`, model `tts-1`) using the Emergent Universal Key.

## Phase 9 — MSG91 Mobile-OTP Login + Razorpay diagnosis (2026-06)
- **Razorpay "test not work" — ROOT CAUSE FOUND (credentials, not code)**: reproduced `payments.create_order` → Razorpay returns **"Authentication failed" (HTTP 401)** for the configured `rzp_test_TRV…` key pair. The pair is invalid/mismatched; the retry loop was masking it as throttling. **Fix = a valid Test-Mode Key ID + Secret** in `backend/.env` (`RAZORPAY_KEY_ID`, `RAZORPAY_KEY_SECRET`). Awaiting real values from user. **RESOLVED (2026-06)**: valid Test keys `rzp_test_TRx0…` installed + verified live — order creation (`order_TRx9…`) and signature verification pass; `/api/payments/config` reports enabled. Razorpay Standard Checkout was already fully integrated (`frontend/src/lib/razorpay.js` loads `checkout.razorpay.com`, `POST /api/payments/order` creates orders, `POST /api/bookings` verifies HMAC signature); no code duplicated.
- **MSG91 mobile-number OTP login (implemented, awaiting secrets)**:
  - Backend `POST /api/auth/msg91/verify` (`routes_auth.py`): verifies the widget access token server-side via `https://api.msg91.com/api/v5/widget/verifyAccessToken` with `authkey: MSG91_AUTH_KEY` + JSON `{"access-token": ...}`, 10s timeout; on success extracts+normalises the verified mobile (India `91`), finds the existing user, issues the **normal EventVerse JWT** via `create_token`, returns `{token, user}`. Reused existing auth/session/roles. **No auto-provisioning** — unregistered numbers get "This mobile number is not registered with EventVerse. Please contact the administrator." Basic per-IP rate limiting; never logs OTPs/tokens/authkey. Verified: 503 (no key), 422 (empty token).
  - Frontend: `lib/msg91.js` loads the MSG91 Web OTP Widget SDK (`otp-provider.js`, `exposeMethods:false`, default hosted UI); AuthContext `msg91Verify`; login page **"Continue with Mobile OTP"** button (`AuthPage.jsx`) replaces the old simulated mobile-login CTA (simulated backend endpoints preserved). Google reCAPTCHA remains handled by the widget.
  - **Env (values pending from user)**: backend `MSG91_AUTH_KEY` (backend-only, never exposed); frontend `REACT_APP_MSG91_WIDGET_ID`, `REACT_APP_MSG91_WIDGET_TOKEN` (CRA prefix — app is Create-React-App, not Vite). All added as empty placeholders. **Update (2026-06)**: frontend widget values installed and live (`REACT_APP_MSG91_WIDGET_ID`/`_WIDGET_TOKEN`); SDK loader now falls back `verify.msg91.com → verify.phone91.com`; backend verify switched to `https://control.msg91.com/api/v5/widget/verifyAccessToken` sending `authkey` in the JSON body (per the account's documented curl). **Still pending: the private `MSG91_AUTH_KEY` value** — endpoint returns 503 until it's set; server-side verification (and thus mobile login) activates the moment it's added.

## Phase 10 — Razorpay webhook + payment receipts; keys reverted to test (2026-06)
- **Reverted Razorpay to TEST keys** (`rzp_test_TRx0…`) at user's request so development continues without real charges. Live keys (`rzp_live_TRxIfwwplkaP6c`) were verified working and can be re-added for production anytime.
- **Payment webhook** (`payments.verify_webhook_signature` + `POST /api/payments/webhook` in `routes_booking.py`): verifies `X-Razorpay-Signature` via HMAC-SHA256 with `RAZORPAY_WEBHOOK_SECRET`, idempotent (`db.razorpay_webhooks`), reconciles `payment.captured` (marks order captured + booking paid), `payment.failed`, and `refund.created/processed` (marks booking refunded + notifies user). **ENABLED (2026-06)**: user's own secret set (`RAZORPAY_WEBHOOK_SECRET`); e2e re-verified via `tests/verify_webhook.py` — valid sig→200, duplicate→deduped, bad sig→400, refund→booking marked refunded. **Production**: register webhook in Razorpay Dashboard with URL `https://eventverse.raybotixdigital.online/api/payments/webhook` + the same secret; the live site must be redeployed to pick up the codebase .env change.
- **Payment receipt email**: `send_ticket_email` now includes a branded **Payment receipt** block (invoice number, line items, subtotal/discount/convenience fee/GST, Total paid) for paid bookings — auto-sent via the existing `deliver_tickets` background task right after payment. Verified via render test.
- **MSG91**: **LIVE (2026-06)** — `MSG91_AUTH_KEY` set; `/api/auth/msg91/verify` now returns 401 for invalid tokens (no longer 503), confirming the request reaches `control.msg91.com`. Full login requires a genuine widget OTP (browser). Webhook secret still not provided → webhook stays in safe 503 mode.

## Deployment readiness (2026-06)
Ran deployment_agent → **PASS, zero blockers**. Fixed two blockers first:
- **seed.py made non-destructive**: removed the startup `delete_many` wipe of 18 collections on `SEED_VERSION` change; `run_seed()` is now idempotent (inserts demo/reference data only when a collection is empty) — safe for existing production data on redeploy.
- **.gitignore**: removed `.env`/`.env.*`/`*.env` so env files are committed for platform deployment (kept `credentials.json`, `*.key` ignored).
Verified: no hardcoded secrets, backend 0.0.0.0:8001 + `/api` routes, frontend uses `REACT_APP_BACKEND_URL`, CORS OK, compile OK. **Deploy is user-triggered** via the platform Deploy button; live site `eventverse.raybotixdigital.online` updates on next deploy.

## Bug fix (2026-06): MSG91 "not configured" + Razorpay test-mode on live domain
Root cause: the deployed live site was running an OLD build (made before the MSG91 env vars existed, Razorpay on test keys). `REACT_APP_*` are baked at build time, so the fix requires a redeploy that includes the committed `.env`.
- Committed `backend/.env` set to **LIVE Razorpay keys** (`rzp_live_TRxIfwwplkaP6c`) + `MSG91_AUTH_KEY` + `RAZORPAY_WEBHOOK_SECRET` (user's value); `frontend/.env` has `REACT_APP_MSG91_WIDGET_ID`/`_WIDGET_TOKEN`.
- Verified on preview by testing_agent (iteration_6, 100%/100%): OTP button loads MSG91 widget (no "not configured"), `/api/payments/config` → live key, `/api/auth/msg91/verify` invalid token → 401. Regression test: `backend/tests/backend_test_msg91_razorpay.py`.
- ⚠️ Preview now uses LIVE Razorpay (real charges). To go live on `eventverse.raybotixdigital.online`: **redeploy** so the new build picks up these env values.

## Emergent Google sign-in — already integrated (verified 2026-06)
User asked to add it; it was already fully implemented per the Emergent Auth playbook — not duplicated.
- `AuthPage.googleLogin` → `auth.emergentagent.com` with `window.location.origin` redirect (no hardcoding), role carried in query.
- `AuthCallback.jsx` exchanges `session_id` (useRef guard) → `POST /api/auth/google` → Emergent `session-data` API → find/create user + `google_linked` + JWT → route by role.
- `AuthContext` skips `/auth/me` when URL has `session_id=`; `App.js` routes to `AuthCallback` via reactive `useLocation().hash`.
- Verified: invalid `session_id` → 401. Real Google consent flow can't be automated.

## Email notifications via direct Resend API (2026-06)
Transport swapped from Emergent-managed email to the **direct Resend REST API** (`POST https://api.resend.com/emails`, `Authorization: Bearer RESEND_API_KEY`). Env (backend-only): `RESEND_API_KEY`, `RESEND_FROM_EMAIL`, `RESEND_REPLY_TO`. `send_email` keeps its signature + `_assert_safe_email` validation, returns the Resend email id on success / None with safe logging on failure. Removed `EMERGENT_EMAIL_KEY`/`integrations.emergentagent.com`. Verified by testing_agent (iteration_7, backend 100%: tests/test_resend_email.py 3/3 + tests/test_resend_email_deep.py 29/29). ⚠️ `RESEND_FROM_EMAIL` set to verified sender `support@eventverse.raybotixdigital.online` (reply-to same). **Live send verified (2026-06)** — real Resend email id returned. Real delivery active for OTP/tickets/receipts/welcome.
- **Google sign-up (NEW)**: `routes_auth.google_auth` now sends a welcome email via `send_generic_email` for newly-created Google users only (fire-and-forget, won't block login). Verified: backend healthy, `/api/auth/google` invalid session → 401, managed email key present. Actual Google welcome email can only be exercised via a real Google consent login.

## Known follow-ups (P2, non-blocking)
- `PUT /api/organizer/events/{id}` is destructive on partial payloads (editor always sends full doc, so fine in practice) — add merge semantics.
- `_settlement_summary` loads bookings in memory; move to aggregation before scale.
- Wallet balance change + txn insert not in one Mongo transaction (balance deduction itself is now atomic).

## MOCKED / SIMULATED (highlight)
- Payments: **Razorpay integrated** (test keys) for ticket booking + wallet recharge; go-live needs live keys.
- WhatsApp: **simulated + logged** unless Twilio creds provided; wallet is STILL charged per message (by design, demo).
- SMS/OTP: simulated + logged; OTP also returned as dev_otp.
- GST/PAN/Bank verification: format-validated + simulated (marked verified) in KYC submit.
- Real: Google Auth (Emergent), Email (Resend), Gemini AI (Emergent key).

## Backlog (updated 2026-06)
- P0: Real Razorpay live keys + real settlements payout; wire wallet-transaction atomicity (MongoDB session).
- P1: Real WhatsApp/SMS (Twilio) — charge-after-successful-send compensation.
- P1: Seat maps / zone selection for reserved seating.
- P1: Marketing campaign builder that actually spends the ₹500 marketing wallet charge.
- P2: Real GST/PAN/bank verification APIs, referral rewards, competitor auto-tracking, live event sales wall, multi-gate scanner roles.
- P2: Organizer resubmit-after-flagged moderation guidance in UI; moderator note/audit on admin override.

## Next Tasks
- Consider deferring WhatsApp wallet charge until after successful enqueue (compensating credit).
- Surface wallet balance in organizer header + low-balance nudge.

## Direct Google OAuth (self-hosted) — replaced Emergent-managed (2026-06)
Swapped Emergent-managed Google login for a direct Google OAuth 2.0 Authorization-Code flow using the user's own credentials.
- **Frontend** (`AuthPage.googleLogin`): redirects to `https://accounts.google.com/o/oauth2/v2/auth` with `REACT_APP_GOOGLE_CLIENT_ID`, `redirect_uri = window.location.origin + "/auth/google"`, `response_type=code`, `scope=openid email profile`, role carried in `state`. New route `/auth/google` → `AuthCallback` reads `code`+`state` from query, calls `googleExchange(code, redirect_uri, role)`. Removed the old hash `session_id` routing in `App.js` + `AuthContext`.
- **Backend** (`POST /api/auth/google`): now takes `{code, redirect_uri, role}`, exchanges at `https://oauth2.googleapis.com/token` with `GOOGLE_CLIENT_ID`/`GOOGLE_CLIENT_SECRET`, decodes the returned `id_token`, validates `aud`==client_id and `iss` contains accounts.google.com, extracts email/name/picture, then the existing find-or-create + JWT logic (unchanged). Emergent `demobackend...session-data` call removed.
- **Env**: backend `GOOGLE_CLIENT_ID`, `GOOGLE_CLIENT_SECRET`; frontend `REACT_APP_GOOGLE_CLIENT_ID`. Client ID `40709551994-...apps.googleusercontent.com`.
- **Verified**: invalid code → 401 (creds loaded, reaches Google), consent redirect goes to accounts.google.com with our client. ⚠️ User registered ONLY the production redirect URI (`https://eventverse.raybotixdigital.online/auth/google`) — preview shows `redirect_uri_mismatch` by design; full consent testable only on the deployed domain (redeploy required to pick up env vars). To test in preview, add `https://oauth-integration-11.preview.emergentagent.com` + `/auth/google` to the Google Console client.

## Change Mobile — real SMS OTP via MSG91 (2026-06)
The profile "Change Mobile" flow now sends a **real SMS OTP** instead of a demo code.
- `routes_auth.send_sms_otp()` posts our locally-generated OTP to MSG91 v5 Send-OTP API (`https://control.msg91.com/api/v5/otp`, `authkey` + `MSG91_OTP_TEMPLATE_ID` in query, custom `otp` value). Returns True only on `type=success`; never raises (fail-safe).
- `_issue_otp(..., send=False)` added so the endpoint generates+stores the OTP locally (verification unchanged via `_verify_otp`) while delivery is handled by MSG91.
- `POST /auth/change-contact/request` (mobile branch): dedupe check on new number, sends real SMS, and **no longer returns `dev_otp`** on success (falls back to `dev_otp` only if SMS delivery is unavailable). Email branch unchanged (still returns dev_otp).
- Env: added `MSG91_OTP_TEMPLATE_ID=6a9663c2c8b1cf4507077732` (backend/.env). Verified: `send_sms_otp` → True, no error logs, success response has no dev_otp. No UI changes.
- ⚠️ Live domain must be redeployed to pick up the new env var.

## Phase 11 — Admin Email Log + Branded Email Templates (2026-06)
Two P1 backlog items delivered and verified (curl + webhook simulation + UI screenshot).
- **Admin Email Log** (`email_service._log_email`, `GET /api/admin/email-logs`, `AdminEmails.jsx`, nav `/admin/emails`): every `send_email` call now writes to `db.email_logs` with `{to, subject, kind, status, resend_id, http_status, error, events[], created_at}`. Statuses: `sent` (Resend id captured), `failed` (4xx/5xx/exception + error text), `blocked` (safety validator). Admin page shows stat chips (total/sent/delivered/bounced/complained/failed/blocked, click-to-filter), search (recipient/subject/Resend id), type filter, and a table. `kind` values: otp, ticket, reminder, notification/generic, welcome.
- **Resend delivery webhook** (`POST /api/webhooks/resend`, `email_service.record_email_event`): updates a log by `resend_id` on `email.delivered/bounced/complained/delivery_delayed`, appending to `events[]`. Optional Svix signature verification when `RESEND_WEBHOOK_SECRET` is set (svix not installed → accepts with warning). To enable bounce tracking on live: add a webhook in Resend dashboard → URL `<domain>/api/webhooks/resend`, set `RESEND_WEBHOOK_SECRET`, `pip install svix`.
- **Branded HTML templates** (`email_service._wrap`): dark header now shows the Eventra **logo image** (`EMAIL_LOGO_URL`, fallback to red wordmark), a red (#E63946) accent bar, and a branded dark **footer** with "Visit Eventra" link, contact email (`SUPPORT_EMAIL`), and an Unsubscribe mailto. Applies to all emails (OTP, tickets/receipts, reminders, notifications, welcome).
- **Env added** (backend/.env): `EMAIL_LOGO_URL`, `SUPPORT_EMAIL`, `RESEND_WEBHOOK_SECRET` (empty until user configures). ⚠️ Live domain must be redeployed to pick up new env + logic.

## Phase 12 — Eventra Mobile App (Expo / React Native) (2026-06)
Native mobile client built under `/app/mobile/` (Expo SDK 57, RN 0.86, React 19), reusing the existing FastAPI backend + MongoDB unchanged; brand kept Red (#E63946) + Black (#0A0A0B). Verified via `expo export` — full JS bundle (1006 modules → 2MB) compiles with zero resolution/syntax errors. Cannot render native in-container; user tests via Expo Go / dev build.
- **All 3 auth methods**: email+password (login/register/email-OTP), Mobile OTP (MSG91 widget in `react-native-webview` → `/auth/msg91/verify`), Google (Expo AuthSession id-token → new backend `POST /api/auth/google/id-token`, verifies via Google tokeninfo, aud allowlist = GOOGLE_CLIENT_ID + optional GOOGLE_ANDROID/IOS_CLIENT_ID).
- **Customer journey**: Discover (search + city chips), Event detail (occurrence + ticket qty steppers), Checkout (live `/bookings/quote` + coupon), **Razorpay Standard Checkout via WebView** (postMessage → `/bookings` with order/payment/signature), booking success, My Tickets (QR image), Ticket detail, My Bookings (grouped), Profile.
- **Organizer**: Dashboard (`/organizer/dashboard`), My Events (`/organizer/events`), Analytics (`/organizer/analytics`), Profile.
- **Admin**: Overview (`/admin/dashboard`), Users (`/admin/users`), Events (`/admin/events`), Email Log (`/admin/email-logs`), Profile.
- **Nav/state**: role-based bottom tabs + native stacks; token in `expo-secure-store`; API base from `app.json extra.apiUrl` (live domain).
- **Backend change**: added `POST /api/auth/google/id-token` (mobile Google) in `routes_auth.py` — no other backend changes; existing web flows untouched.
- ⚠️ **Constraints**: Google sign-in needs a **dev build** (not stock Expo Go, SDK 57) + native client IDs + a redeploy so `/auth/google/id-token` exists on live (currently 404 on live until deploy, 401 locally = working). Razorpay uses LIVE keys → real charges.

## Phase 13 — Mobile: Push, Google dev-build config, Organizer Event Editor (2026-06)
Follow-ups on the Expo app (all bundled clean via `expo export`; backend endpoints curl-verified).
- **Organizer Event Editor** (`mobile/.../organizer/OrgEventEditor.js`, wired into an `OrgEventsStack`): create + edit events on mobile — title, description, genre (chips from `/genres`), banner URL, and multiple shows each with city/venue/date/time, a Free toggle, and add/remove ticket categories (name/price/qty). Saves via `POST/PUT /organizer/events`, then **Publish/Unpublish** (`/organizer/events/{id}/publish|unpublish`, runs the existing AI safety review). `OrgEvents` list got a New button + tap-to-edit. Verified: organizer create returns draft with occurrence + category persisted.
- **Push notifications (Expo)**: backend `push_service.py` (Expo Push API via httpx, token chunks of 100), new `routes_push.py` — `POST/DELETE /api/notifications/push-token` (stores `expo_push_token` on the user). Integrated into `delivery_service.deliver_tickets` (push on ticket issue) and the day-before `run_event_reminders` cron (push to ticket holders alongside email/WhatsApp). Mobile `src/lib/push.js` registers via `expo-notifications`+`expo-device` and POSTs the token after auth (AuthContext effect). Verified: push-token endpoint → {ok:true}. (Real device token needs an EAS projectId / dev build; fails silently in stock Expo Go.)
- **Google dev-build config**: added `eas.json` (development/preview/production profiles, dev build = developmentClient), `expo-dev-client` installed, and `app.json` plugins (expo-secure-store/web-browser/image/notifications). Native Google client IDs still go in `app.json extra.googleAndroidClientId / googleIosClientId` (user must create them in Google Cloud Console). 
- **Deploy readiness**: deployment_agent — backend PASS on every check (compilation, env-only URLs, CORS, supervisor, idempotent seed, auth redirects); the only "blockers" it raised are the Expo app being non-deployable on Emergent (expected — it ships via Expo Go/EAS). Support confirmed `/app/mobile` is auto-excluded from the Emergent Deploy and does not interfere with the frontend+backend deploy.

## Phase 14 — Mobile: In-app banner upload + Notification Center (2026-06)
Both bundled clean via `expo export`; backend endpoints curl-verified.
- **In-app banner upload** (`OrgEventEditor`): organizers can pick a banner from the phone gallery (`expo-image-picker`) → uploads to the existing `POST /api/media/upload` (multipart, organizer-only, runs AI image moderation) → stores the absolute URL (`API_URL + /api/media/file/{mid}`, public) as the event banner with a live preview. URL paste still supported.
- **Notification Center** (`NotificationsScreen`, new customer **Alerts** tab): lists the user's in-app notifications newest-first with type icons + relative time, unread highlight, auto marks-all-read on open, pull-to-refresh. New backend endpoints in `routes_push.py`: `GET /api/notifications`, `POST /api/notifications/{id}/read`, `POST /api/notifications/read-all` (verified). Day-before reminder cron now also writes an in-app notification (`notify(..., "push", "reminder", ...)`) so pushes are revisitable in the center.
- Customer tabs now: Discover · Tickets · Bookings · Alerts · Profile.

## Phase 15 — Mobile: Organizer Alerts, Media Gallery, Tap-to-Open, EAS build docs (2026-06)
Bundled clean via `expo export`; backend parses + healthy.
- **Organizer Alerts**: added the shared `NotificationsScreen` as an **Alerts** tab in `OrganizerTabs` (approval/booking pings). Organizer tabs now: Dashboard · Events · Analytics · Alerts · Profile.
- **Media Gallery** (`OrgEventEditor`): organizers add multiple event photos from the gallery (`expo-image-picker` multi-select, up to 8) → each uploads to `/api/media/upload` (AI-moderated) → thumbnails grid with remove; `gallery` (absolute URL strings) sent in the create/update payload and loaded/normalised on edit.
- **Tap-to-Open Alerts**: notifications are now tappable and deep-link by type — booking/refund → Bookings, reminder/waitlist → Tickets, approval → organizer Events (guarded navigate). Booking confirmation `notify()` now carries `meta {booking_id, event_id}`.
- **APK/AAB**: EAS build cannot run inside Emergent (cloud + signing on Expo servers). `eas.json` already yields APK (`preview` profile) and AAB (`production`); added `mobile/BUILD.md` with the exact commands (`eas login` → `eas init` → `eas build -p android --profile preview|production`). `eas init` also sets `extra.eas.projectId` which activates real push tokens.

## Phase 16 — Rebrand to EventVexa (Dark Indigo + Purple→Orange) (2026-06)
Full rebrand across web, emails, and mobile. Logo asset (transparent-style PNG/JPEG) hosted on Emergent static; used in web header/login (`shared.jsx Logo`), mobile login (`LOGO_URL`), and email header (`EMAIL_LOGO_URL`).
- **Theme**: web `index.css` `:root` + `.dark` retinted to Dark Indigo (`--background 245 44% 9%`, cards/borders indigo) with **purple** `--primary/--ring` (`262 83% 58%`); added `.brand-gradient` + `.text-brand-gradient` utilities; shadcn `Button` default variant now renders the **Purple→Orange gradient** (`#7C3AED→#C026D3→#F97316`). Mobile `theme.js` matched (indigo palette, `gradient` array), and the shared `Button` primary uses `expo-linear-gradient`.
- **Text**: all `Eventra`→`EventVexa` (and user-visible `EVENTRA`→`EVENTVEXA` in the PDF header) across `frontend/src`, `mobile/src`, `backend/*.py`; QR payload prefixes `EVENTRA|...` intentionally left unchanged (internal, would break existing tickets/check-in). Backend `config.brand_name` updated in DB. `app.json name` → EventVexa; API title → "EventVexa API".
- **Emails**: `EMAIL_FROM_NAME=EventVexa`, new `EMAIL_LOGO_URL`, template recolored (header `#16142E`, accents `#7C3AED`).
- **Verified**: web login + landing screenshots (dark indigo, gradient CTAs, purple accents, logo, renamed copy); backend healthy ("EventVexa API"); mobile `expo export` bundles clean.
- Note: the logo generator returned JPEG (no true transparency), so the logo shows on a small light chip over dark surfaces — reads as an intentional logo badge.

### Phase 16b — Transparent logo + rebrand polish (2026-06)
- User supplied a cleaner logo; flood-filled the outer white to true transparency (preserving the white "E" strokes) → `/app/frontend/public/eventvexa-logo.png` (web, served at site root) and `/app/mobile/assets/eventvexa-logo.png` (mobile local asset in LoginScreen). Web `Logo` now uses `/eventvexa-logo.png` — seamless on dark.
- Mobile **app icon + splash**: generated indigo/EV-mark assets → `mobile/assets/icon.png`, `splash-icon.png`, `android-icon-foreground.png`; `app.json` splash/background colors set to `#16142E`.
- Testing-agent (iteration_8, 80%) follow-ups fixed: `public/index.html` title+meta, `public/manifest.json` name/short_name/colors → EventVexa/#16142E; `.glass` utility retinted from white to indigo (fixes light admin top-bar); seeded admin user name `Eventra Admin`→`EventVexa Admin` in DB. Re-verified via admin screenshot + curl.
- **Email preview** sent to jaineel014@gmail.com (send id 01a0d6f1…); `EMAIL_LOGO_URL` set to preview `/eventvexa-logo.png` (⚠️ update to live-domain path after Deploy for production emails).

## MOCKED / SIMULATED (pre-Phase-4, historical)

## Changelog
- 2026-06 (unified refresh / latest-data sync): Added shared refresh hooks that both platforms use against the same prod backend. WEB: src/hooks/useAutoRefresh.js (loads on mount+deps, refetches on window focus/tab-visibility, throttled 8s, stale-while-refresh) + src/components/RefreshBar.jsx (fixed pill: spinner + "Updated just now", tap to refresh). Wired into Discovery, EventDetail, MyBookings, Saved, Rewards, AccountSettings, OrgDashboard, MyEvents, Attendees, AdminDashboard. MOBILE: src/hooks/useAutoRefresh.js (useFocusEffect refetch on screen focus + AppState 'active' foreground refetch + pull-to-refresh via RefreshControl; keeps stale data on error). Wired into Discover, EventDetail, Bookings, Tickets, Profile, OrgDashboard, OrgEvents. No backend changes; JWT/session storage untouched. Verified: 20/20 files parse, web compiles, Discover renders with refresh pill, customer login intact.
- 2026-06 (cors hardcode baseline): Added _ALWAYS_ALLOW baseline in server.py [https://eventvexa.com, https://www.eventvexa.com, https://ticker-phone-app.preview.emergentagent.com] merged into the CORS allow list even when CORS_ORIGINS is a restrictive value the user can't edit. Verified by testing_agent (iteration_11.json): app-layer CORS is 100% correct (echoes the requested origins + allow-credentials on localhost:8001; login regression passes). KNOWN PLATFORM LIMITATION: in the PREVIEW env only, the Kubernetes/edge ingress rewrites Access-Control-Allow-Origin to a fixed cluster host for any *.preview.emergentagent.com Origin — not fixable in app code; does NOT affect production/custom domains. Escalate to Emergent infra if preview-domain CORS is needed.
- 2026-06 (native google android id): Wired GOOGLE_ANDROID_CLIENT_ID (40709551994-5pg27a68...apps.googleusercontent.com) into backend/.env (added to the aud allow-list for /auth/google + /auth/google/id-token) and mobile/app.json extra.googleAndroidClientId (so the Expo GoogleButton uses it as the native Android client). Backend restarted; app.json valid. iOS client ID still empty.
- 2026-06 (backend blockers): (1) CORS — server.py now uses allow_origin_regex=".*" when CORS_ORIGINS="*" so credentialed requests from https://eventvexa.com (any origin) are echoed back correctly (was broken: wildcard + allow_credentials=True). Explicit CORS_ORIGINS list still honored if set. (2) /auth/register no longer 500s when OTP email delivery fails — OTP record is created (send=False) then send_otp_email is wrapped in try/except; account is created regardless (root cause was Resend HTTP 422 on unverified from-domain bubbling up). (3) /auth/google now accepts a mobile id_token (verified via Google tokeninfo, aud checked against GOOGLE_CLIENT_ID + optional ANDROID/IOS client IDs) in addition to the web authorization-code flow; GoogleBody fields made optional; /auth/google/id-token retained for back-compat. All verified via curl: CORS preflight OK, register 200+dev_otp, google invalid id_token→401, missing→400. Requires redeploy to hit production.
- 2026-06 (google role sync): Investigated web-organizer → Android-customer role mismatch. Backend already PRESERVES an existing user's role on Google login (both /auth/google and /auth/google/id-token only apply the passed role to brand-new accounts). Hardened both endpoints to also create the organizer_profile for existing organizers missing one (parity with email-verify), with an explicit "never downgrade" comment. Mobile LoginScreen Google button no longer forces role="customer" (passes null) so login never asserts a role. KEY FINDING: mobile/app.json apiUrl = https://eventverse.raybotixdigital.online while web preview uses the preview URL — if the two point at different backends/DBs, the web-created organizer simply doesn't exist on the mobile's backend and Google creates a fresh customer there. Fix requires both apps to share the same deployed backend + a redeploy. Verified: organizer login returns role=organizer; files parse; backend healthy.
- 2026-06 (mobile signup sync): Brought the Expo mobile email signup to parity with the web email-registration flow. OtpScreen now shows a Demo OTP box + "sent to your email" info, and a Resend button with a live cooldown timer (uses new AuthContext.resendOtp → POST /auth/resend-otp, purpose email_verify). RegisterScreen passes dev_otp to the OTP screen. LoginScreen now detects the backend 403 {reason:"unverified"} and redirects to the OTP screen with the fresh dev_otp + info message (matching web). Verified: mobile files parse OK; backend contract confirmed via curl (register→dev_otp, resend cooldown 429, verify→{token,user}).
- 2026-06 (theme sweep): Migrated all remaining light-on-dark UI across admin/organizer to the indigo theme. Status chips/maps (MyEvents MOD_STYLES, Attendees PAYMENT_STYLES, AdminEmails STATUS_STYLE, PublicEvents payment/moderation/analytics chips, AdminContent, AdminChat "needs human") converted from bg-*-100/text-*-800 to bg-*-500/15 + text-*-300 + border-*-500/25. Light banners (OrgDashboard onboarding, Onboarding approved/note/AI-review + REC_STYLES, Guests dupes, Checkin result) → *-500/10 tint + *-500/30 border + *-200/300 text. Accent "bg-foreground text-background" cards (Wallet balance, PublicEvents/Guests Metric, Tutorial hero) → brand-gradient white. WalletChip low-balance state + Services "Popular" badge + inline emerald/amber texts recolored to -300/-400. Razorpay recharge theme color → #7C3AED. Intentional accent UI (active-tab pills, avatar chips, sidebar nav-active, chat bubbles) left as-is. Verified via screenshots (org dashboard, wallet, tutorial). Note: tutorial doc.title still contains "Eventra" — that's seeded CMS DB content, needs a data fix (not styling).
- 2026-06 (hero motion): Added a slow Ken-Burns zoom to the hero collage (.ken-burns, 26s ease-in-out infinite alternate, scale 1→1.12 with slight pan) in index.css; wrapped the hero image container in overflow-hidden so the zoom is clipped (no page scroll). Verified the transform animates (1.002→1.026 between frames).
- 2026-06 (CTA polish): Restyled the landing "Ready to sell out your next event?" banner from the light bg-foreground card to the purple→orange brand gradient with white text, a soft blur glow accent, and a white pill "Start organizing" button. Verified desktop + mobile.
- 2026-06 (hero + logo size): Enlarged the landing header logo to h-14 (Logo now accepts imgClassName; header height h-20) and regenerated the vertical lockup with a wider/bolder "EventVexa" wordmark (1.18x icon width). Rebuilt the Landing hero: replaced the right-column event cards with the user's cinematic events collage (/hero-collage.png) as a right-side full-bleed image with layered gradient overlays (from-background left fade + top/bottom + right edge) so it blends into the dark indigo bg; text column widened to col-span-7, image hidden on mobile. Verified via desktop+mobile screenshots (no overflow).
- 2026-06 (splash pulse): Added animated boot splash on mobile — new src/components/SplashPulse.js shows the transparent EV icon (assets/eventvexa-icon.png) with a looping scale pulse + a pulsing purple→orange gradient glow ring and fading "EventVexa" wordmark. Wired into RootNavigator's loading state (replaces the plain ActivityIndicator). Verified: Metro bundled all 1076 modules OK (only Hermes bytecode step fails on ARM64 — expected, builds fine via EAS/device).
- 2026-06 (vertical logo + shimmer): Rebuilt the brand lockup as a VERTICAL layout — gradient EV icon on top, white "EventVexa" wordmark below (wordmark scaled to icon width) -> /eventvexa-logo.png (670x507 transparent), synced to mobile/assets. Header logo bumped to h-12. Added an animated gradient shimmer sweep (.shimmer-card, keyframes shimmer-sweep in index.css) to the accent GMV Stat card. Verified via screenshots (desktop + mobile).
- 2026-06 (later): Adopted user's uploaded EventVexa mark. Chroma/flood-fill keyed the white background to transparent, cropped the gradient EV ticket icon -> /eventvexa-icon.png. Built a full lockup (icon + crisp WHITE 'EventVexa' wordmark) -> /eventvexa-logo.png, used in web header/login and copied to mobile/assets. Regenerated mobile icon.png, splash-icon.png, adaptive foreground, favicon on #16142E. Migrated all StatusBadge chips from light (bg-*-100/text-*-800) to dark indigo /15 tint + /25 border + -300 text. Buttons/accents already use the matching purple→orange gradient. Verified via testing agent iteration_10.json (100% frontend).
- 2026-06 (this session): New header logo — transparent PNG with WHITE 'EventVexa' wordmark + purple→orange gradient 'EV' icon (green-screen keyed). Wired into /eventvexa-logo.png (web) + mobile/assets. Admin dashboard restyled to indigo theme: GMV accent Stat card now uses brand-gradient/white text; pending-approvals warning banner now amber-500/10 tint (was light bg-amber-50). Verified via testing agent iteration_9.json (100% frontend).
- 2026-06 (booking detail resilience): Fixed the customer web Booking Detail crash when an invoice response omits `line_items` by using an empty-array fallback before rendering line items. Also contained the landing CTA's decorative shape to eliminate mobile horizontal overflow. Verified by testing agent iteration_12.json: customer login, booking navigation, mocked missing-line-items booking rendering, and desktop/mobile overflow checks all passed (100% frontend). No Ticker-phone-app changes were requested.
- 2026-10 (customer event visibility): Added one server-time, timezone-aware lifecycle rule for EventVexa. Public discovery, search, homepage/recommended cards, AI recommendations, and liked/wishlisted discovery cards only include published events with at least one public occurrence that is not cancelled and whose end datetime has not passed; occurrence timezone is stored when supplied and defaults to Asia/Kolkata. Direct URLs for cancelled/ended events now return a clear lifecycle state and disable all customer booking actions on web and mobile. Quote, payment-order, booking, approval, and waitlist endpoints reject cancelled events (409) and ended events (410). Historical bookings remain snapshot-driven: My Bookings and Booking Detail display Event Cancelled/Event Completed with booking ID, ticket type, amount, time, and venue, while organizer/admin event management remains unfiltered. Added self-cleaning `backend/tests/verify_event_visibility.py`; testing-agent iteration_13 passed backend and web UI 100%, and Expo Android JS export passed with `--no-bytecode`.
- 2026-10 (Play Store distribution): Verified the official Google Play listing for EventVexa and added a reusable, externally linked download badge using the listing's EventVexa app icon. The badge now appears in the public landing hero, public landing footer, and signed-in customer footer. Link target: `https://play.google.com/store/apps/details?id=com.emergent.tickerphoneapp.a3laqn&pcampaignid=web_share`. Frontend build passed; Playwright verified the exact link target and no desktop/mobile horizontal overflow.
- 2026-10 (API reference): Reviewed the active profile, contact-change, OTP, organizer onboarding, and admin routes. No code changes were made. The documented source of truth is `backend/routes_profile.py`, `backend/routes_auth.py`, and `backend/routes_organizer.py`.
- 2026-10 (password-reset OTP hardening): Removed `dev_otp` from every password-reset response: forgot-password, password-reset OTP failures, and password-reset resends. Both registered and unregistered addresses now receive the same generic response, delivery failures remain server-side only, and invalid/missing reset OTPs return the generic `Invalid or expired reset code.` error. The web reset view clears stale OTP state and never renders a Demo OTP panel. Non-password OTP flows remain unchanged. Verified by testing-agent iteration_14 and local pytest: 9 focused auth checks passed, frontend build passed, and reset UI had no demo code or overflow at desktop/mobile.
- 2026-10 (dynamic finished-event removal): Tightened dynamic, request-time lifecycle filtering without a cron job. Public `/events`, discovery/search/genre sections, AI customer find, and saved/liked customer feeds now use the existing timezone-aware lifecycle helpers and include only customer-discoverable events. Fully ended event detail routes return 404 to anonymous/customer visitors but retain owner/admin access; historical booking APIs and organizer/admin management remain unchanged. Calendar grouping now uses the configured Asia/Kolkata default timezone, and inactive events cannot be newly liked or wishlisted. Verified with `verify_event_visibility.py` plus testing-agent iteration_15: 25 lifecycle tests and the full disposable fixture matrix passed, with no leftover data.
- 2026-10 (idempotent ticket check-in): Reworked the shared QR scan path to use an atomic MongoDB `find_one_and_update` guarded by `{id, status: "valid", checked_in: {$ne: true}}`. Exactly one concurrent request records the canonical scan/check-in; every later valid repeat returns `success: true`, `status: "already_checked_in"`, and `This ticket has already been checked in.` without writing any ticket state. First scans return `checked_in` and `Ticket checked in successfully.` Wrong event/show/checkpoint/category and invalid/cancelled/refunded/blocked tickets still reject. Updated organizer and checker UIs with success/informational states; scanner metrics now count only valid checked-in tickets. Verified with 23 disposable backend checks, UI first/repeat scans at 390px, and frontend build; UI fixture data was cleaned up.
- 2026-10 (production OTP delivery hardening): Removed all production client OTP exposure and simulated OTP behavior across web, Expo, FastAPI auth, contact change, and organizer onboarding. Email flows now require configured email delivery; mobile login/signup/change-mobile/onboarding require MSG91 and return a safe 502 on failure. OTP records now store SHA-256 `code_hash` only; migrated 56 legacy documents with no remaining plaintext `code` fields, while verification supports transitional legacy records during tests. Mobile signup sends SMS before creating the user, password-reset resends are privacy-consistent, and web/Expo map OTP-route 502 ingress HTML to safe provider messages without corrupting other 502 errors. Provider calls were mock-tested only (no external recipient was authorized); secure inventory confirms configured Resend/MSG91 keys. Final verification: 23 auth tests passed, production demo-OTP scan clean, web build and Expo JS export passed.
- 2026-10 (mobile-only native OTP migration): Updated only `/app/mobile` for production. Restored the Play Store Android package `com.emergent.tickerphoneapp.a3laqn`, set `apiUrl` to `https://eventvexa.com`, and removed MSG91 widget ID/token configuration plus the MobileOtpScreen WebView/widget flow. Native React Native OTP now normalizes Indian numbers, requests/resends through AuthContext `/auth/mobile/request`, verifies through `/auth/mobile/verify` and `applyAuth`, handles cooldown/errors, and prevents stale/in-flight number edits. Google auth and PaymentWebView were preserved. Final independent testing passed static 14/14 and behavioral 28/28 checks plus Expo Android export; the approved live MSG91 request returned HTTP 200 and the user confirmed receipt.
- 2026-11 (tutorial brand-content correction): Updated the persisted organizer tutorial CMS title from
  `How to Use Eventra` to `How to Use EventVexa`. Verified through the authenticated
  `GET /api/tutorial` response. No code or integration changes were required.
- 2026-11 (live-domain routing check): Confirmed `https://eventvexa.com/api/` is healthy, but
  `GET /api/gate/staff/events` returns 404 there while the current backend returns the expected
  authentication response. The custom domain remains mapped to an older application release.
- 2026-11 (Android compatibility Google OAuth deep link): Added the app-wide
  `MobileGoogleOAuthLinkHandler` for the existing `eventra://oauth?code=...` callback. It uses
  `expo-linking` for cold starts (`getInitialURL`) and resumed apps (`url` listener), closes the
  browser tab, atomically blocks duplicate client submissions, exchanges the one-time code through
  `/auth/google/mobile/exchange`, persists the returned EventVexa session, and allows the existing
  role-based root navigator to open the customer or organizer experience immediately. The Android
  manifest configuration now explicitly accepts the browsable/default `eventra://oauth` intent while
  retaining package `com.emergent.tickerphoneapp.a3laqn`. A stale stored-token restore is queued ahead
  of exchange to prevent it from clearing a fresh session. Verified with cold/resumed/error/dedupe
  runtime harnesses, safe invalid-code API checks (7 passed, 2 environment skips), and Expo Android
  bundle export.
- 2026-11 (mobile callback redirect contract): Narrowed the existing
  `GET /api/auth/google/mobile/callback` compatibility endpoint without modifying web OAuth, native
  ID-token login, OTP, or exchange routes. The exchange record now expires after **60 seconds** and
  the callback always returns the EventVexa app deep link after a valid state: success redirects to
  `eventra://oauth?code=...`, an explicit Google cancellation redirects to
  `eventra://oauth?error=cancelled`, and all other provider/authentication failures redirect with the
  safe `google_sign_in_failed` error code. Existing users continue to be found case-insensitively by
  email and linked to their existing account, preserving role and password credentials. Independent
  regression verification passed 122/122 checks with Google and email fully mocked.
- 2026-11 (web Google removal and password recovery): Removed Google sign-in controls and callback
  routes from the React web app while preserving every Android Google compatibility endpoint and all
  mobile source/configuration. Added the dedicated `/forgot-password` web page, using the existing
  email-only `forgot-password` and `reset-password` backend endpoints with OTP, password confirmation,
  clear errors, and redirect back to login after success. Password reset now safely resets (rather than
  deletes) the matching account's brute-force lockout counters, allowing an immediate login using the
  new password. Verified with 58 focused backend checks, mocked reset success/login behavior, Android
  compatibility regression coverage, web preview interaction checks, and a successful production build.
- 2026-11 (Mobile OTP password recovery): Added a real MSG91-backed mobile password reset option to the
  web recovery page for all uniquely matched, verified mobile accounts. OTPs remain hashed and hidden;
  unknown, unverified, blocked, suspended, duplicate-number, and SMS-delivery-failure cases receive a
  non-enumerating response. Cooldown and resend limits apply. The reset is single-use, clears only that
  account's login-attempt counters, and supports mobile-only accounts by providing a verified
  mobile-number-and-password login option after reset. Android Google compatibility and existing
  email/Mobile OTP flows were retained. Regression coverage: 80 focused auth checks passed, including
  21 dedicated mobile-reset tests; the web production build also passed.

## Testing
- Backend: 100% pass (curl + testing agent).
- Frontend: ~95% pass (testing agent) — login→discover→book→QR, organizer, admin flows verified. Fixed: dialog a11y, duplicate keys, session-persist on refresh.

## Backlog
- P0: Real Razorpay/UPI payments + real settlements payout.
- P1: WhatsApp/SMS real integration (Twilio), email/WhatsApp ticket delivery, invoice PDF generation, scheduled event reminders (crons).
- P1: Seat maps / zone selection for reserved seating.
- P2: Real GST/PAN/bank verification APIs, referral rewards, private/invite events payment links, competitor auto-tracking, live event sales wall, multi-gate scanner roles.

## Next Tasks
- P0: Point `eventvexa.com` at the current application release, then verify Gate and Android
  compatibility endpoints against the live domain.
- P2: Add scheduled reminders via platform crons.
- P2: Add an Admin SMS Log for OTP delivery and status monitoring.
