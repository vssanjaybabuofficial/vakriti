import { fetch as expoFetch } from 'expo/fetch';

import { apiUrl, authHeaders, getAuthHooks, refreshTokenOnce, reportAuthFailure } from './client';
import { ApiError, isStepUpError, NetworkError, parseErrorBody } from './errors';
import { SSEParser, toStreamEvent } from './sse';
import type { StreamEvent } from './types';

export interface StreamOptions {
  json?: unknown;
  form?: FormData;
  signal?: AbortSignal;
  onEvent: (e: StreamEvent) => void;
}

async function open(path: string, opts: StreamOptions) {
  const headers = await authHeaders({ Accept: 'text/event-stream' });
  let body: FormData | string | undefined;
  if (opts.form) body = opts.form;
  else if (opts.json !== undefined) {
    headers['Content-Type'] = 'application/json';
    body = JSON.stringify(opts.json);
  }
  try {
    return await expoFetch(apiUrl(path), { method: 'POST', headers, body, signal: opts.signal });
  } catch (e) {
    if (e instanceof Error && e.name === 'AbortError') throw e;
    throw new NetworkError(e instanceof Error ? e.message : 'network');
  }
}

async function errorFrom(res: { status: number; text: () => Promise<string> }): Promise<ApiError> {
  let parsed: unknown = null;
  try {
    const t = await res.text();
    parsed = t ? JSON.parse(t) : null;
  } catch {
    parsed = null;
  }
  return parseErrorBody(res.status, parsed);
}

/**
 * POST that answers with text/event-stream (assistant messages, voice notes).
 * Uses expo/fetch because React Native's built-in fetch cannot stream a response body.
 * Resolves when the stream closes. Throws ApiError / NetworkError before the stream starts.
 */
export async function streamPost(path: string, opts: StreamOptions, allowRetry = true): Promise<void> {
  let res = await open(path, opts);

  if (!res.ok) {
    const err = await errorFrom(res);
    if (res.status === 401 && !isStepUpError(err) && allowRetry) {
      const token = await refreshTokenOnce();
      if (!token) {
        getAuthHooks().onSignedOut();
        throw err;
      }
      res = await open(path, opts);
      if (!res.ok) {
        const again = await errorFrom(res);
        reportAuthFailure(again);
        throw again;
      }
    } else if (isStepUpError(err) && allowRetry) {
      if (await getAuthHooks().requestStepUp()) return streamPost(path, opts, false);
      throw err;
    } else {
      reportAuthFailure(err);
      throw err;
    }
  }

  const reader = res.body?.getReader();
  if (!reader) {
    // No streaming body: parse whatever came back in one go.
    const text = await res.text();
    const parser = new SSEParser();
    for (const raw of [...parser.feed(text), ...parser.end()]) {
      const ev = toStreamEvent(raw);
      if (ev) opts.onEvent(ev);
    }
    return;
  }

  const decoder = new TextDecoder();
  const parser = new SSEParser();
  try {
    for (;;) {
      const { done, value } = await reader.read();
      if (done) break;
      const text = decoder.decode(value, { stream: true });
      for (const raw of parser.feed(text)) {
        const ev = toStreamEvent(raw);
        if (ev) opts.onEvent(ev);
      }
    }
    const tail = decoder.decode();
    for (const raw of [...parser.feed(tail), ...parser.end()]) {
      const ev = toStreamEvent(raw);
      if (ev) opts.onEvent(ev);
    }
  } finally {
    reader.releaseLock?.();
  }
}

export function sendMessageStream(
  conversationId: string,
  text: string,
  idempotencyKey: string,
  onEvent: (e: StreamEvent) => void,
  signal?: AbortSignal,
) {
  return streamPost(`/api/conversations/${encodeURIComponent(conversationId)}/messages`, {
    json: { text, idempotency_key: idempotencyKey },
    onEvent,
    signal,
  });
}

/**
 * Multipart fields (backend conversations.py): `audio` (m4a, opus, ogg, webm or wav; up to 10 MB),
 * optional `idempotency_key`, and `text_hint` (only used by an offline VAKRITI_FAKE_LLM backend as
 * the transcript). `audio` must be an expo-file-system File (implements Blob + bytes()), which
 * expo/fetch can encode, or any Blob.
 */
export function sendVoiceNoteStream(
  conversationId: string,
  audio: Blob,
  onEvent: (e: StreamEvent) => void,
  signal?: AbortSignal,
  extra: { idempotencyKey?: string; textHint?: string; filename?: string } = {},
) {
  const form = new FormData();
  if (extra.filename) form.append('audio', audio, extra.filename);
  else form.append('audio', audio);
  if (extra.idempotencyKey) form.append('idempotency_key', extra.idempotencyKey);
  if (extra.textHint) form.append('text_hint', extra.textHint);
  return streamPost(`/api/conversations/${encodeURIComponent(conversationId)}/voice-note`, { form, onEvent, signal });
}
