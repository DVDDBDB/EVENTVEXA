# Auth Testing Playbook (EventVexa)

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

## Production OTP flow
- Email OTPs are delivered through the configured Resend service. Registration, resend, password reset, and email-change responses never include an OTP.
- SMS OTPs are delivered through configured MSG91. Mobile login, signup, contact changes, and organizer onboarding return `502` when SMS delivery fails and never include an OTP.
- OTP values remain server-side in the `otps` collection for expiry and verification only. Use a controlled inbox or device for end-to-end delivery checks.

## Notes
- Do not inspect, log, or render OTP values in client applications or test output.
- The backend regression suite mocks providers only to verify response contracts and delivery-failure handling; it does not send to uncontrolled addresses or phone numbers.
- Google auth: POST /api/auth/google {session_id} — requires a real Emergent session_id from the OAuth redirect.
