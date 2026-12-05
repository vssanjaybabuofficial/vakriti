import { useCallback, useEffect, useRef, useState } from "react";
import { api, eventsSocket, voiceSocket, type Json } from "./api";
import { Player, startMic, type MicHandle } from "./audio";

type Line = { speaker: "citizen" | "vakriti"; text: string };
type Step = { name: string; status: string; reason?: string; attempt?: number; ts: number };
type Hitl = { id: string; kind: string; prompt: string; context: Json };
type Proposal = { id: string; readback: string; state: string; changes: Json; seconds?: number };
type Doc = { status: string; holder_name?: string; issues?: string[]; source?: string };
type Card = {
  id: string; status: string; scheme?: string; language?: string; arn?: string; portal_status?: string;
  facts: Json; documents: Record<string, Doc>;
  decision?: { outcome: string; cited_rules: string[]; failed_rules: { id: string; text: string }[]; missing_documents: string[] };
};
type Metrics = {
  cases_submitted: number; steps_automated_pct: number | null; human_checkpoints: number;
  latency: Record<string, { p50: number; p95: number; n: number }>;
};

const FACT_LABELS: [string, string][] = [
  ["beneficiary_name", "Beneficiary"], ["scheme", "Scheme"], ["hospital", "Hospital"], ["package", "Package"],
  ["claim_amount", "Claim"], ["ration_card_number", "Ration card"], ["annual_family_income", "Income"],
];
const STATUS_CLASS: Record<string, string> = { done: "ok", running: "run", retry: "warn", human: "human", escalated: "bad" };
const inr = (v: unknown) => (typeof v === "number" ? `₹${v.toLocaleString("en-IN")}` : String(v ?? "—"));

