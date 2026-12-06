/**
 * @jest-environment node
 *
 * Live API contract test for the citizen app. Uses the app's own client (api.*, streamPost,
 * SSEParser, step-up hook) against a running backend:
 *
 *   MOBILE_LIVE_API=http://localhost:27080 npx jest src/__tests__/contract.live.test.ts
 *
 * The backend must run with VAKRITI_ENV=local (dev login) and VAKRITI_FAKE_LLM=true (offline
 * assistant, offline document check, voice notes transcribed from `text_hint`).
 * Without MOBILE_LIVE_API every test here is skipped.
 */
import type * as ClientModule from '@/lib/api/client';
import type * as EndpointsModule from '@/lib/api/endpoints';
import type * as ErrorsModule from '@/lib/api/errors';
import type * as StreamModule from '@/lib/api/stream';
import type {
  AppNotification,
  ChatCard,
  EligibilityCardData,
  Me,
  StreamEvent,
} from '@/lib/api/types';
import type * as SessionModule from '@/lib/auth/session';
import type * as ConsentsModule from '@/lib/consents';
import type * as PushModule from '@/lib/push';
import type * as TimelineModule from '@/lib/timeline';
import type * as UseChatModule from '@/lib/useChat';
import { nodeFetch } from '@/testing/nodeFetch';

// push.ts sets a notification handler at import; the native module is not needed here.
jest.mock('expo-notifications', () => ({
  setNotificationHandler: jest.fn(),
  AndroidImportance: { DEFAULT: 3 },
}));

const LIVE = (process.env.MOBILE_LIVE_API ?? '').replace(/\/+$/, '');
const describeLive = LIVE ? describe : describe.skip;

// The backend allows 30 requests a minute per user; pacedFetch waits when it says rate_limited.
jest.setTimeout(240_000);

let rateLimitWaits = 0;
const sleep = (ms: number) => new Promise((r) => setTimeout(r, ms));

async function pacedFetch(input: string | URL, init?: Parameters<typeof nodeFetch>[1]): Promise<Response> {
  for (let attempt = 0; ; attempt++) {
    const res = await nodeFetch(input, init);
    if (res.status !== 429 || attempt >= 20) return res;
    const text = await res.clone().text();
    if (!text.includes('rate_limited')) return res;
    rateLimitWaits++;
    await sleep(4000);
  }
}

// Modules are required after the fetch polyfill is in place.
let api: typeof EndpointsModule.api;
let client: typeof ClientModule;
let errors: typeof ErrorsModule;
let stream: typeof StreamModule;
let session: typeof SessionModule;
let consents: typeof ConsentsModule;
let push: typeof PushModule;
let timeline: typeof TimelineModule;
let useChat: typeof UseChatModule;

/** One SSE turn through the app's own streaming client and parser. */
async function turn(conversationId: string, text: string, key?: string): Promise<StreamEvent[]> {
  const events: StreamEvent[] = [];
  await stream.sendMessageStream(conversationId, text, key ?? `live-${Date.now()}-${Math.random()}`, (e) => events.push(e));
  return events;
}

const names = (evs: StreamEvent[]) => evs.map((e) => e.event);
const cardsOf = (evs: StreamEvent[], type?: ChatCard['type']) =>
  evs.flatMap((e) => (e.event === 'card' && (!type || e.data.type === type) ? [e.data] : []));

/**
 * Unique per run: the backend's claim checks put a second open application for the same
 * beneficiary (name + ration card) on hold, which is right but not what this test is about.
 */
const RATION_CARD = `${Array.from({ length: 4 }, () => String.fromCharCode(65 + Math.floor(Math.random() * 26))).join('')}${String(
  Date.now(),
).slice(-6)}`;

