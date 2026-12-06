/**
 * Thin wrapper over @react-native-firebase (modular API). Everything is loaded lazily with
 * dynamic import so that "Demo login" builds (no google-services.json) never touch the
 * native Firebase modules.
 *
 * Phone OTP testing: add test numbers in Firebase console > Authentication > Sign-in method >
 * Phone > "Phone numbers for testing" (e.g. +91 90000 00001 / 123456). Test numbers do not
 * send SMS and are not throttled. Real numbers need Play Integrity (release-signed app with
 * the SHA-256 registered in Firebase) or they fall back to a reCAPTCHA web flow.
 */
import { config } from '@/lib/config';

type ConfirmationResult = { confirm: (code: string) => Promise<unknown> };

let appCheckInstance: unknown = null;

/** Play Integrity in release builds, the debug provider in development builds. */
export async function initAppCheck() {
  if (appCheckInstance) return appCheckInstance;
  const { getApp } = await import('@react-native-firebase/app');
  const { initializeAppCheck } = await import('@react-native-firebase/app-check');
  appCheckInstance = await initializeAppCheck(getApp(), {
    provider: { providerOptions: { android: { provider: __DEV__ ? 'debug' : 'playIntegrity' } } },
    isTokenAutoRefreshEnabled: true,
  });
  return appCheckInstance;
}

/** Sent as X-Firebase-AppCheck so the backend can enforce App Check (VAKRITI_APPCHECK_ENFORCE). */
export async function getAppCheckToken(): Promise<string | null> {
  try {
    const inst = await initAppCheck();
    const { getToken } = await import('@react-native-firebase/app-check');
    const r = await getToken(inst as Parameters<typeof getToken>[0], false);
    return r.token;
  } catch {
    return null;
  }
}

async function auth() {
  const mod = await import('@react-native-firebase/auth');
  const a = mod.getAuth();
  if (config.useAuthEmulator && !emulatorConnected) {
    const host = config.apiUrl.replace(/^https?:\/\//, '').split(':')[0];
    mod.connectAuthEmulator(a, `http://${host}:9099`);
    emulatorConnected = true;
  }
  return { mod, a };
}
let emulatorConnected = false;

export async function startPhoneSignIn(phoneE164: string): Promise<ConfirmationResult> {
  const { mod, a } = await auth();
  return mod.signInWithPhoneNumber(a, phoneE164);
}

/** Confirms the SMS code and returns a fresh Firebase ID token. */
export async function confirmCode(confirmation: ConfirmationResult, code: string): Promise<string> {
  await confirmation.confirm(code);
  const t = await currentIdToken(true);
  if (!t) throw new Error('no_user');
  return t;
}

export async function currentIdToken(forceRefresh = false): Promise<string | null> {
  const { mod, a } = await auth();
  const user = a.currentUser;
  if (!user) return null;
  return mod.getIdToken(user, forceRefresh);
}

export async function currentPhone(): Promise<string | null> {
  const { a } = await auth();
  return a.currentUser?.phoneNumber ?? null;
}

export async function onTokenChange(cb: (token: string | null) => void): Promise<() => void> {
  const { mod, a } = await auth();
  return mod.onIdTokenChanged(a, async (user) => {
    cb(user ? await mod.getIdToken(user) : null);
  });
}

export async function firebaseSignOut(): Promise<void> {
  try {
    const { mod, a } = await auth();
    await mod.signOut(a);
  } catch {
    // ignore: already signed out
  }
}
