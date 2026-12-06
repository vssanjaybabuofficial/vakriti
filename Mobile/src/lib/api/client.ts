import { config } from '@/lib/config';
import { getToken } from '@/lib/auth/session';

import { ApiError, isStepUpError, NetworkError, parseErrorBody } from './errors';
import { ErrorCodes } from './types';

/**
 * Hooks the auth layer plugs in. Kept as module state so plain functions (offline
 * queue, SSE stream) can use the same refresh and step-up logic as React screens.
 */
export interface AuthHooks {
  /** Get a new token after a 401 (Firebase: force-refresh ID token; dev: re-login). Null = signed out. */
  refreshToken: () => Promise<string | null>;
  /** Show the step-up OTP sheet. Resolves true once the backend accepted the OTP. */
  requestStepUp: () => Promise<boolean>;
  /** Called when the session cannot be renewed. */
  onSignedOut: () => void;
  /** Called on 403 `account_blocked` (any endpoint): show the blocked screen with appeal info. */
  onBlocked: (message: string) => void;
  /** Extra headers on every call, e.g. X-Firebase-AppCheck. */
  extraHeaders: () => Promise<Record<string, string>>;
}

let hooks: AuthHooks = {
  refreshToken: async () => null,
  requestStepUp: async () => false,
  onSignedOut: () => {},
  onBlocked: () => {},
  extraHeaders: async () => ({}),
};

export function setAuthHooks(h: Partial<AuthHooks>): void {
  hooks = { ...hooks, ...h };
}

export function getAuthHooks(): AuthHooks {
  return hooks;
}

let refreshing: Promise<string | null> | null = null;

/** Single-flight token refresh so ten parallel 401s cause one refresh. */
export function refreshTokenOnce(): Promise<string | null> {
  if (!refreshing) {
    refreshing = hooks.refreshToken().finally(() => {
      refreshing = null;
    });
  }
  return refreshing;
}

export interface RequestOptions {
  method?: 'GET' | 'POST' | 'PATCH' | 'DELETE' | 'PUT';
  body?: unknown;
  form?: FormData;
  signal?: AbortSignal;
  /** Skip the Authorization header (public endpoints such as dev login). */
  anonymous?: boolean;
  /** Do not open the step-up sheet automatically on a step-up error. */
  noStepUp?: boolean;
}

export function apiUrl(path: string): string {
  return path.startsWith('http') ? path : `${config.apiUrl}${path}`;
}

async function doFetch(path: string, opts: RequestOptions, token: string | null): Promise<Response> {
  const headers: Record<string, string> = { Accept: 'application/json', ...(await safeExtraHeaders()) };
  if (token && !opts.anonymous) headers.Authorization = `Bearer ${token}`;
  let body: BodyInit | undefined;
  if (opts.form) {
    body = opts.form;
  } else if (opts.body !== undefined) {
    headers['Content-Type'] = 'application/json';
    body = JSON.stringify(opts.body);
  }
  try {
    return await fetch(apiUrl(path), { method: opts.method ?? 'GET', headers, body, signal: opts.signal });
  } catch (e) {
    if (e instanceof Error && e.name === 'AbortError') throw e;
    throw new NetworkError(e instanceof Error ? e.message : 'network');
  }
}

async function safeExtraHeaders(): Promise<Record<string, string>> {
  try {
    return await hooks.extraHeaders();
  } catch {
    return {};
  }
}

async function readBody(res: Response): Promise<unknown> {
  const text = await res.text();
  if (!text) return null;
  try {
    return JSON.parse(text);
  } catch {
    return text;
  }
}

/** JSON request with bearer auth, one silent refresh on 401, and step-up retry. */
export async function request<T>(path: string, opts: RequestOptions = {}): Promise<T> {
  let token = opts.anonymous ? null : await getToken();
  let res = await doFetch(path, opts, token);

  if (res.status === 401 && !opts.anonymous) {
    const body = await readBody(res);
    const err = parseErrorBody(401, body);
    if (!isStepUpError(err)) {
      token = await refreshTokenOnce();
      if (!token) {
        hooks.onSignedOut();
        throw err;
      }
      res = await doFetch(path, opts, token);
    } else {
      return handleStepUp<T>(path, opts, err);
    }
  }

  const body = await readBody(res);
  if (!res.ok) {
    const err = parseErrorBody(res.status, body);
    if (isStepUpError(err)) return handleStepUp<T>(path, opts, err);
    reportAuthFailure(err, opts);
    throw err;
  }
  return body as T;
}

/** Session-level failures every screen shares: signed out (401) or blocked by an officer (403). */
export function reportAuthFailure(err: ApiError, opts: { anonymous?: boolean } = {}): void {
  if (err.code === ErrorCodes.accountBlocked) hooks.onBlocked(err.message);
  else if (err.status === 401 && !opts.anonymous) hooks.onSignedOut();
}

async function handleStepUp<T>(path: string, opts: RequestOptions, err: ApiError): Promise<T> {
  if (opts.noStepUp) throw err;
  const ok = await hooks.requestStepUp();
  if (!ok) throw err;
  return request<T>(path, { ...opts, noStepUp: true });
}

/** Headers for streaming requests made with expo/fetch (SSE). */
export async function authHeaders(extra: Record<string, string> = {}): Promise<Record<string, string>> {
  const token = await getToken();
  return { ...(await safeExtraHeaders()), ...(token ? { Authorization: `Bearer ${token}` } : {}), ...extra };
}
