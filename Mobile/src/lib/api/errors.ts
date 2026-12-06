import { type ApiErrorBody, ErrorCodes } from './types';

/** HTTP error with the backend's `{detail:{code,message}}` body unpacked. */
export class ApiError extends Error {
  readonly status: number;
  readonly code: string;

  constructor(status: number, code: string, message: string) {
    super(message || code || `HTTP ${status}`);
    this.name = 'ApiError';
    this.status = status;
    this.code = code;
  }

  /** 4xx other than 401/408/429 will not succeed on retry. */
  get isPermanent(): boolean {
    return this.status >= 400 && this.status < 500 && ![401, 408, 429].includes(this.status);
  }
}

/** The request never reached the server (offline, DNS, timeout). Safe to retry later. */
export class NetworkError extends Error {
  constructor(message = 'network') {
    super(message);
    this.name = 'NetworkError';
  }
}

export function parseErrorBody(status: number, body: unknown): ApiError {
  const b = (body ?? {}) as ApiErrorBody;
  if (Array.isArray(b.detail)) {
    // FastAPI request validation (422): [{loc, msg, type}, ...]
    const first = b.detail[0] as { msg?: string } | undefined;
    return new ApiError(status, ErrorCodes.validation, first?.msg ?? '');
  }
  if (b.detail && typeof b.detail === 'object') {
    return new ApiError(status, b.detail.code ?? '', b.detail.message ?? '');
  }
  if (typeof b.detail === 'string') return new ApiError(status, '', b.detail);
  return new ApiError(status, '', '');
}

/**
 * The backend asks for a fresh OTP before sensitive actions (portal linking, document downloads,
 * data deletion) with 403 `step_up_required`. `step_up_failed` (wrong code) must NOT reopen the sheet.
 */
export function isStepUpError(e: unknown): e is ApiError {
  return e instanceof ApiError && e.code === ErrorCodes.stepUpRequired;
}

/** 403 `account_blocked`: an officer blocked this account. Shown as the blocked screen with appeal info. */
export function isBlockedError(e: unknown): e is ApiError {
  return e instanceof ApiError && e.code === ErrorCodes.accountBlocked;
}

/** `consent_required`: HTTP 409 from draft endpoints, or an SSE `error` event in chat. */
export function isConsentRequired(e: unknown): boolean {
  if (e instanceof ApiError) return e.code === ErrorCodes.consentRequired;
  return typeof e === 'string' && e === ErrorCodes.consentRequired;
}

export function isNetworkError(e: unknown): e is NetworkError {
  return e instanceof NetworkError;
}
