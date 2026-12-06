import { useQuery } from '@tanstack/react-query';
import { createContext, type ReactNode, useCallback, useContext, useEffect, useMemo, useRef, useState } from 'react';

import { setAuthHooks } from '@/lib/api/client';
import { api } from '@/lib/api/endpoints';
import { isBlockedError } from '@/lib/api/errors';
import type { Me } from '@/lib/api/types';
import { useFirebaseAuth } from '@/lib/config';
import { clearOutbox } from '@/lib/offline';
import { qk, queryClient } from '@/lib/queryClient';

import * as fb from './firebase';
import { clearSession, getDevIdentity, getToken, setDevIdentity, setToken } from './session';

/** 'blocked': the backend answered 403 account_blocked (an officer blocked this account). */
type Status = 'loading' | 'signedOut' | 'signedIn' | 'blocked';

interface AuthContextValue {
  status: Status;
  me: Me | undefined;
  meLoading: boolean;
  meError: unknown;
  refetchMe: () => void;
  /** Backend message from the account_blocked error (English); the screen shows its own text first. */
  blockedMessage: string | null;
  /** "Demo login" (backend dev mode). */
  signInDev: (phone: string, name: string) => Promise<void>;
  /** Firebase phone OTP, step 1. */
  sendOtp: (phoneE164: string) => Promise<void>;
  /** Firebase phone OTP, step 2. */
  verifyOtp: (code: string) => Promise<void>;
  signOut: () => Promise<void>;
  mode: 'firebase' | 'dev';
}

const AuthContext = createContext<AuthContextValue | null>(null);

export function AuthProvider({ children }: { children: ReactNode }) {
  const [status, setStatus] = useState<Status>('loading');
  const [blockedMessage, setBlockedMessage] = useState<string | null>(null);
  const confirmation = useRef<Awaited<ReturnType<typeof fb.startPhoneSignIn>> | null>(null);
  const mode = useFirebaseAuth ? 'firebase' : 'dev';

  const signOut = useCallback(async () => {
    await clearSession();
    if (mode === 'firebase') await fb.firebaseSignOut();
    await clearOutbox().catch(() => {});
    queryClient.clear();
    setBlockedMessage(null);
    setStatus('signedOut');
  }, [mode]);

  const markBlocked = useCallback(
    (message: string) => {
      setBlockedMessage(message || null);
      setStatus('blocked');
      // Drop the session: every call would fail with 403 until an officer unblocks the account.
      clearSession().catch(() => {});
      if (mode === 'firebase') fb.firebaseSignOut().catch(() => {});
      clearOutbox().catch(() => {});
      queryClient.clear();
    },
    [mode],
  );

  // Wire the API client to this session.
  useEffect(() => {
    setAuthHooks({
      refreshToken: async () => {
        try {
          if (mode === 'firebase') {
            const t = await fb.currentIdToken(true);
            await setToken(t);
            return t;
          }
          const id = await getDevIdentity();
          if (!id) return null;
          const r = await api.devLogin(id.phone, id.name);
          await setToken(r.token);
          return r.token;
        } catch {
          return null;
        }
      },
      onSignedOut: () => {
        clearSession().finally(() => setStatus((s) => (s === 'blocked' ? s : 'signedOut')));
      },
      onBlocked: markBlocked,
      extraHeaders: async (): Promise<Record<string, string>> => {
        if (mode !== 'firebase') return {};
        const t = await fb.getAppCheckToken();
        return t ? { 'X-Firebase-AppCheck': t } : {};
      },
    });
  }, [mode, markBlocked]);

  // Restore the session at startup.
  useEffect(() => {
    let unsub: (() => void) | undefined;
    (async () => {
      const t = await getToken();
      setStatus(t ? 'signedIn' : 'signedOut');
      if (mode === 'firebase') {
        fb.initAppCheck().catch(() => {});
        unsub = await fb.onTokenChange((tok) => {
          if (tok) setToken(tok);
        });
      }
    })();
    return () => unsub?.();
  }, [mode]);

  const meQuery = useQuery({
    queryKey: qk.me,
    queryFn: api.me,
    enabled: status === 'signedIn',
    staleTime: 5 * 60_000,
  });

  const signInDev = useCallback(async (phone: string, name: string) => {
    let r;
    try {
      r = await api.devLogin(phone, name);
    } catch (e) {
      // Dev login is anonymous, so the client does not report it; show the blocked screen here.
      if (isBlockedError(e)) markBlocked(e.message);
      throw e;
    }
    await setToken(r.token);
    await setDevIdentity({ phone, name });
    queryClient.clear();
    setStatus('signedIn');
  }, [markBlocked]);

  const sendOtp = useCallback(async (phoneE164: string) => {
    confirmation.current = await fb.startPhoneSignIn(phoneE164);
  }, []);

  const verifyOtp = useCallback(async (code: string) => {
    if (!confirmation.current) throw new Error('no_confirmation');
    const token = await fb.confirmCode(confirmation.current, code);
    confirmation.current = null;
    await setToken(token);
    queryClient.clear();
    setStatus('signedIn');
  }, []);

  const value = useMemo<AuthContextValue>(
    () => ({
      status,
      me: meQuery.data,
      meLoading: meQuery.isPending && status === 'signedIn',
      meError: meQuery.error,
      refetchMe: () => {
        meQuery.refetch();
      },
      blockedMessage,
      signInDev,
      sendOtp,
      verifyOtp,
      signOut,
      mode,
    }),
    [status, meQuery, blockedMessage, signInDev, sendOtp, verifyOtp, signOut, mode],
  );

  return <AuthContext.Provider value={value}>{children}</AuthContext.Provider>;
}

export function useAuth(): AuthContextValue {
  const v = useContext(AuthContext);
  if (!v) throw new Error('useAuth outside AuthProvider');
  return v;
}

/** The citizen's own "self" client id (created by the backend on first login). */
export function useSelfClientId(): string | null {
  const { me } = useAuth();
  return me?.self_client_id ?? null;
}
