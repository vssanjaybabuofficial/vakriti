// Assistant chat for a case: finds or creates the conversation, loads history, streams replies over SSE.
import { useCallback, useRef, useState } from "react";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { api } from "../../api/endpoints";
import type { ChatCard, ChatMessage, ToolEvent } from "../../api/types";
import { ApiError } from "../../api/http";
import { newIdempotencyKey } from "../../lib/format";
import { useStepUp } from "../../auth/StepUp";

export interface StreamingTurn {
  userText: string;
  text: string;
  tools: ToolEvent[];
  cards: ChatCard[];
  error: { code: string; message: string } | null;
  idempotencyKey: string;
  done: boolean;
}

export function upsertTool(tools: ToolEvent[], t: ToolEvent): ToolEvent[] {
  const i = tools.findIndex((x) => x.name === t.name);
  if (i < 0) return [...tools, t];
  const next = [...tools];
  next[i] = { ...next[i], ...t };
  return next;
}

export function mergeMessages(old: ChatMessage[], add: ChatMessage[]): ChatMessage[] {
  const bySeq = new Map(old.map((m) => [m.seq, m]));
  for (const m of add) bySeq.set(m.seq, m);
  return [...bySeq.values()].sort((a, b) => a.seq - b.seq);
}

export function useChat(caseId: string, clientId: string | undefined) {
  const qc = useQueryClient();
  const stepUp = useStepUp();
  const conversation = useQuery({
    queryKey: ["conversation", caseId],
    enabled: !!clientId,
    staleTime: Infinity,
    queryFn: async () => {
      const list = await api.conversations(clientId ?? "");
      return list.find((c) => c.case_id === caseId) ?? (await api.createConversation({ client_id: clientId, case_id: caseId }));
    },
  });
  const convId = conversation.data?.id;
  const messages = useQuery({
    queryKey: ["messages", convId],
    enabled: !!convId,
    queryFn: () => api.messages(convId ?? ""),
  });
  const [turn, setTurn] = useState<StreamingTurn | null>(null);
  const abort = useRef<AbortController | null>(null);

  const send = useCallback(
    async (text: string, retryKey?: string) => {
      if (!convId || !text.trim()) return;
      const key = retryKey ?? newIdempotencyKey();
      abort.current?.abort();
      const ctrl = new AbortController();
      abort.current = ctrl;
      setTurn({ userText: text, text: "", tools: [], cards: [], error: null, idempotencyKey: key, done: false });
      const finished: ChatMessage[] = [];
      try {
        await api.sendMessage(
          convId,
          { text, idempotency_key: key },
          (name, data) => {
            const d = (data ?? {}) as Record<string, unknown>;
            switch (name) {
              case "user_message":
                finished.push(d as unknown as ChatMessage);
                break;
              case "delta":
                setTurn((t) => (t ? { ...t, text: t.text + String(d.text ?? "") } : t));
                break;
              case "tool":
                setTurn((t) => (t ? { ...t, tools: upsertTool(t.tools, d as unknown as ToolEvent) } : t));
                break;
              case "card":
                setTurn((t) => (t ? { ...t, cards: [...t.cards, d as unknown as ChatCard] } : t));
                break;
              case "done":
                if (d.message) finished.push(d.message as ChatMessage);
                setTurn((t) => (t ? { ...t, done: true } : t));
                break;
              case "error":
                setTurn((t) => (t ? { ...t, error: { code: String(d.code ?? "error"), message: String(d.message ?? "") } } : t));
                break;
            }
          },
          ctrl.signal,
          stepUp,
        );
        if (finished.some((m) => m.role === "assistant")) {
          qc.setQueryData<ChatMessage[]>(["messages", convId], (old) => mergeMessages(old ?? [], finished));
          setTurn((t) => (t && !t.error ? null : t));
        } else {
          setTurn((t) => (t && !t.error ? { ...t, error: { code: "incomplete", message: "" } } : t));
        }
        void qc.invalidateQueries({ queryKey: ["case", caseId] });
        void qc.invalidateQueries({ queryKey: ["hitl"] });
      } catch (e) {
        if (ctrl.signal.aborted) return;
        const err = e instanceof ApiError ? { code: e.code, message: e.message } : { code: "network", message: "" };
        setTurn((t) => (t ? { ...t, error: err } : t));
      }
    },
    [convId, qc, caseId, stepUp],
  );

  const retry = useCallback(() => {
    if (turn) void send(turn.userText, turn.idempotencyKey);
  }, [turn, send]);
  const dismiss = useCallback(() => setTurn(null), []);

  return { conversation, messages, turn, send, retry, dismiss, ready: !!convId, clientId };
}
