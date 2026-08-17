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

## MOCKED / SIMULATED (highlight)
- Payments: simulated success (Razorpay-ready abstraction). No real charge.
- WhatsApp: **simulated + logged** unless Twilio creds are provided (Twilio-ready). Ticket/reminder wa.me share links are real & tappable.
- SMS/OTP: simulated + logged; OTP also returned as dev_otp.
- GST/PAN/Bank verification: simulated (marked verified) in KYC submit.
- Real: Google Auth (Emergent), Email (Resend), Gemini AI (Emergent key).

## Testing
- Backend: 100% pass (curl + testing agent).
- Frontend: ~95% pass (testing agent) — login→discover→book→QR, organizer, admin flows verified. Fixed: dialog a11y, duplicate keys, session-persist on refresh.

## Backlog
- P0: Real Razorpay/UPI payments + real settlements payout.
- P1: WhatsApp/SMS real integration (Twilio), email/WhatsApp ticket delivery, invoice PDF generation, scheduled event reminders (crons).
- P1: Seat maps / zone selection for reserved seating.
- P2: Real GST/PAN/bank verification APIs, referral rewards, private/invite events payment links, competitor auto-tracking, live event sales wall, multi-gate scanner roles.

## Next Tasks
- Wire Razorpay when keys provided; replace mock pay in booking + service purchase.
- Add PDF invoices/tickets and email delivery of QR tickets.
- Add scheduled reminders via platform crons.
