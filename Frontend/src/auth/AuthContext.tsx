import { createContext, useCallback, useContext, useEffect, useMemo, useState, type ReactNode } from "react";
import { useQueryClient } from "@tanstack/react-query";
import { api } from "../api/endpoints";
import { ApiError, configureAuth, isAccountBlocked, type SignedOutReason } from "../api/http";
import type { DevLoginBody, Me } from "../api/types";
import { FIREBASE_ENABLED, MOCK_API } from "../config";
import i18n from "../i18n";

const DEV_TOKEN_KEY = "vakriti.devToken";

type Status = "loading" | "signed_out" | "signed_in";
interface AuthState {
  status: Status;
  me: Me | null;
  /** Why the last session ended on its own (token expired, or the account was blocked by an officer). */
  signedOutReason: SignedOutReason | null;
  method: "dev" | "firebase";
  devLogin: (body: DevLoginBody) => Promise<Me>;
  /** After Firebase sign-in completes (password + MFA), load /api/me. */
  firebaseSignedIn: () => Promise<Me>;
  signOut: () => Promise<void>;
  refreshMe: () => Promise<void>;
}

const AuthContext = createContext<AuthState | null>(null);

// Mock mode only: ?demo=<role> signs in as that seeded role (for demos and screenshots).
if (MOCK_API && typeof window !== "undefined") {
  const demo = new URLSearchParams(window.location.search).get("demo");
  if (demo && ["csc_operator", "district_officer", "platform_admin"].includes(demo)) sessionStorage.setItem("vakriti.devToken", `mock.${demo}`);
}

function readDevToken(): string | null {
  try {
    return sessionStorage.getItem(DEV_TOKEN_KEY);
  } catch {
    return null;
  }
}

async function tokenGetter(): Promise<string | null> {
  if (FIREBASE_ENABLED) {
    const { firebaseToken } = await import("./firebase");
    return firebaseToken();
  }
  return readDevToken();
}

/** A rate limit (429), a server error or a dropped connection must not end the session: retry /api/me with backoff
 * (about a minute in total, the backend's rate-limit window). 401/403 (signed out, blocked) end it at once. */
async function meWithRetry(cancelled: () => boolean): Promise<Me> {
  const delays = [1000, 2000, 4000, 8000, 15000, 30000];
  for (let attempt = 0; ; attempt++) {
    try {
      return await api.me();
    } catch (e) {
      const transient = !(e instanceof ApiError) || e.status === 429 || e.status >= 500;
      if (!transient || attempt >= delays.length || cancelled()) throw e;
      await new Promise((r) => setTimeout(r, delays[attempt]));
    }
  }
}

export function AuthProvider({ children }: { children: ReactNode }) {
  const [status, setStatus] = useState<Status>("loading");
  const [me, setMe] = useState<Me | null>(null);
  const [signedOutReason, setSignedOutReason] = useState<SignedOutReason | null>(null);
  const qc = useQueryClient();

  const clear = useCallback((reason?: SignedOutReason) => {
    setSignedOutReason(reason ?? null);
    try {
      sessionStorage.removeItem(DEV_TOKEN_KEY);
    } catch {
      /* ignore */
    }
    setMe(null);
    setStatus("signed_out");
    qc.clear();
  }, [qc]);

  useEffect(() => {
    configureAuth({ getToken: tokenGetter, onUnauthorized: clear });
  }, [clear]);

  const adopt = useCallback((user: Me) => {
    setSignedOutReason(null);
    setMe(user);
    setStatus("signed_in");
    if (user.language && user.language !== i18n.language && !localStorage.getItem("vakriti.lang")) void i18n.changeLanguage(user.language);
    return user;
  }, []);

  // Restore a session on load.
  useEffect(() => {
    configureAuth({ getToken: tokenGetter, onUnauthorized: clear });
    let cancelled = false;
    void (async () => {
      try {
        if (FIREBASE_ENABLED) {
          const { waitForFirebaseUser } = await import("./firebase");
          const u = await waitForFirebaseUser();
          if (!u) throw new Error("signed out");
        } else if (!readDevToken()) {
          throw new Error("signed out");
        }
        const user = await meWithRetry(() => cancelled);
        if (!cancelled) adopt(user);
      } catch (e) {
        if (!cancelled) {
          setMe(null);
          setSignedOutReason(isAccountBlocked(e) ? "blocked" : null);
          setStatus("signed_out");
        }
      }
    })();
    return () => {
      cancelled = true;
    };
  }, [adopt, clear]);

  const devLogin = useCallback(async (body: DevLoginBody) => {
    const res = await api.devLogin(body);
    sessionStorage.setItem(DEV_TOKEN_KEY, res.token);
    // The login response carries the same public user as GET /api/me (saves a request against the rate limit).
    return adopt(res.user);
  }, [adopt]);

  const firebaseSignedIn = useCallback(async () => adopt(await api.me()), [adopt]);

  const signOut = useCallback(async () => {
    if (FIREBASE_ENABLED) {
      const { firebaseSignOut } = await import("./firebase");
      await firebaseSignOut();
    }
    clear();
  }, [clear]);

  const refreshMe = useCallback(async () => {
    adopt(await api.me());
  }, [adopt]);

  const value = useMemo<AuthState>(
    () => ({ status, me, signedOutReason, method: FIREBASE_ENABLED ? "firebase" : "dev", devLogin, firebaseSignedIn, signOut, refreshMe }),
    [status, me, signedOutReason, devLogin, firebaseSignedIn, signOut, refreshMe],
  );
  return <AuthContext.Provider value={value}>{children}</AuthContext.Provider>;
}

// eslint-disable-next-line react-refresh/only-export-components
export function useAuth(): AuthState {
  const ctx = useContext(AuthContext);
  if (!ctx) throw new Error("useAuth outside AuthProvider");
  return ctx;
}
