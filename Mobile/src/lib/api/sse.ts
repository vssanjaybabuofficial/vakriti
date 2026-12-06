import type { StreamEvent } from './types';

/** One raw Server-Sent Event as received on the wire. */
export interface RawSSEEvent {
  event: string;
  data: string;
  id?: string;
}

/**
 * Incremental text/event-stream parser (WHATWG SSE rules):
 * - events end at a blank line; lines end with \n, \r\n or \r
 * - `data:` lines are joined with \n; one optional space after the colon is dropped
 * - lines starting with `:` are comments (keep-alives)
 * - the event name defaults to "message"
 * Feed it decoded text chunks of any size; it keeps partial lines between calls.
 */
export class SSEParser {
  private buffer = '';
  private dataLines: string[] = [];
  private eventName = '';
  private lastId: string | undefined;
  private pendingCR = false;

  feed(chunk: string): RawSSEEvent[] {
    const out: RawSSEEvent[] = [];
    let text = chunk;
    // A \r at the end of the previous chunk may be the first half of \r\n.
    if (this.pendingCR && text.startsWith('\n')) text = text.slice(1);
    this.pendingCR = false;
    this.buffer += text;

    let start = 0;
    for (let i = 0; i < this.buffer.length; i++) {
      const ch = this.buffer[i];
      if (ch !== '\n' && ch !== '\r') continue;
      const line = this.buffer.slice(start, i);
      if (ch === '\r') {
        if (i + 1 < this.buffer.length) {
          if (this.buffer[i + 1] === '\n') i++;
        } else {
          this.pendingCR = true;
        }
      }
      start = i + 1;
      const ev = this.processLine(line);
      if (ev) out.push(ev);
    }
    this.buffer = this.buffer.slice(start);
    return out;
  }

  /** Flush a final event when the stream closes without a trailing blank line. */
  end(): RawSSEEvent[] {
    const out: RawSSEEvent[] = [];
    if (this.buffer.length) {
      const ev = this.processLine(this.buffer);
      if (ev) out.push(ev);
      this.buffer = '';
    }
    const ev = this.dispatch();
    if (ev) out.push(ev);
    return out;
  }

  private processLine(line: string): RawSSEEvent | null {
    if (line === '') return this.dispatch();
    if (line.startsWith(':')) return null;
    const colon = line.indexOf(':');
    const field = colon === -1 ? line : line.slice(0, colon);
    let value = colon === -1 ? '' : line.slice(colon + 1);
    if (value.startsWith(' ')) value = value.slice(1);
    switch (field) {
      case 'event':
        this.eventName = value;
        break;
      case 'data':
        this.dataLines.push(value);
        break;
      case 'id':
        this.lastId = value;
        break;
      default:
        break; // "retry" and unknown fields are ignored
    }
    return null;
  }

  private dispatch(): RawSSEEvent | null {
    if (this.dataLines.length === 0) {
      this.eventName = '';
      return null;
    }
    const ev: RawSSEEvent = {
      event: this.eventName || 'message',
      data: this.dataLines.join('\n'),
      ...(this.lastId !== undefined ? { id: this.lastId } : {}),
    };
    this.dataLines = [];
    this.eventName = '';
    return ev;
  }
}

const KNOWN = new Set(['user_message', 'transcript', 'delta', 'tool', 'card', 'done', 'error']);

/** Turn a raw event into a typed contract event. Unknown names or bad JSON return null. */
export function toStreamEvent(raw: RawSSEEvent): StreamEvent | null {
  if (!KNOWN.has(raw.event)) return null;
  let data: unknown;
  try {
    data = JSON.parse(raw.data);
  } catch {
    if (raw.event === 'delta') return { event: 'delta', data: { text: raw.data } };
    return null;
  }
  if (data === null || typeof data !== 'object') return null;
  if (raw.event === 'card') {
    const d = data as { type?: unknown; data?: unknown };
    if (typeof d.type !== 'string') return null;
    return { event: 'card', data: { type: d.type, data: (d.data ?? {}) as never } as StreamEvent['data'] } as StreamEvent;
  }
  return { event: raw.event, data } as StreamEvent;
}
