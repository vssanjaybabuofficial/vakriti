import { useQuery, useQueryClient } from '@tanstack/react-query';
import { randomUUID } from 'expo-crypto';
import { File } from 'expo-file-system';
import { router } from 'expo-router';
import { useCallback, useRef, useState } from 'react';

import { api } from '@/lib/api/endpoints';
import { ApiError, isConsentRequired, isNetworkError } from '@/lib/api/errors';
import { sendMessageStream, sendVoiceNoteStream } from '@/lib/api/stream';
import type { ChatCard, ChatMessage, StreamEvent, ToolStatus } from '@/lib/api/types';
import { queueMessage, useIsOnline, useOutbox } from '@/lib/offline';
import type { MessagePayload } from '@/lib/offline/queue';
import { qk } from '@/lib/queryClient';

export interface ToolState {
  name: string;
  status: ToolStatus;
  summary?: string;
}

/** The turn currently streaming (or that failed), shown under the stored messages. */
export interface LiveTurn {
  userText: string | null;
  modality: 'text' | 'voice_note';
  /** Voice notes: true until the transcript arrives. */
  transcribing: boolean;
  text: string;
  tools: ToolState[];
  cards: ChatCard[];
  done: boolean;
  error: string | null;
  /** Backend error code (SSE `error` event or HTTP error), e.g. consent_required, in_progress. */
  errorCode?: string | null;
  /** For retrying a failed text turn with the same idempotency key. */
  retry?: { text: string; key: string };
}

function mergeMessages(old: ChatMessage[] | undefined, add: ChatMessage[]): ChatMessage[] {
  const bySeq = new Map<number, ChatMessage>();
  for (const m of old ?? []) bySeq.set(m.seq, m);
  for (const m of add) if (m && typeof m.seq === 'number') bySeq.set(m.seq, m);
  return [...bySeq.values()].sort((a, b) => a.seq - b.seq);
}

/** Pure reducer for stream events, exported for tests. */
export function applyStreamEvent(turn: LiveTurn, ev: StreamEvent): LiveTurn {
  switch (ev.event) {
    case 'transcript':
      return { ...turn, userText: ev.data.text, transcribing: false };
    case 'user_message':
      return { ...turn, userText: ev.data.text ?? turn.userText, transcribing: false };
    case 'delta':
      return { ...turn, text: turn.text + (ev.data.text ?? '') };
    case 'tool': {
      const others = turn.tools.filter((x) => x.name !== ev.data.name);
      return { ...turn, tools: [...others, { name: ev.data.name, status: ev.data.status, summary: ev.data.summary }] };
    }
    case 'card':
      return { ...turn, cards: [...turn.cards, ev.data] };
    case 'done':
      return { ...turn, done: true, text: ev.data.message?.text ?? turn.text, cards: ev.data.message?.cards?.length ? ev.data.message.cards : turn.cards };
    case 'error':
      return { ...turn, error: ev.data.message || ev.data.code || 'error', errorCode: ev.data.code || null };
    default:
      return turn;
  }
}

export function useChat(conversationId: string) {
  const qc = useQueryClient();
  const online = useIsOnline();
  const [live, setLive] = useState<LiveTurn | null>(null);
  const abortRef = useRef<AbortController | null>(null);

  const messagesQ = useQuery({
    queryKey: qk.messages(conversationId),
    queryFn: () => api.messages(conversationId, 0),
    enabled: !!conversationId,
  });

  const queued = useOutbox((i) => {
    if (i.kind !== 'message') return false;
    try {
      return (JSON.parse(i.payload) as MessagePayload).conversation_id === conversationId;
    } catch {
      return false;
    }
  });

  const run = useCallback(
    async (start: LiveTurn, exec: (onEvent: (e: StreamEvent) => void, signal: AbortSignal) => Promise<void>, onNetworkFail?: () => Promise<void>) => {
      abortRef.current?.abort();
      const ctrl = new AbortController();
      abortRef.current = ctrl;
      setLive(start);
      const stored: ChatMessage[] = [];
      try {
        await exec((ev) => {
          // The backend refuses a turn without the 'assist' consent with an SSE error (HTTP 200).
          if (ev.event === 'error' && isConsentRequired(ev.data.code)) {
            router.push({ pathname: '/consent', params: { from: 'chat' } });
          }
          if (ev.event === 'user_message') stored.push(ev.data);
          if (ev.event === 'done' && ev.data.message) stored.push(ev.data.message);
          setLive((cur) => (cur ? applyStreamEvent(cur, ev) : cur));
        }, ctrl.signal);
        if (stored.length) qc.setQueryData<ChatMessage[]>(qk.messages(conversationId), (old) => mergeMessages(old, stored));
        await qc.invalidateQueries({ queryKey: qk.messages(conversationId) });
        // Cases may have been created or changed by the assistant.
        qc.invalidateQueries({ queryKey: ['cases'] });
        qc.invalidateQueries({ queryKey: ['conversations'] });
        setLive((cur) => (cur && !cur.error ? null : cur));
      } catch (e) {
        if (e instanceof Error && e.name === 'AbortError') return;
        if (isNetworkError(e) && onNetworkFail) {
          await onNetworkFail();
          setLive(null);
          return;
        }
        const msg = e instanceof ApiError ? e.code || e.message : 'error';
        const code = e instanceof ApiError ? e.code : null;
        if (isConsentRequired(e)) router.push({ pathname: '/consent', params: { from: 'chat' } });
        setLive((cur) => (cur ? { ...cur, error: msg, errorCode: code } : cur));
      }
    },
    [conversationId, qc],
  );

  const sendText = useCallback(
    async (text: string, key: string = randomUUID()) => {
      const trimmed = text.trim();
      if (!trimmed) return;
      if (!online) {
        await queueMessage(conversationId, trimmed, key);
        return;
      }
      await run(
        { userText: trimmed, modality: 'text', transcribing: false, text: '', tools: [], cards: [], done: false, error: null, retry: { text: trimmed, key } },
        (onEvent, signal) => sendMessageStream(conversationId, trimmed, key, onEvent, signal),
        async () => {
          await queueMessage(conversationId, trimmed, key);
        },
      );
    },
    [conversationId, online, run],
  );

  const sendVoice = useCallback(
    async (uri: string) => {
      const file = new File(uri);
      const key = randomUUID();
      await run(
        { userText: null, modality: 'voice_note', transcribing: true, text: '', tools: [], cards: [], done: false, error: null },
        (onEvent, signal) => sendVoiceNoteStream(conversationId, file as unknown as Blob, onEvent, signal, { idempotencyKey: key }),
      );
    },
    [conversationId, run],
  );

  const retry = useCallback(() => {
    if (live?.retry) sendText(live.retry.text, live.retry.key);
  }, [live, sendText]);

  const dismissError = useCallback(() => setLive(null), []);

  return {
    messages: messagesQ.data ?? [],
    messagesQ,
    live,
    queued: queued.map((q) => ({ id: q.id, text: (JSON.parse(q.payload) as MessagePayload).text })),
    sendText,
    sendVoice,
    retry,
    dismissError,
    busy: !!live && !live.done && !live.error,
  };
}