/** Answer the offline assistant's question by keyword (it asks for one DHAS field at a time). */
function answerFor(reply: string): string {
  // Only the last question counts: the reply also repeats what was just noted ("Noted: Hospital ...").
  const sentences = reply.split(/(?<=[.?!])\s+/);
  const q = ([...sentences].reverse().find((x) => x.includes('?')) ?? reply).toLowerCase();
  if (q.includes('ration card')) return `ration card ${RATION_CARD}`;
  if (q.includes('income')) return 'income is 90000';
  if (q.includes('hospital')) return 'Lakeside Heart Centre';
  if (q.includes('package') || q.includes('procedure')) return 'Cardiac CABG';
  if (q.includes('amount')) return '120000';
  if (q.includes('district')) return 'North District';
  if (q.includes('mobile')) return '9000000001';
  if (q.includes('name')) return 'Murugesan';
  return 'North District';
}

/** A small, valid JPEG (600x400, above the backend's 100 px "too small" limit). */
async function makeJpeg(): Promise<Buffer> {
  // jimp-compact ships with Expo's tooling (expo/image-utils); pure JS, no native code.
  // eslint-disable-next-line @typescript-eslint/no-require-imports
  const Jimp = require('jimp-compact');
  const img = await new Promise<{ getBufferAsync: (m: string) => Promise<Buffer> }>((resolve, reject) => {
    new Jimp(600, 400, 0xc8b4a0ff, (err: Error | null, image: { getBufferAsync: (m: string) => Promise<Buffer> }) =>
      err ? reject(err) : resolve(image),
    );
  });
  return img.getBufferAsync('image/jpeg');
}

/** 0.1 s of silent 16 kHz mono PCM16 WAV. */
function makeWav(): Uint8Array<ArrayBuffer> {
  const samples = 1600;
  const buf = Buffer.alloc(44 + samples * 2);
  buf.write('RIFF', 0);
  buf.writeUInt32LE(36 + samples * 2, 4);
  buf.write('WAVEfmt ', 8);
  buf.writeUInt32LE(16, 16);
  buf.writeUInt16LE(1, 20);
  buf.writeUInt16LE(1, 22);
  buf.writeUInt32LE(16000, 24);
  buf.writeUInt32LE(32000, 28);
  buf.writeUInt16LE(2, 32);
  buf.writeUInt16LE(16, 34);
  buf.write('data', 36);
  buf.writeUInt32LE(samples * 2, 40);
  const out = new Uint8Array(new ArrayBuffer(buf.length));
  out.set(buf);
  return out;
}

