import { SSEParser, toStreamEvent } from '@/lib/api/sse';

function feedAll(chunks: string[]) {
  const p = new SSEParser();
  const out = chunks.flatMap((c) => p.feed(c));
  return [...out, ...p.end()];
}

describe('SSEParser', () => {
  it('parses a single event', () => {
    expect(feedAll(['event: delta\ndata: {"text":"Hi"}\n\n'])).toEqual([{ event: 'delta', data: '{"text":"Hi"}' }]);
  });

  it('handles events split across arbitrary chunk boundaries', () => {
    const wire = 'event: delta\ndata: {"text":"வணக்கம்"}\n\nevent: done\ndata: {"message":{"seq":2}}\n\n';
    for (let size = 1; size < wire.length; size += 3) {
      const chunks: string[] = [];
      for (let i = 0; i < wire.length; i += size) chunks.push(wire.slice(i, i + size));
      const events = feedAll(chunks);
      expect(events.map((e) => e.event)).toEqual(['delta', 'done']);
      expect(JSON.parse(events[0].data).text).toBe('வணக்கம்');
    }
  });

  it('supports CRLF and CR line endings, including CRLF split across chunks', () => {
    expect(feedAll(['event: tool\r\ndata: {"name":"x"}\r', '\n\r\n'])).toEqual([{ event: 'tool', data: '{"name":"x"}' }]);
    expect(feedAll(['event: info\rdata: a\r\r'])).toEqual([{ event: 'info', data: 'a' }]);
  });

  it('joins multi-line data and ignores comments and unknown fields', () => {
    const ev = feedAll([': keep-alive\n', 'retry: 1000\nevent: delta\ndata: line1\ndata: line2\nfoo: bar\n\n']);
    expect(ev).toEqual([{ event: 'delta', data: 'line1\nline2' }]);
  });

  it('defaults the event name to message and strips only one leading space', () => {
    expect(feedAll(['data:  two spaces\n\n'])).toEqual([{ event: 'message', data: ' two spaces' }]);
  });

  it('does not dispatch events with no data', () => {
    expect(feedAll(['event: delta\n\n'])).toEqual([]);
  });

  it('flushes a trailing event when the stream ends without a blank line', () => {
    expect(feedAll(['event: done\ndata: {}'])).toEqual([{ event: 'done', data: '{}' }]);
  });

  it('keeps the id field', () => {
    expect(feedAll(['id: 7\nevent: delta\ndata: {}\n\n'])[0].id).toBe('7');
  });
});

describe('toStreamEvent', () => {
  it('types contract events', () => {
    expect(toStreamEvent({ event: 'delta', data: '{"text":"a"}' })).toEqual({ event: 'delta', data: { text: 'a' } });
    expect(toStreamEvent({ event: 'tool', data: '{"name":"check_eligibility","status":"running"}' })).toEqual({
      event: 'tool',
      data: { name: 'check_eligibility', status: 'running' },
    });
  });

  it('unwraps cards into {type,data}', () => {
    const ev = toStreamEvent({ event: 'card', data: '{"type":"hold","data":{"reason":"r"}}' });
    expect(ev).toEqual({ event: 'card', data: { type: 'hold', data: { reason: 'r' } } });
  });

  it('drops unknown events and malformed JSON (except plain-text deltas)', () => {
    expect(toStreamEvent({ event: 'ping', data: '{}' })).toBeNull();
    expect(toStreamEvent({ event: 'card', data: '{"no":"type"}' })).toBeNull();
    expect(toStreamEvent({ event: 'done', data: 'not json' })).toBeNull();
    expect(toStreamEvent({ event: 'delta', data: 'plain' })).toEqual({ event: 'delta', data: { text: 'plain' } });
  });
});
