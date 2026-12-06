/**
 * Runtime configuration from EXPO_PUBLIC_* variables (inlined at bundle time).
 * EXPO_PUBLIC_ vars must be referenced statically for Metro to inline them.
 */
function trimSlash(v: string): string {
  return v.replace(/\/+$/, '');
}

export const config = {
  apiUrl: trimSlash(process.env.EXPO_PUBLIC_API_URL || 'http://10.0.2.2:8080'),
  wsUrl: trimSlash(process.env.EXPO_PUBLIC_WS_URL || 'ws://10.0.2.2:8080'),
  portalUrl: trimSlash(process.env.EXPO_PUBLIC_PORTAL_URL || 'http://10.0.2.2:8090'),
  firebaseProjectId: process.env.EXPO_PUBLIC_FIREBASE_PROJECT_ID || '',
  easProjectId: process.env.EXPO_PUBLIC_EAS_PROJECT_ID || '',
  useAuthEmulator: process.env.EXPO_PUBLIC_USE_AUTH_EMULATOR === 'true',
  /** Experimental live voice call screen (P4 spike). Not in .env.example on purpose. */
  enableLiveVoice: process.env.EXPO_PUBLIC_ENABLE_LIVE_VOICE === 'true',
  portalRedirectUri: 'vakriti://portal-linked',
  /** Consent text version sent with POST /api/consents. Bump when wording changes. */
  consentTextVersion: 'citizen-v1',
} as const;

/** Firebase phone OTP is used only when a Firebase project is configured. */
export const useFirebaseAuth = config.firebaseProjectId.length > 0;
