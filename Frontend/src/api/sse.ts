// Server-sent events over a POST response (fetch + ReadableStream; EventSource cannot POST).
import { ApiError, authedFetch, isStepUpError, parseError, type RequestOptions } from "./http";

export interface SSEEvent {
  event: string;
  data: string;
  id?: string;
}

/**
 * Incremental SSE parser (WHATWG event-stream rules, minus retry):
 * - lines end with \n, \r\n or \r; an empty line dispatches the event
 * - "field: value" (one leading space after the colon is stripped)
 * - multiple data lines are joined with \n
 * - lines starting with ":" are comments
 * - an event with no data lines is not dispatched
 * - default event name is "message"
 */
export class SSEParser {
  private buffer = "";
  private eventName = "";
  private dataLines: string[] = [];
  private lastId: string | undefined;
  private sawCR = false;

  /** Feed a decoded text chunk; returns the events completed by it. */
  push(chunk: string): SSEEvent[] {
    const out: SSEEvent[] = [];
    let text = chunk;
    // A \r at the end of the previous chunk followed by \n here is one line break.
    if (this.sawCR && text.startsWith("\n")) text = text.slice(1);
    this.sawCR = false;
    this.buffer += text;
    let start = 0;
    for (let i = 0; i < this.buffer.length; i++) {
      const ch = this.buffer[i];
      if (ch !== "\n" && ch !== "\r") continue;
      const line = this.buffer.slice(start, i);
      if (ch === "\r") {
        if (i + 1 < this.buffer.length) {
          if (this.buffer[i + 1] === "\n") i++;
        } else {
          this.sawCR = true;
        }
      }
      start = i + 1;
      const ev = this.line(line);
      if (ev) out.push(ev);
    }
    this.buffer = this.buffer.slice(start);
    return out;
  }

  /** Flush at end of stream (a final event without the trailing blank line is still delivered). */
  end(): SSEEvent[] {
    const out: SSEEvent[] = [];
    if (this.buffer) {
      const ev = this.line(this.buffer);
      if (ev) out.push(ev);
      this.buffer = "";
    }
    const ev = this.dispatch();
    if (ev) out.push(ev);
    return out;
  }

  private line(line: string): SSEEvent | null {
    if (line === "") return this.dispatch();
    if (line.startsWith(":")) return null;
    const colon = line.indexOf(":");
    const field = colon < 0 ? line : line.slice(0, colon);
    let value = colon < 0 ? "" : line.slice(colon + 1);
    if (value.startsWith(" ")) value = value.slice(1);
    if (field === "event") this.eventName = value;
    else if (field === "data") this.dataLines.push(value);
    else if (field === "id") this.lastId = value;
    return null;
  }

  private dispatch(): SSEEvent | null {
    if (this.dataLines.length === 0) {
      this.eventName = "";
      return null;
    }
    const ev: SSEEvent = { event: this.eventName || "message", data: this.dataLines.join("\n") };
    if (this.lastId !== undefined) ev.id = this.lastId;
    this.eventName = "";
    this.dataLines = [];
    return ev;
  }
}

export function parseSSEData<T = unknown>(ev: SSEEvent): T | string {
  try {
    return JSON.parse(ev.data) as T;
  } catch {
    return ev.data;
  }
}

/** POST and stream SSE events to `onEvent`. Resolves when the stream ends. */
export async function streamSSE(
  path: string,
  opts: RequestOptions & { onEvent: (name: string, data: unknown) => void; onStepUp?: () => Promise<boolean> },
): Promise<void> {
  const res = await authedFetch(path, { ...opts, method: "POST", headers: { Accept: "text/event-stream", ...(opts.headers ?? {}) } });
  if (!res.ok) {
    const err = await parseError(res);
    if (isStepUpError(err) && opts.onStepUp && (await opts.onStepUp())) {
      return streamSSE(path, { ...opts, onStepUp: undefined });
    }
    throw err;
  }
  if (!res.body) throw new ApiError(500, "no_stream", "The server sent no stream.");
  const reader = res.body.getReader();
  const decoder = new TextDecoder();
  const parser = new SSEParser();
  for (;;) {
    const { value, done } = await reader.read();
    if (done) break;
    for (const ev of parser.push(decoder.decode(value, { stream: true }))) opts.onEvent(ev.event, parseSSEData(ev));
  }
  for (const ev of parser.push(decoder.decode())) opts.onEvent(ev.event, parseSSEData(ev));
  for (const ev of parser.end()) opts.onEvent(ev.event, parseSSEData(ev));
}