export default function App() {
  const [card, setCard] = useState<Card | null>(null);
  const [lines, setLines] = useState<Line[]>([]);
  const [steps, setSteps] = useState<Step[]>([]);
  const [hitl, setHitl] = useState<Hitl[]>([]);
  const [proposal, setProposal] = useState<Proposal | null>(null);
  const [undoLeft, setUndoLeft] = useState(0);
  const [corrections, setCorrections] = useState<{ field: string; from: unknown; to: unknown }[]>([]);
  const [wa, setWa] = useState<{ dir: "in" | "out"; body: string }[]>([]);
  const [notes, setNotes] = useState<string[]>([]);
  const [firstAudio, setFirstAudio] = useState<number | null>(null);
  const [live, setLive] = useState<"off" | "connecting" | "live" | "reconnecting">("off");
  const [noise, setNoise] = useState({ rms: 0, floor: 0 });
  const [metrics, setMetrics] = useState<Metrics | null>(null);
  const [textInput, setTextInput] = useState("");
  const voice = useRef<WebSocket | null>(null);
  const mic = useRef<MicHandle | null>(null);
  const player = useRef<Player | null>(null);

  const stopVoice = useCallback(() => {
    mic.current?.stop(); mic.current = null;
    voice.current?.close(); voice.current = null;
    player.current?.flush();
    setLive("off");
  }, []);

  const newCase = useCallback(async () => {
    stopVoice();
    const c = await api<Card>("/api/cases", { method: "POST" });
    setCard(c); setLines([]); setSteps([]); setHitl([]); setProposal(null);
    setCorrections([]); setWa([]); setNotes([]); setFirstAudio(null);
  }, [stopVoice]);

  // One case per page load (StrictMode runs mount effects twice in development).
  const started = useRef(false);
  useEffect(() => {
    if (started.current) return;
    started.current = true;
    void newCase();
  }, [newCase]);

  // Case event stream -> console state
  useEffect(() => {
    if (!card?.id) return;
    const ws = eventsSocket(card.id);
    ws.onmessage = (e) => {
      const { type, data } = JSON.parse(e.data) as { type: string; data: Json };
      switch (type) {
        case "transcript": setLines((l) => [...l, data as unknown as Line]); break;
        case "tool_call":
          setSteps((s) => {
            const st = { ...(data as unknown as Step), ts: Date.now() };
            const i = s.findIndex((x) => x.name === st.name);
            if (i < 0) return [...s, st];
            const copy = [...s];
            copy[i] = { ...copy[i], ...st, reason: st.reason ?? copy[i].reason };
            return copy;
          });
          break;
        case "case_card": setCard(data as unknown as Card); break;
        case "hitl_open": setHitl((h) => (h.some((x) => x.id === data.id) ? h : [...h, data as unknown as Hitl])); break;
        case "hitl_resolved": setHitl((h) => h.filter((x) => x.id !== data.id)); break;
        case "readback": setProposal(data as unknown as Proposal); break;
        case "undo_window": setProposal(data as unknown as Proposal); setUndoLeft(Number(data.seconds ?? 15)); break;
        case "proposal_state": setProposal((p) => (p && p.id === data.id ? { ...p, state: String(data.state) } : p)); break;
        case "correction": setCorrections((c) => [...c, data as { field: string; from: unknown; to: unknown }]); break;
        case "whatsapp_out": setWa((w) => [...w, { dir: "out", body: String(data.body) }]); break;
        case "whatsapp_in": setWa((w) => [...w, { dir: "in", body: String(data.body) }]); break;
        case "agent_note": setNotes((n) => [...n.slice(-4), String(data.message)]); break;
        case "latency": setFirstAudio(Number(data.first_audio_ms)); break;
        case "voice_status": setLive(data.state as "live" | "reconnecting"); break;
        case "barge_in": player.current?.flush(); break;
      }
    };
    return () => ws.close();
  }, [card?.id]);

  useEffect(() => {
    const t = setInterval(() => { api<Metrics>("/api/metrics").then(setMetrics).catch(() => {}); }, 4000);
    return () => clearInterval(t);
  }, []);

  useEffect(() => {
    if (undoLeft <= 0) return;
    const t = setTimeout(() => setUndoLeft((s) => Math.max(0, s - 1)), 1000);
    return () => clearTimeout(t);
  }, [undoLeft]);

  async function startVoice() {
    if (!card) return;
    setLive("connecting");
    player.current ??= new Player();
    const ws = voiceSocket(card.id);
    voice.current = ws;
    ws.onmessage = (e) => {
      if (e.data instanceof ArrayBuffer) { player.current?.play(e.data); return; }
      const msg = JSON.parse(e.data);
      if (msg.type === "interrupted") player.current?.flush();
      if (msg.type === "latency") setFirstAudio(msg.first_audio_ms);
    };
    ws.onclose = () => { setLive("off"); mic.current?.stop(); mic.current = null; };
    ws.onopen = async () => {
      mic.current = await startMic(
        (pcm) => ws.readyState === WebSocket.OPEN && ws.send(pcm),
        (speech) => ws.readyState === WebSocket.OPEN && ws.send(JSON.stringify({ type: "vad", speech })),
        (rms, floor) => setNoise({ rms, floor }),
      );
    };
  }

  async function sendText() {
    const text = textInput.trim();
    if (!text || !card) return;
    setTextInput("");
    if (voice.current?.readyState === WebSocket.OPEN) {  // live session: the voice agent hears it
      voice.current.send(JSON.stringify({ type: "text", text }));
      setLines((l) => [...l, { speaker: "citizen", text: `⌨ ${text}` }]);
      return;
    }
    // No voice session (no mic, or Live unavailable): add the line, then extract as the voice agent would.
    // The transcript line and the updated case card arrive over the events socket.
    try {
      await api(`/api/cases/${card.id}/transcript`, { method: "POST", json: { speaker: "citizen", text } });
      const r = await api<{ instruction?: string; error?: string }>(`/api/cases/${card.id}/tool`,
        { method: "POST", json: { name: "extract_case_entities", args: {} } });
      const note = r.error ? `${r.error}: ${r.instruction ?? ""}` : r.instruction;
      if (note) setNotes((n) => [...n.slice(-4), note]);
    } catch (err) {
      setNotes((n) => [...n.slice(-4), `Could not send: ${String(err)}`]);
    }
  }

  async function resolve(h: Hitl, body: Json) {
    await api(`/api/hitl/${h.id}`, { method: "POST", json: body });
    setHitl((x) => x.filter((y) => y.id !== h.id));
  }

  async function upload(file: File, docType: string, viaWhatsApp: boolean) {
    if (!card) return;
    const fd = new FormData();
    fd.append("file", file);
    if (docType) fd.append("doc_type", docType);
    await fetch(`${import.meta.env.VITE_API ?? ""}/api/cases/${card.id}/${viaWhatsApp ? "whatsapp-sim" : "documents"}`,
      { method: "POST", body: fd });
  }

  const noiseLabel = noise.floor > 0.05 ? "high" : noise.floor > 0.02 ? "medium" : "low";
  const docs = Object.entries(card?.documents ?? {});
  const verified = docs.filter(([, d]) => d.status === "verified").length;
  const fa = metrics?.latency["voice.first_audio"];

  return (
    <div className="app">
      <header>
        <span className="dots"><i /><i /><i /></span>
        <b>Vakriti Operator Console</b>
        <span>· Case #{card?.id ?? "…"}</span>
        <span className={`pill ${live}`}>{live === "live" ? "● LIVE" : live.toUpperCase()}</span>
        <span>· {card?.language ?? "—"}</span>
        <span>· noise: {noiseLabel}</span>
        <span className="meter"><span style={{ width: `${Math.min(100, noise.rms * 600)}%` }} /></span>
        <span className="spacer" />
        <span className="latency">
          {firstAudio != null ? `Latency ${(firstAudio / 1000).toFixed(2)} s to first audio` : "Latency —"}
        </span>
      </header>

      <div className="controls">
        {live === "off"
          ? <button className="primary" onClick={startVoice}>🎙 Start conversation</button>
          : <button onClick={stopVoice}>■ End</button>}
        <button onClick={newCase}>New case</button>
        <input placeholder="Type for the citizen (fallback)…" value={textInput}
          onChange={(e) => setTextInput(e.target.value)} onKeyDown={(e) => { if (e.key === "Enter") void sendText(); }} />
        <button onClick={() => api("/api/tracking/skip?days=7", { method: "POST" })}>⏩ Skip ahead 7 days</button>
      </div>

      <main>
        <section className="panel">
          <h3>Live transcript</h3>
          <div className="transcript">
            {lines.map((l, i) => (
              <div key={i} className={`bubble ${l.speaker}`}>
                <small>{l.speaker === "citizen" ? "Citizen" : "Vakriti"}</small>
                <p>{l.text}</p>
              </div>
            ))}
          </div>
          {corrections.map((c, i) => (
            <div key={i} className="correction">Correction: <s>{String(c.from)}</s> → <b>{String(c.to)}</b></div>
          ))}
          {notes.length > 0 && <div className="notes">{notes.map((n, i) => <div key={i}>ⓘ {n}</div>)}</div>}
        </section>

        <section className="panel">
          <h3>Agent action timeline</h3>
          <ul className="timeline">
            {steps.map((s) => (
              <li key={s.name}>
                <span className={`dot ${STATUS_CLASS[s.status] ?? "run"}`} />
                <div>
                  <code>{s.name}</code>
                  <small className={STATUS_CLASS[s.status] ?? "run"}>
                    {s.status}{s.attempt && s.attempt > 1 ? ` · attempt ${s.attempt}` : ""}{s.reason ? ` · ${s.reason}` : ""}
                  </small>
                </div>
              </li>
            ))}
          </ul>
          {wa.length > 0 && (
            <>
              <h3>WhatsApp</h3>
              <div className="wa">{wa.map((m, i) => <div key={i} className={m.dir}>{m.body}</div>)}</div>
            </>
          )}
        </section>

        <section className="panel">
          <h3>Case card</h3>
          <dl className="card">
            {FACT_LABELS.map(([k, label]) => (
              <div key={k}>
                <dt>{label}</dt>
                <dd>{k.includes("amount") || k.includes("income") ? inr(card?.facts[k]) : String(card?.facts[k] ?? "—")}</dd>
              </div>
            ))}
            <div>
              <dt>Eligibility</dt>
              <dd>{card?.decision
                ? `${card.decision.outcome} · ${card.decision.failed_rules.map((r) => r.id).join(", ") || card.decision.cited_rules.slice(0, 3).join(", ")}`
                : "—"}</dd>
            </div>
            <div><dt>Documents</dt><dd>{docs.length ? `${verified} of ${docs.length} verified` : "—"}</dd></div>
            <div><dt>ARN</dt><dd className="arn">{card?.arn ?? (card?.status === "awaiting_otp" ? "pending OTP" : "—")}</dd></div>
            <div><dt>Portal status</dt><dd>{card?.portal_status ?? "—"}</dd></div>
          </dl>

          <DocUpload onUpload={upload} docs={docs} />

          {proposal && proposal.state !== "superseded" && (
            <div className="readback">
              <small>Read-back · {proposal.state.replace("_", " ")}</small>
              <p>{proposal.readback}</p>
              {proposal.state === "awaiting_confirmation" && (
                <div className="row">
                  <button className="primary"
                    onClick={() => api(`/api/proposals/${proposal.id}/confirm`, { method: "POST", json: { confirmed: true } })}>
                    Citizen said "Sari"
                  </button>
                </div>
              )}
              {proposal.state === "undo_window" && (
                <div className="row">
                  <button className="danger" onClick={() => api(`/api/proposals/${proposal.id}/undo`, { method: "POST" })}>
                    Undo ({undoLeft} s)
                  </button>
                  <button onClick={() => api(`/api/proposals/${proposal.id}/commit`, { method: "POST" })}>File now</button>
                </div>
              )}
            </div>
          )}

          {hitl.map((h) => <HitlCard key={h.id} h={h} onResolve={resolve} />)}
        </section>
      </main>

      <footer>
        <Kpi n={metrics?.cases_submitted ?? 0} label="cases filed" />
        <Kpi n={metrics?.steps_automated_pct != null ? `${metrics.steps_automated_pct}%` : "—"} label="steps automated" />
        <Kpi n={metrics?.human_checkpoints ?? 0} label="human checkpoints" />
        <Kpi n={fa ? `${Math.round(fa.p50)} / ${Math.round(fa.p95)} ms` : "—"} label="first audio p50 / p95" />
      </footer>
    </div>
  );
}

