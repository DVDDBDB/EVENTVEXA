# Eventra Mobile (Expo / React Native)

Native mobile app for the Eventra platform. Reuses the **existing FastAPI backend + MongoDB** (no DB changes) and the Red + Black brand.

## Run it (Expo Go)

```bash
cd mobile
yarn install          # or: npm install
npx expo start        # scan the QR with the Expo Go app on your phone
```

The app talks to the **live** API set in `app.json → expo.extra.apiUrl`
(`https://eventverse.raybotixdigital.online`). Change it there to point at preview/local.

## What's included (v1)

- **Auth (all 3 methods)**: Email + password (login/register + email OTP), **Mobile OTP** (MSG91 widget in a WebView), **Google** (Expo AuthSession → backend `/auth/google/id-token`).
- **Customer**: Discover (search + city filter), Event detail (show/ticket selection with steppers), Checkout (live quote + coupon), **Razorpay Standard Checkout in a WebView**, booking success, My Tickets (QR), Ticket detail, My Bookings, Profile.
- **Organizer**: Dashboard, My Events, Analytics, Profile.
- **Admin**: Overview, Users, Events, Email Log, Profile.
- Role-based tab navigation; token stored in `expo-secure-store`.

## Known constraints

- **Google Sign-In** works in a **development build**, not stock Expo Go (Expo SDK 57 limitation). It also needs native (Android/iOS) OAuth client IDs added to `app.json → extra.googleAndroidClientId / googleIosClientId` and the Google Cloud Console. The backend `/auth/google/id-token` endpoint is ready but **only exists on the live domain after you redeploy**. Email/password and Mobile OTP work in Expo Go today.
- **Razorpay** uses your backend's **LIVE** keys → real charges. Switch backend to test keys for testing.
- Organizer/Admin screens are read-focused in v1 (dashboards + lists); deep editing still lives on the web console.

## Structure

```
src/
  api/client.js         axios + bearer token
  config.js             reads app.json extra (api url, msg91, google)
  theme.js              red + black tokens
  context/AuthContext   login/register/otp/msg91/google/logout
  components/           ui.js, EventCard, GoogleButton
  navigation/RootNavigator.js
  screens/auth | customer | organizer | admin
```
