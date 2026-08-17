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

## MOCKED / SIMULATED (highlight)
- Payments: simulated success (Razorpay-ready abstraction). No real charge.
- SMS/WhatsApp: simulated + logged; OTP also returned as dev_otp.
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
