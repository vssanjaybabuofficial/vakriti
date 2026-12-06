// Firebase Auth. Staff: email + password with MFA (TOTP or SMS second factor). Citizens: phone number + SMS code.
// Loaded lazily so the demo build never initialises Firebase.
import { FIREBASE_CONFIG, USE_AUTH_EMULATOR } from "../config";
import type { Auth, ConfirmationResult, MultiFactorResolver, RecaptchaVerifier, User } from "firebase/auth";

let authPromise: Promise<Auth> | null = null;

export function getFirebaseAuth(): Promise<Auth> {
  authPromise ??= (async () => {
    const { initializeApp } = await import("firebase/app");
    const { getAuth, connectAuthEmulator, browserSessionPersistence, setPersistence } = await import("firebase/auth");
    const app = initializeApp(FIREBASE_CONFIG);
    const auth = getAuth(app);
    if (USE_AUTH_EMULATOR) connectAuthEmulator(auth, "http://localhost:9099", { disableWarnings: true });
    await setPersistence(auth, browserSessionPersistence); // short sessions for staff
    return auth;
  })();
  return authPromise;
}

export type SignInResult =
  | { kind: "signed_in"; user: User }
  | { kind: "mfa"; resolver: MultiFactorResolver; hints: { uid: string; factorId: string; displayName?: string | null; phoneNumber?: string }[] };

export async function signInWithPassword(email: string, password: string): Promise<SignInResult> {
  const auth = await getFirebaseAuth();
  const { signInWithEmailAndPassword, getMultiFactorResolver } = await import("firebase/auth");
  try {
    const cred = await signInWithEmailAndPassword(auth, email, password);
    return { kind: "signed_in", user: cred.user };
  } catch (e) {
    const err = e as { code?: string };
    if (err.code === "auth/multi-factor-auth-required") {
      const resolver = getMultiFactorResolver(auth, e as Parameters<typeof getMultiFactorResolver>[1]);
      return {
        kind: "mfa",
        resolver,
        hints: resolver.hints.map((h) => ({
          uid: h.uid,
          factorId: h.factorId,
          displayName: h.displayName,
          phoneNumber: (h as { phoneNumber?: string }).phoneNumber,
        })),
      };
    }
    throw e;
  }
}

/** For SMS factors: sends the code and returns a verification id. Needs an element id for invisible reCAPTCHA. */
export async function sendSmsCode(resolver: MultiFactorResolver, hintUid: string, recaptchaContainerId: string): Promise<string> {
  const auth = await getFirebaseAuth();
  const { PhoneAuthProvider, RecaptchaVerifier } = await import("firebase/auth");
  const hint = resolver.hints.find((h) => h.uid === hintUid);
  if (!hint) throw new Error("Unknown second factor");
  const verifier = new RecaptchaVerifier(auth, recaptchaContainerId, { size: "invisible" });
  const provider = new PhoneAuthProvider(auth);
  return provider.verifyPhoneNumber({ multiFactorHint: hint, session: resolver.session }, verifier);
}

export async function completeMfa(resolver: MultiFactorResolver, hintUid: string, code: string, verificationId?: string): Promise<User> {
  const { TotpMultiFactorGenerator, PhoneAuthProvider, PhoneMultiFactorGenerator } = await import("firebase/auth");
  const hint = resolver.hints.find((h) => h.uid === hintUid);
  if (!hint) throw new Error("Unknown second factor");
  const assertion =
    hint.factorId === "totp"
      ? TotpMultiFactorGenerator.assertionForSignIn(hint.uid, code)
      : PhoneMultiFactorGenerator.assertion(PhoneAuthProvider.credential(verificationId ?? "", code));
  const cred = await resolver.resolveSignIn(assertion);
  return cred.user;
}

export async function firebaseSignOut(): Promise<void> {
  if (!authPromise) return;
  const auth = await authPromise;
  const { signOut } = await import("firebase/auth");
  await signOut(auth);
}

export async function firebaseToken(): Promise<string | null> {
  if (!authPromise) return null;
  const auth = await authPromise;
  return auth.currentUser ? auth.currentUser.getIdToken() : null;
}

export async function waitForFirebaseUser(): Promise<User | null> {
  const auth = await getFirebaseAuth();
  await auth.authStateReady();
  return auth.currentUser;
}

/* ---------- Citizens: phone number + SMS code ---------- */

let verifier: RecaptchaVerifier | null = null;

/** One invisible reCAPTCHA per page; a new one is made if the old container left the page. */
async function phoneVerifier(auth: Auth, containerId: string): Promise<RecaptchaVerifier> {
  const { RecaptchaVerifier } = await import("firebase/auth");
  if (verifier && !document.getElementById(containerId)?.childElementCount) {
    verifier.clear();
    verifier = null;
  }
  verifier ??= new RecaptchaVerifier(auth, containerId, { size: "invisible" });
  return verifier;
}

/** Sends the sign-in code by SMS. `phone` is E.164 (+91...). */
export async function startPhoneSignIn(phone: string, containerId: string): Promise<ConfirmationResult> {
  const auth = await getFirebaseAuth();
  const { signInWithPhoneNumber } = await import("firebase/auth");
  try {
    return await signInWithPhoneNumber(auth, phone, await phoneVerifier(auth, containerId));
  } catch (e) {
    verifier?.clear();
    verifier = null;
    throw e;
  }
}

/** Step-up for citizens: re-verify the signed-in phone number; the fresh ID token goes to POST /api/me/step-up. */
export async function startPhoneReverify(containerId: string): Promise<ConfirmationResult> {
  const auth = await getFirebaseAuth();
  const user = auth.currentUser;
  if (!user?.phoneNumber) throw Object.assign(new Error("No phone number on this account"), { code: "auth/no-phone" });
  const { reauthenticateWithPhoneNumber } = await import("firebase/auth");
  return reauthenticateWithPhoneNumber(user, user.phoneNumber, await phoneVerifier(auth, containerId));
}

/** Completes either flow and returns a fresh ID token (auth_time is now). */
export async function confirmPhoneCode(confirmation: ConfirmationResult, code: string): Promise<string> {
  const cred = await confirmation.confirm(code);
  return cred.user.getIdToken(true);
}

export async function signedInWithPhone(): Promise<boolean> {
  if (!authPromise) return false;
  const auth = await authPromise;
  return !!auth.currentUser?.phoneNumber && !auth.currentUser.email;
}