function Kpi({ n, label }: { n: number | string; label: string }) {
  return <div className="kpi"><b>{n}</b><span>{label}</span></div>;
}

function DocUpload({ onUpload, docs }: { onUpload: (f: File, t: string, wa: boolean) => void; docs: [string, Doc][] }) {
  const [type, setType] = useState("ration_card");
  return (
    <div className="docs">
      <div className="row">
        <select value={type} onChange={(e) => setType(e.target.value)}>
          {["ration_card", "aadhaar", "hospital_estimate", "income_certificate", "ayushman_card"].map((t) => (
            <option key={t}>{t}</option>
          ))}
        </select>
        <label className="btn">📷 Counter
          <input type="file" accept="image/*" capture="environment" hidden
            onChange={(e) => e.target.files?.[0] && onUpload(e.target.files[0], type, false)} />
        </label>
        <label className="btn">💬 WhatsApp
          <input type="file" accept="image/*" hidden
            onChange={(e) => e.target.files?.[0] && onUpload(e.target.files[0], "", true)} />
        </label>
      </div>
      {docs.map(([k, d]) => (
        <div key={k} className={`doc ${d.status}`}>
          {d.status === "verified" ? "✓" : "⚠"} {k.replace(/_/g, " ")} {d.holder_name ? `· ${d.holder_name}` : ""}
          {d.issues?.length ? <small> · {d.issues.join("; ")}</small> : null}
        </div>
      ))}
    </div>
  );
}

