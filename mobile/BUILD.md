# Building APK & AAB with EAS

The Expo app (`/app/mobile`) is built with **EAS Build** (Expo's cloud). Builds run on Expo servers and are signed there — they can't be produced inside the Emergent workspace. It's free to start.

## One-time setup (on your machine)

```bash
cd mobile
npm install -g eas-cli
eas login                 # your free Expo account
eas init                  # links the app, writes extra.eas.projectId (also enables push tokens)
```

## Build the APK (installable / sideload / testing)

```bash
eas build --platform android --profile preview
```
`preview` is configured (`eas.json`) to output an **APK**.

## Build the AAB (Google Play upload)

```bash
eas build --platform android --profile production
```
`production` outputs an **AAB** (`.aab`) with auto-incremented versionCode.

Each command prints a download URL when the build finishes (~10–20 min). The APK installs directly on a device; the AAB is uploaded to the Google Play Console.

## Notes
- `eas init` sets `extra.eas.projectId`, which also makes on-device **push notifications** mint real tokens.
- Package name / bundle id: `com.eventra.mobile` (in `app.json`) — must match your Google Play + Google OAuth Android client.
- For iOS: `eas build --platform ios --profile production` (needs an Apple Developer account).
