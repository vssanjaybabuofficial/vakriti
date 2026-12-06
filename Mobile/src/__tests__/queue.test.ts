import { ApiError, NetworkError } from '@/lib/api/errors';
import { MemoryQueueStore, OfflineQueue, type Handlers } from '@/lib/offline/queue';

function setup(handlers: Partial<Handlers> = {}) {
  let now = 1_000;
  let n = 0;
  const sent: string[] = [];
  const dropped: string[] = [];
  const h: Handlers = {
    message: handlers.message ?? (async (p) => void sent.push(p.text)),
    upload: handlers.upload ?? (async (p) => void sent.push(p.name)),
  };
  const q = new OfflineQueue(new MemoryQueueStore(), h, {
    now: () => now,
    newId: () => `id${String(++n).padStart(3, '0')}`,
    baseDelayMs: 1000,
    maxAttempts: 3,
    onDropped: (it) => dropped.push(it.id),
  });
  return { q, sent, dropped, advance: (ms: number) => (now += ms) };
}

const msg = (text: string) => ({ conversation_id: 'c1', text, idempotency_key: `k-${text}` });

describe('OfflineQueue', () => {
  it('sends items in FIFO order and removes them', async () => {
    const { q, sent } = setup();
    await q.enqueue('message', msg('one'));
    await q.enqueue('upload', { case_id: 'k', uri: 'file:///a.jpg', name: 'a.jpg', type: 'image/jpeg' });
    await q.enqueue('message', msg('two'));
    const r = await q.flush();
    expect(sent).toEqual(['one', 'a.jpg', 'two']);
    expect(r).toMatchObject({ sent: 3, remaining: 0, stoppedBy: 'empty' });
  });

  it('stops at the first network error, keeps order, and backs off', async () => {
    let online = false;
    const sent: string[] = [];
    const { q, advance } = setup({
      message: async (p) => {
        if (!online) throw new NetworkError();
        sent.push(p.text);
      },
    });
    await q.enqueue('message', msg('a'));
    await q.enqueue('message', msg('b'));
    expect(await q.flush()).toMatchObject({ sent: 0, remaining: 2, stoppedBy: 'network' });
    const [first] = await q.list();
    expect(first.attempts).toBe(1);
    expect(first.next_attempt_at).toBe(1_000 + 1000);

    online = true;
    // Still inside the backoff window: nothing is sent.
    expect(await q.flush()).toMatchObject({ sent: 0, stoppedBy: 'backoff' });
    advance(1000);
    expect(await q.flush()).toMatchObject({ sent: 2, remaining: 0 });
    expect(sent).toEqual(['a', 'b']);
  });

  it('drops permanently failing items (4xx) and continues with the rest', async () => {
    const { q, sent, dropped } = setup({
      message: async (p) => {
        if (p.text === 'bad') throw new ApiError(422, 'invalid', 'bad');
        sent.push(p.text);
      },
    });
    await q.enqueue('message', msg('bad'));
    await q.enqueue('message', msg('good'));
    const r = await q.flush();
    expect(r).toMatchObject({ sent: 1, dropped: 1, remaining: 0 });
    expect(dropped).toEqual(['id001']);
    expect(sent).toEqual(['good']);
  });

  it('retries 5xx with backoff and gives up after maxAttempts', async () => {
    const { q, dropped, advance } = setup({
      message: async () => {
        throw new ApiError(503, 'unavailable', '');
      },
    });
    await q.enqueue('message', msg('x'));
    await q.flush(); // attempt 1
    advance(1000);
    await q.flush(); // attempt 2
    advance(2000);
    const r = await q.flush(); // attempt 3 -> dropped
    expect(r.dropped).toBe(1);
    expect(dropped).toEqual(['id001']);
    expect(await q.list()).toHaveLength(0);
  });

  it('does not treat 401 or 429 as permanent', () => {
    expect(new ApiError(401, '', '').isPermanent).toBe(false);
    expect(new ApiError(429, '', '').isPermanent).toBe(false);
    expect(new ApiError(404, '', '').isPermanent).toBe(true);
  });

  it('shares one run between concurrent flush calls', async () => {
    let calls = 0;
    const { q } = setup({
      message: async () => {
        calls++;
        await new Promise((r) => setTimeout(r, 5));
      },
    });
    await q.enqueue('message', msg('once'));
    await Promise.all([q.flush(), q.flush(), q.flush()]);
    expect(calls).toBe(1);
  });

  it('notifies subscribers when items change', async () => {
    const { q } = setup();
    const seen: number[] = [];
    q.subscribe((items) => seen.push(items.length));
    await q.enqueue('message', msg('a'));
    await q.flush();
    expect(seen).toEqual([1, 0]);
  });

  it('caps exponential backoff', () => {
    const { q } = setup();
    expect(q.backoff(1)).toBe(1000);
    expect(q.backoff(3)).toBe(4000);
    expect(q.backoff(50)).toBe(5 * 60_000);
  });
});