function HitlCard({ h, onResolve }: { h: Hitl; onResolve: (h: Hitl, body: Json) => void }) {
  const [value, setValue] = useState(h.kind === "affidavit" || h.kind === "escalation" ? String(h.context.draft ?? "") : "");
  const options = (h.context.options as string[] | undefined) ?? [];
  const [choice, setChoice] = useState(options[0] ?? "");
  return (
    <div className="hitl">
      <small>Human checkpoint · {h.kind.replace("_", " ")}</small>
      <p>{h.prompt}</p>
      {h.kind === "otp" && (
        <div className="row">
          <input autoFocus inputMode="numeric" maxLength={6} placeholder="6-digit OTP" value={value}
            onChange={(e) => setValue(e.target.value)} />
          <button className="danger" onClick={() => onResolve(h, { otp: value })}>Submit OTP</button>
        </div>
      )}
      {h.kind === "field_entry" && (
        <div className="row">
          <input autoFocus placeholder={`heard: ${String(h.context.heard ?? "?")}`} value={value}
            onChange={(e) => setValue(e.target.value)} />
          <button className="danger" onClick={() => onResolve(h, { value })}>Save</button>
        </div>
      )}
      {(h.kind === "affidavit" || h.kind === "escalation") && (
        <>
          {h.context.draft != null && <textarea rows={6} value={value} onChange={(e) => setValue(e.target.value)} />}
          <div className="row">
            <button className="danger" onClick={() => onResolve(h, { approved: true, text: value })}>
              {h.kind === "affidavit" ? "Approve affidavit" : "Approve & send"}
            </button>
            <button onClick={() => onResolve(h, { approved: false })}>Reject</button>
          </div>
        </>
      )}
      {h.kind === "scheme_choice" && (
        <div className="row">
          <select value={choice} onChange={(e) => setChoice(e.target.value)}>
            {options.map((o) => <option key={o}>{o}</option>)}
          </select>
          <button className="danger" onClick={() => onResolve(h, { scheme: choice })}>Choose</button>
        </div>
      )}
    </div>
  );
}
