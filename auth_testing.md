# Auth Testing Playbook (EventVexa)

EventVexa uses JWT Bearer token auth (email/password with email OTP verification) and Mobile OTP.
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
- Email OTPs are delivered through the configured Resend service. Registration, resend, password reset,
  and email-change responses never include an OTP.
- SMS OTPs are delivered through configured MSG91. Mobile login, signup, contact changes, and organizer onboarding return `502` when SMS delivery fails and never include an OTP.
- OTP values remain server-side in the `otps` collection for expiry and verification only. Use a controlled inbox or device for end-to-end delivery checks.

## Notes
- Do not inspect, log, or render OTP values in client applications or test output.
- The backend regression suite mocks providers only to verify response contracts and delivery-failure handling; it does not send to uncontrolled addresses or phone numbers.
- Web password reset: request with `POST /api/auth/forgot-password` using an email address, then submit the
  email OTP and new password through `POST /api/auth/reset-password`. Do not use Mobile OTP endpoints.
- Mobile password reset: verified mobile accounts may request a real MSG91 OTP with
  `POST /api/auth/mobile/reset-password/request`, then submit the same mobile number, SMS OTP, and new
  password to `POST /api/auth/mobile/reset-password`. The browser must never receive the OTP value.
  Mobile-only accounts can then use their verified number and new password on the web login screen.
- Android-only Google compatibility remains supported through its dedicated mobile endpoints; it is not a web
  login option.
