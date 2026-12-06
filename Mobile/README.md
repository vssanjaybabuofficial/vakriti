# Vakriti citizen app (Android, Expo)

Expo SDK 58, expo-router, TypeScript. Development build only (not Expo Go): it uses native modules
(Firebase, document scanner, audio). Contract: `../Docs/CONTRACT.md`. Design tokens: `../Docs/DESIGN.md`
mapped in `src/theme/`.

## Run

```bash
cd Mobile
npm install
cp .env.example .env          # point EXPO_PUBLIC_API_URL at the backend (10.0.2.2 = host from the emulator)

# Option A: cloud build of the dev client, then install the APK on a phone/emulator
npx eas-cli@latest build --profile development --platform android
npm start                     # expo start --dev-client

# Option B: local build (Android Studio + SDK + JDK 17 installed)
npx expo run:android
```

Checks: `npm run typecheck`, `npm run lint`, `npm test`, `npm run export:android` (or `npm run verify` for all four).

Live API contract test (the app's own client against a running backend with `VAKRITI_ENV=local` and
`VAKRITI_FAKE_LLM=true`; skipped unless `MOBILE_LIVE_API` is set):

```bash
MOBILE_LIVE_API=http://localhost:8080 npx jest src/__tests__/contract.live.test.ts   # or: npm run test:live
```

`backend-openapi.json` is a snapshot of the backend's `/openapi.json` the client types were checked against.

## Login modes

- **Demo login** (default): `EXPO_PUBLIC_FIREBASE_PROJECT_ID` empty. Calls `POST /api/dev/login` with role `citizen`.
  Step-up OTP in dev accepts `123456`.
- **Firebase phone OTP**: set `EXPO_PUBLIC_FIREBASE_PROJECT_ID` and provide `google-services.json`
  (never committed). Locally put it in `Mobile/google-services.json`; on EAS upload it as a file
  environment variable named `GOOGLE_SERVICES_JSON`. `app.config.ts` adds the Firebase plugins only when the
  file exists, so builds without it still work. Add test phone numbers in Firebase console
  (Authentication > Phone > "Phone numbers for testing") to avoid real SMS while testing.
  App Check uses Play Integrity in release builds and the debug provider in dev builds.

## Optional flags (not in `.env.example`)

| Variable | Effect |
|---|---|
| `EXPO_PUBLIC_ENABLE_LIVE_VOICE=true` | Shows the experimental live voice call (`src/app/live-voice/[caseId].tsx`) |
| `GOOGLE_SERVICES_JSON` | Path to google-services.json (EAS file env var) |
| `VAKRITI_DISABLE_FIREBASE=1` | Ignore google-services.json even if present |
| `APP_VARIANT` | `development` / `preview` / `production` (set by `eas.json`); production disables cleartext HTTP |

## Notes

- Fonts: Noto Sans, Noto Sans Tamil and Noto Sans Devanagari are bundled (`@expo-google-fonts/*`, weights
  400/500/600) and loaded at startup. React Native has no font stacks, so the family follows the UI language;
  glyphs from other scripts fall back to the Android system font (Roboto/Noto). If loading fails the system font is used.
- Offline: outgoing messages and uploads are queued in SQLite (`vakriti-outbox.db`) and replayed in order when
  back online. Server data lives only in memory (TanStack Query, no persister).
- Live voice is an unverified spike: mic via `@siteed/audio-studio` (16 kHz PCM16, `voiceRecognition` source;
  the library does not expose VOICE_COMMUNICATION), playback via `react-native-audio-api` (24 kHz).
