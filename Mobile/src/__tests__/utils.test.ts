import { isStepUpError, ApiError, parseErrorBody } from '@/lib/api/errors';
import type { StreamEvent } from '@/lib/api/types';
import { formatRupees } from '@/lib/i18n';
import { parseRedirect } from '@/lib/portalLink';
import { applyStreamEvent, type LiveTurn } from '@/lib/useChat';
import { base64ToBytes, pcm16ToFloat32 } from '@/lib/voice/pcm';
import { latestConsents } from '@/lib/consents';

describe('applyStreamEvent', () => {
  const start: LiveTurn = { userText: null, modality: 'voice_note', transcribing: true, text: '', tools: [], cards: [], done: false, error: null };
  it('builds a turn from a voice-note stream', () => {
    const events: StreamEvent[] = [
      { event: 'transcript', data: { text: 'pension for my mother', language: 'en' } },
      { event: 'tool', data: { name: 'check_eligibility', status: 'running' } },
      { event: 'delta', data: { text: 'She ' } },
      { event: 'delta', data: { text: 'qualifies.' } },
      { event: 'tool', data: { name: 'check_eligibility', status: 'done' } },
      { event: 'card', data: { type: 'info', data: { text: 'x' } } },
    ];
    const t = events.reduce(applyStreamEvent, start);
    expect(t.userText).toBe('pension for my mother');
    expect(t.transcribing).toBe(false);
    expect(t.text).toBe('She qualifies.');
    expect(t.tools).toEqual([{ name: 'check_eligibility', status: 'done', summary: undefined }]);
    expect(t.cards).toHaveLength(1);
    const done = applyStreamEvent(t, { event: 'done', data: { message: { seq: 4, role: 'assistant', modality: 'text', text: 'She qualifies.', cards: [], created_at: '' } } });
    expect(done.done).toBe(true);
    expect(done.cards).toHaveLength(1);
    expect(applyStreamEvent(t, { event: 'error', data: { code: 'quota', message: '' } }).error).toBe('quota');
  });
});

describe('errors', () => {
  it('unpacks the contract error shape', () => {
    const e = parseErrorBody(403, { detail: { code: 'step_up_required', message: 'Confirm OTP' } });
    expect(e.code).toBe('step_up_required');
    expect(isStepUpError(e)).toBe(true);
    expect(isStepUpError(new ApiError(403, 'forbidden', ''))).toBe(false);
    expect(parseErrorBody(422, { detail: 'Bad input' }).message).toBe('Bad input');
  });
});

describe('helpers', () => {
  it('formats rupees with Indian grouping', () => {
    expect(formatRupees(120000)).toBe('₹1,20,000');
    expect(formatRupees(2500)).toBe('₹2,500');
    expect(formatRupees(60)).toBe('₹60');
    expect(formatRupees(12345678)).toBe('₹1,23,45,678');
  });

  it('parses the portal redirect', () => {
    expect(parseRedirect('vakriti://portal-linked?code=abc&state=s%201')).toEqual({ code: 'abc', state: 's 1', error: undefined });
    expect(parseRedirect('vakriti://portal-linked?error=access_denied&state=x').error).toBe('access_denied');
  });

  it('decodes base64 PCM16 to floats', () => {
    // Int16 LE samples: 0, 16384, -32768
    const bytes = base64ToBytes('AAAAQACA');
    expect(Array.from(bytes)).toEqual([0, 0, 0, 64, 0, 128]);
    expect(Array.from(pcm16ToFloat32(bytes))).toEqual([0, 0.5, -1]);
  });

  it('takes the latest consent per purpose', () => {
    const s = latestConsents([
      { client_id: 'c', purpose: 'assist', granted: true, created_at: '2026-01-01T00:00:00Z' },
      { client_id: 'c', purpose: 'assist', granted: false, created_at: '2026-02-01T00:00:00Z' },
      { client_id: 'c', purpose: 'notify', granted: true },
    ]);
    expect(s).toEqual({ assist: false, notify: true });
  });
});