describeLive('live API contract (citizen app client)', () => {
  const phone = `+9190${String(Date.now()).slice(-8)}`;
  let me: Me;
  let clientId: string;
  let conversationId: string;
  let caseId: string;
  const stepUps: number[] = [];
  const blocked: string[] = [];

  beforeAll(async () => {
    Object.defineProperty(globalThis, 'fetch', { value: pacedFetch, writable: true, configurable: true });
    // eslint-disable-next-line @typescript-eslint/no-require-imports
    (require('expo/fetch') as { fetch: jest.Mock }).fetch.mockImplementation(pacedFetch);
    // Point the app config at the live backend (EXPO_PUBLIC_API_URL may be inlined at build time).
    // eslint-disable-next-line @typescript-eslint/no-require-imports
    const { config } = require('@/lib/config') as { config: { apiUrl: string } };
    config.apiUrl = LIVE;
    /* eslint-disable @typescript-eslint/no-require-imports */
    api = require('@/lib/api/endpoints').api;
    client = require('@/lib/api/client');
    errors = require('@/lib/api/errors');
    stream = require('@/lib/api/stream');
    session = require('@/lib/auth/session');
    consents = require('@/lib/consents');
    push = require('@/lib/push');
    timeline = require('@/lib/timeline');
    useChat = require('@/lib/useChat');
    /* eslint-enable @typescript-eslint/no-require-imports */
    expect(client.apiUrl('/healthz')).toBe(`${LIVE}/healthz`);

    // What StepUpProvider does on a phone in dev mode: the backend accepts 123456.
    client.setAuthHooks({
      requestStepUp: async () => {
        stepUps.push(Date.now());
        await api.stepUp('123456');
        return true;
      },
      onBlocked: (m) => blocked.push(m),
      refreshToken: async () => null,
    });
  });

  it('dev login (citizen) and /api/me', async () => {
    const r = await api.devLogin(phone, 'Live Contract');
    expect(typeof r.token).toBe('string');
    expect(r.user.role).toBe('citizen');
    await session.setToken(r.token);
    me = await api.me();
    expect(me).toMatchObject({ id: r.user.id, role: 'citizen', phone, status: 'active' });
    expect(typeof me.self_client_id).toBe('string');
    clientId = me.self_client_id!;
  });

  it('create conversation; without consent the SSE stream answers error consent_required', async () => {
    const conv = await api.createConversation({ client_id: clientId });
    expect(conv).toMatchObject({ client_id: clientId, case_id: null });
    expect(typeof conv.id).toBe('string');
    conversationId = conv.id;

    const evs = await turn(conversationId, 'hello');
    expect(names(evs)).toEqual(['error']);
    const err = evs[0] as Extract<StreamEvent, { event: 'error' }>;
    expect(err.data.code).toBe('consent_required');
    expect(errors.isConsentRequired(err.data.code)).toBe(true);
  });

  it('records consent (assist, portal_draft, notify) and reads it back', async () => {
    for (const purpose of consents.CITIZEN_PURPOSES) {
      const c = await api.setConsent({ client_id: clientId, purpose, granted: true, language: 'en', text_version: 'citizen-v1' });
      expect(c).toMatchObject({ client_id: clientId, purpose, granted: true, withdrawn_at: null });
    }
    const state = consents.latestConsents(await api.consents(clientId));
    expect(state).toEqual({ assist: true, portal_draft: true, notify: true });
  });

  it('DHAS chat over SSE: user_message, delta, tool, card, done with contract card shapes', async () => {
    const first = await turn(conversationId, 'I need help with a hospital claim for heart surgery');
    const seq = names(first);
    expect(seq[0]).toBe('user_message');
    expect(seq[seq.length - 1]).toBe('done');
    expect(seq).toContain('delta');
    expect(seq).toContain('tool');
    for (const e of first) {
      if (e.event === 'tool') {
        expect(typeof e.data.name).toBe('string');
        expect(['running', 'done', 'human', 'failed']).toContain(e.data.status);
        expect(typeof e.data.summary).toBe('string');
      }
      if (e.event === 'delta') expect(typeof e.data.text).toBe('string');
    }
    const um = first[0] as Extract<StreamEvent, { event: 'user_message' }>;
    expect(um.data).toMatchObject({ role: 'user', modality: 'text', cards: [] });
    expect(typeof um.data.seq).toBe('number');

    // The app's reducer folds the stream into the finished turn.
    const live = first.reduce(useChat.applyStreamEvent, {
      userText: null, modality: 'text', transcribing: false, text: '', tools: [], cards: [], done: false, error: null,
    } as UseChatModule.LiveTurn);
    expect(live.done).toBe(true);
    expect(live.error).toBeNull();
    expect(live.text.length).toBeGreaterThan(0);

    let all = [...first];
    let lastText = (first[first.length - 1] as Extract<StreamEvent, { event: 'done' }>).data.message.text;
    for (let i = 0; i < 12 && !cardsOf(all, 'documents_needed').length; i++) {
      const evs = await turn(conversationId, answerFor(lastText));
      expect(names(evs)[0]).toBe('user_message');
      expect(names(evs)[evs.length - 1]).toBe('done');
      all = all.concat(evs);
      lastText = (evs[evs.length - 1] as Extract<StreamEvent, { event: 'done' }>).data.message.text;
    }

    const elig = cardsOf(all, 'eligibility');
    expect(elig.length).toBeGreaterThan(0);
    const e = elig[elig.length - 1].data as EligibilityCardData;
    expect(e.scheme).toBe('DHAS');
    expect(e.outcome).toBe('eligible');
    expect(Array.isArray(e.cited_rules) && e.cited_rules.every((r) => typeof r === 'string')).toBe(true);
    expect(Array.isArray(e.failed_rules)).toBe(true);
    for (const d of e.missing_documents) expect(d).toEqual({ type: expect.any(String), label: expect.any(String) });

    const needed = cardsOf(all, 'documents_needed');
    expect(needed.length).toBeGreaterThan(0);
    const docs = (needed[0].data as { documents: { type: string; label: string }[] }).documents;
    expect(docs.map((d) => d.type)).toEqual(expect.arrayContaining(['ration_card', 'aadhaar']));

    // The done message carries the same cards as the stream.
    const doneWithCards = all.filter(
      (x): x is Extract<StreamEvent, { event: 'done' }> => x.event === 'done' && x.data.message.cards.length > 0,
    );
    expect(doneWithCards.length).toBeGreaterThan(0);

    const conv = await api.conversation(conversationId);
    expect(typeof conv.case_id).toBe('string');
    caseId = conv.case_id!;

    const msgs = await api.messages(conversationId);
    expect(msgs.map((m) => m.seq)).toEqual([...msgs.map((m) => m.seq)].sort((a, b) => a - b));
    expect(msgs.some((m) => m.role === 'assistant' && m.cards.some((c) => c.type === 'eligibility'))).toBe(true);
  });

  it('replays a repeated idempotency key without a new turn', async () => {
    const key = `live-replay-${Date.now()}`;
    await turn(conversationId, 'what documents do I need', key);
    const again = await turn(conversationId, 'what documents do I need', key);
    expect(names(again)).toEqual(['user_message', 'done']);
    expect((again[1] as Extract<StreamEvent, { event: 'done' }>).data.replayed).toBe(true);
  });

  it('voice note: multipart `audio` + `text_hint` gives transcript then the normal turn', async () => {
    const evs: StreamEvent[] = [];
    const audio = new Blob([makeWav()], { type: 'audio/wav' });
    await stream.sendVoiceNoteStream(conversationId, audio, (e) => evs.push(e), undefined, {
      idempotencyKey: `live-voice-${Date.now()}`,
      textHint: 'what documents do I need',
      filename: 'note.wav',
    });
    const seq = names(evs);
    expect(seq.slice(0, 2)).toEqual(['transcript', 'user_message']);
    expect(seq[seq.length - 1]).toBe('done');
    expect((evs[0] as Extract<StreamEvent, { event: 'transcript' }>).data.text).toBe('what documents do I need');
    expect((evs[1] as Extract<StreamEvent, { event: 'user_message' }>).data.modality).toBe('voice_note');
  });

  it('uploads a generated JPEG as multipart `file` + `doc_type`', async () => {
    const jpeg = await makeJpeg();
    expect(jpeg.subarray(0, 2).toString('hex')).toBe('ffd8');
    const r = await api.uploadDocument(caseId, { blob: new Blob([new Uint8Array(jpeg)], { type: 'image/jpeg' }), name: 'ration.jpg' }, 'ration_card');
    expect(r).toMatchObject({ doc_type: 'ration_card', status: 'verified', issues: [] });
    expect(typeof r.id).toBe('string');
    expect(r.bytes).toBeLessThanOrEqual(200 * 1024);
  });

  it('case card, case list and citizen timeline have the contract fields', async () => {
    const c = await api.case(caseId);
    expect(c).toMatchObject({ id: caseId, client_id: clientId, scheme: 'DHAS', portal_draft: null });
    expect(c).toHaveProperty('hold_reason'); // null unless status is on_hold_review
    expect(c.hold_reason == null).toBe(c.status !== 'on_hold_review');
    expect(typeof c.status).toBe('string');
    expect(typeof c.created_at).toBe('string');
    expect(c.risk).toEqual({ score: expect.any(Number), reasons: expect.any(Array) });
    expect((c.decision as { outcome?: string } | null)?.outcome).toBe('eligible');
    const doc = (c.documents ?? []).find((d) => d.doc_type === 'ration_card');
    expect(doc).toMatchObject({ status: 'verified' });

    const list = await api.cases(clientId);
    const item = list.find((x) => x.id === caseId);
    expect(item).toBeDefined();
    expect(item).toHaveProperty('arn');
    expect(item).toHaveProperty('hold_reason');
    expect(item!.risk).toEqual({ score: expect.any(Number), reasons: expect.any(Array) });

    const events = await api.timeline(caseId);
    expect(events.length).toBeGreaterThan(0);
    expect(events[0]).toMatchObject({ seq: expect.any(Number), ts: expect.any(String), kind: expect.any(String) });
    const shown = timeline.citizenTimeline(events);
    expect(shown.map(timeline.eventKind)).toEqual(expect.arrayContaining(['case_created', 'document_checked']));
  });

  it('second citizen session (keeps each user under the per-minute limit)', async () => {
    const r = await api.devLogin(`+9191${String(Date.now()).slice(-8)}`, 'Live Contract Two');
    await session.setToken(r.token);
    const me2 = await api.me();
    expect(me2.role).toBe('citizen');
    clientId = me2.self_client_id!;
  });

  it('portal link start needs step-up; the app answers the step-up and retries', async () => {
    const before = stepUps.length;
    const r = await api.portalLinkStart(clientId, 'vakriti://portal-linked');
    expect(stepUps.length).toBe(before + 1);
    expect(r.authorize_url).toMatch(/\/oauth\/authorize\?/);
    const u = new URL(r.authorize_url);
    expect(u.searchParams.get('code_challenge_method')).toBe('S256');
    expect(u.searchParams.get('redirect_uri')).toBe('vakriti://portal-linked');
    expect(u.searchParams.get('state')).toBeTruthy();
    expect(typeof r.link_id).toBe('string');

    // complete with an unknown state: 409 bad_state in the standard error shape
    await expect(api.portalLinkComplete('nope', 'unknown-state')).rejects.toMatchObject({ status: 409, code: 'bad_state' });
    // The list shows active/paused/revoked links only; a started (pending) link is not listed.
    const links = await api.portalLinks(clientId);
    expect(Array.isArray(links)).toBe(true);
    expect(links.find((l) => l.id === r.link_id)).toBeUndefined();
  });

  it('a second device triggers a new_device_login notification; mark it read', async () => {
    const a = await api.registerDevice(`live-a-${phone}`, 'android');
    expect(a.new_device).toBe(false);
    const b = await api.registerDevice(`live-b-${phone}`, 'android');
    expect(b.new_device).toBe(true);

    const list: AppNotification[] = await api.notifications();
    const n = list.find((x) => x.kind === 'new_device_login');
    expect(n).toBeDefined();
    expect(n).toMatchObject({ title: expect.any(String), body: expect.any(String), read: false, read_at: null });
    expect(push.isNewLoginNotice(n!)).toBe(true);
    expect(push.isUnread(n!)).toBe(true);

    const read = await api.markNotificationRead(n!.id);
    expect(read).toMatchObject({ id: n!.id, read: true });
    expect(push.isUnread(read)).toBe(false);
    expect((await api.notifications(true)).some((x) => x.id === n!.id)).toBe(false);
  });

  it('errors use {detail:{code,message}}; validation errors map to validation_error', async () => {
    await expect(api.case('does-not-exist')).rejects.toMatchObject({ status: 404, code: 'not_found' });
    await expect(api.updateMe({ language: 'xx' })).rejects.toMatchObject({ status: 422, code: 'bad_language' });
    const e = await api.stepUp('000000').catch((x: unknown) => x);
    expect(e).toBeInstanceOf(errors.ApiError);
    expect((e as ErrorsModule.ApiError).code).toBe('step_up_failed');
    expect(errors.isStepUpError(e)).toBe(false); // a wrong code must not reopen the sheet
    expect(blocked).toEqual([]);
  });

  afterAll(() => {
    if (rateLimitWaits) console.info(`live contract: waited ${rateLimitWaits}x for the backend rate limit`);
  });
});
