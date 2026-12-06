/**
 * Offline checks for the shapes the live backend actually sends (see contract.live.test.ts for
 * the same flows against a running server).
 */
import { undoUntilFrom } from '@/components/cards/ApprovalCard';
import { reportAuthFailure, setAuthHooks } from '@/lib/api/client';
import { ApiError, isBlockedError, isConsentRequired, isStepUpError, parseErrorBody } from '@/lib/api/errors';
import type { AppNotification, Consent, TimelineEvent } from '@/lib/api/types';
import { latestConsents } from '@/lib/consents';
import { parseServerDate, serverTime } from '@/lib/dates';
import { isNewLoginNotice } from '@/lib/push';
import { citizenTimeline } from '@/lib/timeline';
import { applyStreamEvent, type LiveTurn } from '@/lib/useChat';

jest.mock('expo-notifications', () => ({ setNotificationHandler: jest.fn(), AndroidImportance: { DEFAULT: 3 } }));

describe('standard error codes', () => {
  it('step_up_required opens the sheet; step_up_failed does not', () => {
    expect(isStepUpError(parseErrorBody(403, { detail: { code: 'step_up_required', message: 'x' } }))).toBe(true);
    expect(isStepUpError(parseErrorBody(403, { detail: { code: 'step_up_failed', message: 'x' } }))).toBe(false);
  });

  it('account_blocked is recognised and reported to the auth layer', () => {
    const onBlocked = jest.fn();
    const onSignedOut = jest.fn();
    setAuthHooks({ onBlocked, onSignedOut });
    const e = parseErrorBody(403, { detail: { code: 'account_blocked', message: 'this account is blocked' } });
    expect(isBlockedError(e)).toBe(true);
    reportAuthFailure(e);
    expect(onBlocked).toHaveBeenCalledWith('this account is blocked');
    expect(onSignedOut).not.toHaveBeenCalled();
    reportAuthFailure(new ApiError(401, 'unauthenticated', 'sign in required'));
    expect(onSignedOut).toHaveBeenCalledTimes(1);
    reportAuthFailure(new ApiError(403, 'forbidden', 'no'));
    expect(onBlocked).toHaveBeenCalledTimes(1);
  });

  it('consent_required from HTTP or from an SSE error code', () => {
    expect(isConsentRequired(new ApiError(409, 'consent_required', ''))).toBe(true);
    expect(isConsentRequired('consent_required')).toBe(true);
    expect(isConsentRequired('in_progress')).toBe(false);
  });

  it('FastAPI 422 validation arrays become validation_error', () => {
    const e = parseErrorBody(422, { detail: [{ loc: ['body', 'text'], msg: 'Field required', type: 'missing' }] });
    expect(e.code).toBe('validation_error');
    expect(e.message).toBe('Field required');
  });
});

describe('stream reducer keeps the error code', () => {
  it('records code and message', () => {
    const start: LiveTurn = { userText: 'hi', modality: 'text', transcribing: false, text: '', tools: [], cards: [], done: false, error: null };
    const t = applyStreamEvent(start, { event: 'error', data: { code: 'consent_required', message: 'record consent' } });
    expect(t.error).toBe('record consent');
    expect(t.errorCode).toBe('consent_required');
  });
});

describe('server dates', () => {
  it('treats a zone-less ISO time as UTC', () => {
    expect(parseServerDate('2026-12-05T20:57:57.600860')?.toISOString()).toBe('2026-12-05T20:57:57.600Z');
    expect(parseServerDate('2026-12-05T20:57:57.600860+00:00')?.toISOString()).toBe('2026-12-05T20:57:57.600Z');
    expect(parseServerDate('2026-12-05')?.getUTCDate()).toBe(5);
    expect(parseServerDate(null)).toBeNull();
    expect(serverTime('garbage')).toBe(0);
  });
});

describe('undo window from confirm', () => {
  it('prefers undo_until, then undo_seconds', () => {
    expect(undoUntilFrom({ state: 'undo_window', undo_seconds: 30, undo_until: '2026-12-05T21:00:00+00:00' })).toBe(
      Date.parse('2026-12-05T21:00:00Z'),
    );
    expect(undoUntilFrom({ undo_seconds: 10, undo_until: null }, 1_000)).toBe(11_000);
  });
});

describe('consents', () => {
  it('a withdrawn grant does not count', () => {
    const rows: Consent[] = [
      { client_id: 'c', purpose: 'assist', granted: true, created_at: '2026-12-05T10:00:00', withdrawn_at: null },
      { client_id: 'c', purpose: 'notify', granted: true, created_at: '2026-12-05T10:00:00', withdrawn_at: '2026-12-05T11:00:00' },
    ];
    expect(latestConsents(rows)).toEqual({ assist: true, notify: false });
  });
});

describe('notifications', () => {
  it('new_device_login drives the security notice', () => {
    const n: AppNotification = { id: '1', kind: 'new_device_login', title: 'New login', body: '...', created_at: '2026-12-05T21:13:15' };
    expect(isNewLoginNotice(n)).toBe(true);
    expect(isNewLoginNotice({ ...n, kind: 'status_changed' })).toBe(false);
  });
});

describe('citizen timeline', () => {
  it('hides internal audit kinds and merges repeats', () => {
    const ev = (seq: number, kind: string): TimelineEvent => ({ seq, kind, ts: `2026-12-05T20:5${seq}:00` });
    const out = citizenTimeline([
      ev(1, 'case_created'),
      ev(2, 'facts_updated'),
      ev(3, 'facts_updated'),
      ev(4, 'harness_step'),
      ev(5, 'risk_checked'),
      ev(6, 'eligibility_decided'),
      ev(7, 'fraud_intent_flagged'),
    ]);
    expect(out.map((e) => e.kind)).toEqual(['case_created', 'facts_updated', 'eligibility_decided']);
    expect(out[1].seq).toBe(3);
  });
});
