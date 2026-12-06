// Runtime configuration from Vite env. Empty API URL means "same origin" (dev proxy).
const env = import.meta.env;

export const MOCK_API = env.VITE_MOCK_API === "true";
export const API_URL = (env.VITE_API_URL ?? "").replace(/\/$/, "");
export const WS_URL = (env.VITE_WS_URL ?? "").replace(/\/$/, "");
export const PORTAL_URL = (env.VITE_PORTAL_URL ?? "http://localhost:8090").replace(/\/$/, "");

export const FIREBASE_CONFIG = {
  apiKey: env.VITE_FIREBASE_API_KEY ?? "",
  authDomain: env.VITE_FIREBASE_AUTH_DOMAIN ?? "",
  projectId: env.VITE_FIREBASE_PROJECT_ID ?? "",
  appId: env.VITE_FIREBASE_APP_ID ?? "",
  messagingSenderId: env.VITE_FIREBASE_MESSAGING_SENDER_ID ?? "",
};

/** Contract: if the Firebase config is empty, show the Demo login (dev tokens). Mock mode always uses demo login. */
export const FIREBASE_ENABLED = !MOCK_API && Boolean(FIREBASE_CONFIG.apiKey && FIREBASE_CONFIG.projectId);
export const USE_AUTH_EMULATOR = env.VITE_USE_AUTH_EMULATOR === "true";

/**
 * Where the demo portal sends the citizen back after the OAuth consent (route /portal-linked of this app).
 * It must be in the portal's allowed redirect list (contract section 4): http://localhost:5173/portal-linked is
 * allowed by default; any other origin/port must also be listed in the portal's PORTAL_EXTRA_REDIRECTS.
 */
export const PORTAL_REDIRECT_URI = (env.VITE_PORTAL_REDIRECT_URI ?? "").trim() || "http://localhost:5173/portal-linked";

export function wsBase(): string {
  if (WS_URL) return WS_URL;
  if (API_URL) return API_URL.replace(/^http/, "ws");
  return window.location.origin.replace(/^http/, "ws");
}
