# Auth Testing Playbook (Eventra)

Eventra uses JWT Bearer token auth (email+password with email OTP verification) plus Emergent Google Auth.
Tokens are returned in the response body (not httpOnly cookies) and sent via `Authorization: Bearer <token>`.

## Accounts (see /app/memory/test_credentials.md)
- Admin: jaineel014@gmail.com / Admin@12345
- Organizer (approved): organizer@eventra.example / Organizer@123
- Customer: customer@eventra.example / Customer@123

## Login + protected call
```
API=$(grep REACT_APP_BACKEND_URL /app/frontend/.env | cut -d '=' -f2)
TOKEN=$(curl -s -X POST "$API/api/auth/login" -H "Content-Type: application/json" \
  -d '{"email":"customer@eventra.example","password":"Customer@123"}' | python3 -c "import sys,json;print(json.load(sys.stdin)['token'])")
curl -s "$API/api/auth/me" -H "Authorization: Bearer $TOKEN"
```

## OTP signup flow
- POST /api/auth/register returns `dev_otp` in JSON (demo). Use it in POST /api/auth/verify-email-otp to activate and receive a token.
- Unverified login returns 403 with detail.reason == "unverified" and a fresh dev_otp.

## Notes
- SMS/WhatsApp OTPs are SIMULATED and logged; email OTPs are real (Resend) and also returned as dev_otp for testing.
- Google auth: POST /api/auth/google {session_id} — requires a real Emergent session_id from the OAuth redirect.
