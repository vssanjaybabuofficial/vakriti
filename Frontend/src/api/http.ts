import { API_URL } from "../config";

/** Error shape from the backend: {"detail": {"code", "message"}} (contract section 5). */
export class ApiError extends Error {
  readonly status: number;
  readonly code: string;
  constructor(status: number, code: string, message: string) {
    super(message || code || `HTTP ${status}`);
    this.name = "ApiError";
    this.status = status;
    this.code = code;
  }
}

/** Sensitive action without a fresh OTP: 403 {"code": "step_up_required"} (Backend app/auth/deps.py). */
export function isStepUpError(e: unknown): boolean {
  return e instanceof ApiError && e.code === "step_up_required";
}

/** The account was blocked by a district officer: 403 {"code": "account_blocked"} on any authenticated call. */
export function isAccountBlocked(e: unknown): boolean {
  return e instanceof ApiError && e.code === "account_blocked";
}

/** A purpose consent (assist, portal_draft, wa_import) is missing: {"code": "consent_required"} (409 or SSE error). */
export function isConsentRequired(e: unknown): boolean {
  return e instanceof ApiError && e.code === "consent_required";
}

export type SignedOutReason = "expired" | "blocked";
type TokenGetter = () => Promise<string | null>;
type StepUpHandler = () => Promise<boolean>;

let getToken: TokenGetter = async () => null;
let onUnauthorized: (reason: SignedOutReason) => void = () => {};
let stepUpHandler: StepUpHandler | null = null;

export function configureAuth(opts: { getToken: TokenGetter; onUnauthorized: (reason: SignedOutReason) => void }) {
  getToken = opts.getToken;
  onUnauthorized = opts.onUnauthorized;
}
export function setStepUpHandler(h: StepUpHandler | null) {
  stepUpHandler = h;
}
export function currentToken(): Promise<string | null> {
  return getToken();
}

export async function parseError(res: Response): Promise<ApiError> {
  let code = `http_${res.status}`;
  let message = res.statusText;
  try {
    const body = (await res.json()) as { detail?: unknown };
    const d = body.detail;
    if (d && typeof d === "object") {
      const o = d as { code?: string; message?: string };
      code = o.code ?? code;
      message = o.message ?? message;
    } else if (typeof d === "string") {
      message = d;
    }
  } catch {
    /* body was not JSON */
  }
  return new ApiError(res.status, code, message);
}

export interface RequestOptions {
  method?: string;
  json?: unknown;
  form?: FormData;
  query?: Record<string, string | number | boolean | null | undefined>;
  signal?: AbortSignal;
  headers?: Record<string, string>;
  /** Internal: set when retrying after step-up. */
  noStepUp?: boolean;
}

export function buildUrl(path: string, query?: RequestOptions["query"]): string {
  const qs = new URLSearchParams();
  for (const [k, v] of Object.entries(query ?? {})) {
    if (v !== undefined && v !== null && v !== "") qs.set(k, String(v));
  }
  const s = qs.toString();
  return `${API_URL}${path}${s ? `?${s}` : ""}`;
}

/** Raw fetch with auth header. Used directly by SSE streaming. */
export async function authedFetch(path: string, opts: RequestOptions = {}): Promise<Response> {
  const token = await getToken();
  const headers: Record<string, string> = { ...(opts.headers ?? {}) };
  if (token) headers.Authorization = `Bearer ${token}`;
  let body: BodyInit | undefined;
  if (opts.json !== undefined) {
    headers["Content-Type"] = "application/json";
    body = JSON.stringify(opts.json);
  } else if (opts.form) {
    body = opts.form;
  }
  return fetch(buildUrl(path, opts.query), { method: opts.method ?? (body ? "POST" : "GET"), headers, body, signal: opts.signal });
}

/** JSON request. Handles 401 and account_blocked (sign out) and step-up retries. */
export async function request<T>(path: string, opts: RequestOptions = {}): Promise<T> {
  const res = await authedFetch(path, opts);
  if (!res.ok) {
    const err = await parseError(res);
    if (isStepUpError(err) && !opts.noStepUp && stepUpHandler) {
      const ok = await stepUpHandler();
      if (ok) return request<T>(path, { ...opts, noStepUp: true });
    }
    if (res.status === 401) onUnauthorized("expired");
    else if (isAccountBlocked(err)) onUnauthorized("blocked");
    throw err;
  }
  if (res.status === 204) return undefined as T;
  const text = await res.text();
  return (text ? JSON.parse(text) : undefined) as T;
}
