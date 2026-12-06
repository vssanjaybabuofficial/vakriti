// Live case events over WS /ws/events/{case_id} (auth frame first). Folds events into panel state.
import { useEffect, useReducer } from "react";
import { useQueryClient } from "@tanstack/react-query";
import { openAuthSocket, parseEventFrame, WS_AUTH_FAILED, type CaseEventMessage } from "../../api/ws";
import type { CaseCard } from "../../api/types";

export interface TranscriptLine { speaker: "citizen" | "vakriti"; text: string; typed?: boolean }
export interface Step { name: string; status: string; reason?: string; attempt?: number; ts: number }
export interface LiveProposal { id: string; readback: string; state: string; seconds?: number }
export interface Correction { field: string; from: unknown; to: unknown }

export interface CaseEventsState {
  connection: "connecting" | "open" | "closed" | "unauthorized";
  lines: TranscriptLine[];
  steps: Step[];
  proposal: LiveProposal | null;
  undo: { proposalId: string; seconds: number; at: number } | null;
  notes: string[];
  whatsapp: { dir: "in" | "out"; body: string }[];
  corrections: Correction[];
  firstAudioMs: number | null;
  voiceState: string | null;
  bargeIn: number;
}

export const initialCaseEvents: CaseEventsState = {
  connection: "connecting", lines: [], steps: [], proposal: null, undo: null, notes: [], whatsapp: [], corrections: [],
  firstAudioMs: null, voiceState: null, bargeIn: 0,
};

type Action =
  | { type: "event"; msg: CaseEventMessage }
  | { type: "connection"; value: CaseEventsState["connection"] }
  | { type: "line"; line: TranscriptLine }
  | { type: "clearUndo" }
  | { type: "startUndo"; proposalId: string; seconds: number };

const str = (v: unknown) => (v === undefined || v === null ? "" : String(v));

export function caseEventsReducer(s: CaseEventsState, a: Action): CaseEventsState {
  switch (a.type) {
    case "connection":
      return { ...s, connection: a.value };
    case "line":
      return { ...s, lines: [...s.lines, a.line] };
    case "clearUndo":
      return { ...s, undo: null };
    case "startUndo":
      return { ...s, undo: { proposalId: a.proposalId, seconds: a.seconds, at: Date.now() } };
    case "event": {
      const { type, data } = a.msg;
      switch (type) {
        case "transcript":
          return { ...s, lines: [...s.lines, { speaker: data.speaker === "citizen" ? "citizen" : "vakriti", text: str(data.text) }] };
        case "tool_call": {
          const st: Step = { name: str(data.name), status: str(data.status), reason: data.reason ? str(data.reason) : undefined, attempt: typeof data.attempt === "number" ? data.attempt : undefined, ts: Date.now() };
          const i = s.steps.findIndex((x) => x.name === st.name);
          if (i < 0) return { ...s, steps: [...s.steps, st] };
          const steps = [...s.steps];
          steps[i] = { ...steps[i], ...st, reason: st.reason ?? steps[i].reason };
          return { ...s, steps };
        }
        case "readback":
          return { ...s, proposal: { id: str(data.id ?? data.proposal_id), readback: str(data.readback), state: str(data.state || "awaiting_confirmation") } };
        case "undo_window": {
          const id = str(data.id ?? data.proposal_id);
          const seconds = Number(data.seconds ?? 15);
          return {
            ...s,
            proposal: s.proposal && s.proposal.id === id ? { ...s.proposal, state: "undo_window", seconds } : { id, readback: str(data.readback), state: "undo_window", seconds },
            undo: { proposalId: id, seconds, at: Date.now() },
          };
        }
        case "proposal_state": {
          const id = str(data.id ?? data.proposal_id);
          const state = str(data.state);
          const proposal = s.proposal && s.proposal.id === id ? { ...s.proposal, state } : s.proposal;
          const undo = state !== "undo_window" && s.undo?.proposalId === id ? null : s.undo;
          return { ...s, proposal, undo };
        }
        case "correction":
          return { ...s, corrections: [...s.corrections, { field: str(data.field), from: data.from, to: data.to }] };
        case "whatsapp_out":
          return { ...s, whatsapp: [...s.whatsapp, { dir: "out", body: str(data.body) }] };
        case "whatsapp_in":
          return { ...s, whatsapp: [...s.whatsapp, { dir: "in", body: str(data.body) }] };
        case "agent_note":
          return { ...s, notes: [...s.notes.slice(-4), str(data.message)] };
        case "latency":
          return { ...s, firstAudioMs: Number(data.first_audio_ms) || null };
        case "voice_status":
          return { ...s, voiceState: str(data.state) };
        case "barge_in":
          return { ...s, bargeIn: s.bargeIn + 1 };
        default:
          return s;
      }
    }
  }
}

export function useCaseEvents(caseId: string) {
  const [state, dispatch] = useReducer(caseEventsReducer, initialCaseEvents);
  const qc = useQueryClient();

  useEffect(() => {
    if (!caseId) return;
    dispatch({ type: "connection", value: "connecting" });
    let retry: ReturnType<typeof setTimeout> | undefined;
    let sock: ReturnType<typeof openAuthSocket> | null = null;
    let stopped = false;
    let attempts = 0;

    const connect = () => {
      sock = openAuthSocket(`/ws/events/${encodeURIComponent(caseId)}`, {
        onOpen: () => {
          attempts = 0;
          dispatch({ type: "connection", value: "open" });
        },
        onMessage: (ev) => {
          const msg = parseEventFrame(ev.data);
          if (!msg) return;
          dispatch({ type: "event", msg });
          if (msg.type === "case_card") qc.setQueryData<CaseCard>(["case", caseId], (old) => ({ ...(old ?? {}), ...(msg.data as unknown as CaseCard) }));
          if (msg.type === "hitl_open" || msg.type === "hitl_resolved") void qc.invalidateQueries({ queryKey: ["hitl"] });
          if (msg.type === "proposal_state") void qc.invalidateQueries({ queryKey: ["case", caseId] });
          // The portal_draft job finishes after the chat turn: the backend publishes a `card` (draft_saved) on the
          // case topic and appends an assistant message with that card to the case's conversations.
          // Only events that happen outside a chat turn (useChat already refreshes after each turn), to stay well
          // under the backend's per-user rate limit.
          const draftJobEnded = msg.type === "tool_call" && msg.data.name === "save_portal_draft" && (msg.data.status === "done" || msg.data.status === "failed");
          if (msg.type === "card" || draftJobEnded) {
            void qc.invalidateQueries({ queryKey: ["case", caseId] });
            void qc.invalidateQueries({ queryKey: ["messages"] });
            void qc.invalidateQueries({ queryKey: ["timeline", caseId] });
          }
          if (msg.type === "notification") void qc.invalidateQueries({ queryKey: ["notifications"] });
        },
        onClose: (ev) => {
          if (stopped) return;
          if (ev.code === WS_AUTH_FAILED) {
            dispatch({ type: "connection", value: "unauthorized" });
            return;
          }
          dispatch({ type: "connection", value: "closed" });
          attempts++;
          retry = setTimeout(connect, Math.min(15_000, 1000 * 2 ** attempts));
        },
      });
    };
    connect();
    return () => {
      stopped = true;
      clearTimeout(retry);
      sock?.close();
    };
  }, [caseId, qc]);

  return { state, dispatch };
}
