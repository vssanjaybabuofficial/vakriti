import { useEffect, useId, useState, type FormEvent } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useTranslation } from "react-i18next";
import {
  Activity, CheckCircle2, ClipboardCheck, ExternalLink, FileText, FileUp, History, Link2, MessageCircle, PauseCircle,
  PlayCircle, ShieldCheck, Undo2, UserCheck, XCircle,
} from "lucide-react";
import { api } from "../../api/endpoints";
import { useAuth } from "../../auth/AuthContext";
import { ApiError } from "../../api/http";
import type { AuditEvent, CaseCard, Hitl, Proposal } from "../../api/types";
import { PORTAL_URL } from "../../config";
import { Badge, Button, Card, Dialog, Field, Mono, Notice, QueryView, Skeleton } from "../../components/ui";
import { describedBy, errorMessage, formatDateTime, formatValue, humanize, docRefType, reasonTexts, undoSecondsLeft } from "../../lib/format";
import { useSchemeLabels } from "../../lib/schemes";
import { RiskBadge, StatusBadge } from "../common/badges";
import { ApprovalCard, RuleChips } from "./ChatCards";
import { portalHref, useCaseCtx } from "./caseContext";
import type { CaseEventsState, LiveProposal } from "./useCaseEvents";

/* ---------- Case card ---------- */

export function CaseSummary({ c }: { c: CaseCard }) {
  const { t, i18n } = useTranslation();
  const { find, fieldLabel, docLabel } = useSchemeLabels();
  const scheme = find(c.scheme);
  const { linkPortal, linking } = useCaseCtx();
  const citizen = useAuth().me?.role === "citizen";
  const [proposal, setProposal] = useState<Proposal | null>(null);
  const propose = useMutation({ mutationFn: () => api.proposeDraft(c.id), onSuccess: setProposal });

  // Fields: scheme order first (labels from /api/schemes), then any extra facts.
  const keys = [...(scheme?.fields.map((f) => f.key) ?? []), ...Object.keys(c.facts ?? {}).filter((k) => !scheme?.fields.some((f) => f.key === k))];
  const verified = c.documents.filter((d) => d.status === "verified").length;
  // decision.missing_documents is a snapshot from the last eligibility check: drop documents verified since then.
  const verifiedTypes = new Set(c.documents.filter((d) => d.status === "verified").map((d) => d.doc_type));
  const stillMissing = (c.decision?.missing_documents ?? []).map(docRefType).filter((d) => d && !verifiedTypes.has(d));
  const href = portalHref(c.portal_draft?.portal_url, PORTAL_URL);
  // Only before an approval exists: in "readback" a proposal is already waiting, later the draft is being saved.
  const canPropose = !c.portal_draft && ["eligibility", "documents"].includes(c.status) && c.decision?.outcome === "eligible";
  const proposeErr = propose.error instanceof ApiError ? propose.error : null;

  return (
    <Card title={t("case.cardTitle")} icon={ClipboardCheck}>
      <dl className="kv">
        {keys.length === 0 && <><dt>{t("case.facts")}</dt><dd className="muted">{t("case.noFacts")}</dd></>}
        {keys.map((k) => (
          <div key={k} className="kv-row">
            <dt>{fieldLabel(c.scheme, k)}</dt>
            <dd className={c.facts?.[k] === undefined ? "muted" : undefined}>{formatValue(k, c.facts?.[k], i18n.language)}</dd>
          </div>
        ))}
      </dl>
      <div className="case-sec">
        <h3 className="sec-title">{t("case.eligibility")}</h3>
        {c.decision ? (
          <div className="stack-2">
            <StatusBadge status={c.decision.outcome} kind="outcome" />
            {c.decision.failed_rules.length > 0 ? <RuleChips ids={c.decision.failed_rules} failed /> : <RuleChips ids={c.decision.cited_rules} />}
            {stillMissing.length > 0 && (
              <p className="small">{t("cards.eligibility.missingDocs")}: {stillMissing.map((d) => docLabel(c.scheme, d)).join(", ")}</p>
            )}
          </div>
        ) : <p className="muted">{t("case.notChecked")}</p>}
      </div>
      <div className="case-sec">
        <h3 className="sec-title">{t("case.documents")}</h3>
        <p>{c.documents.length ? t("case.docsVerified", { n: verified, total: c.documents.length }) : <span className="muted">{t("case.noDocs")}</span>}</p>
      </div>
      {c.risk && !citizen && (
        <div className="case-sec">
          <h3 className="sec-title">{t("case.riskTitle")}</h3>
          <RiskBadge score={c.risk.score} reasons={c.risk.reasons} />
          {c.risk.reasons.length > 0 && <ul className="plain-list small">{reasonTexts(c.risk.reasons).map((r) => <li key={r}>{r}</li>)}</ul>}
        </div>
      )}
      <div className="case-sec">
        <h3 className="sec-title">{t("case.portalDraft")}</h3>
        {c.portal_draft ? (
          <div className="stack-2">
            <dl className="kv">
              <div className="kv-row"><dt>{t("case.draftRef")}</dt><dd><Mono>{c.portal_draft.draft_ref}</Mono></dd></div>
              <div className="kv-row"><dt>{t("case.portalStatus")}</dt><dd>{c.portal_draft.status ? t(`status.portal.${c.portal_draft.status}`, { defaultValue: humanize(c.portal_draft.status) }) : "—"}</dd></div>
              <div className="kv-row"><dt>{t("case.arn")}</dt><dd>{c.portal_draft.arn ? <Mono>{c.portal_draft.arn}</Mono> : <span className="muted">{t("case.arnPending")}</span>}</dd></div>
            </dl>
            {href && !c.portal_draft.arn && (
              <a className="btn btn-primary btn-md btn-block" href={href} target="_blank" rel="noopener noreferrer">
                <ExternalLink aria-hidden size={18} />
                <span>{t("cards.draft.open")}</span>
                <span className="sr-only"> {t("a11y.newTab")}</span>
              </a>
            )}
          </div>
        ) : (
          <div className="stack-2">
            <p className="muted">{t("case.noDraft")}</p>
            {canPropose && !proposal && (
              <Button icon={PlayCircle} loading={propose.isPending} onClick={() => propose.mutate()}>{t("case.prepareDraft")}</Button>
            )}
            {proposeErr && (
              <Notice tone="warning" title={t(`blocked.${proposeErr.code}`, { defaultValue: t("blocked.generic") })}
                action={/link/.test(proposeErr.code) ? <Button size="sm" icon={Link2} loading={linking} onClick={linkPortal}>{t("portalLink.link")}</Button> : undefined}>
                {proposeErr.message}
              </Notice>
            )}
            {propose.isError && !proposeErr && <Notice tone="danger">{errorMessage(propose.error, t("state.errorBody"))}</Notice>}
          </div>
        )}
      </div>
      {proposal && (
        <div className="case-sec">
          <ApprovalCard d={{ ...proposal, scheme: c.scheme ?? "" }} />
        </div>
      )}
    </Card>
  );
}

/* ---------- Hold ---------- */

export function HoldPanel({ c }: { c: CaseCard }) {
  const { t } = useTranslation();
  const citizen = useAuth().me?.role === "citizen";
  const qc = useQueryClient();
  const [open, setOpen] = useState(false);
  const [note, setNote] = useState("");
  const [err, setErr] = useState<string | null>(null);
  const clear = useMutation({
    mutationFn: () => api.clearHold(c.id, note.trim()),
    onSuccess: () => {
      setOpen(false);
      setNote("");
      void qc.invalidateQueries({ queryKey: ["case", c.id] });
      void qc.invalidateQueries({ queryKey: ["cases"] });
    },
  });
  if (c.status !== "on_hold_review") return null;
  function submit(e: FormEvent) {
    e.preventDefault();
    if (note.trim().length < 10) {
      setErr(t("hold.noteTooShort"));
      return;
    }
    setErr(null);
    clear.mutate();
  }
  return (
    <section className="hold-panel" id="hold-panel" aria-labelledby="hold-title">
      <div className="hold-head">
        <PauseCircle aria-hidden size={22} />
        <h2 id="hold-title" className="card-title">{t("hold.title")}</h2>
      </div>
      <p>{citizen ? t("hold.citizenBody") : t("hold.body")}</p>
      {!citizen && (c.hold_reason || c.risk?.reasons.length) && (
        <ul className="plain-list">
          {c.hold_reason && <li>{c.hold_reason}</li>}
          {reasonTexts(c.risk?.reasons, c.hold_reason).map((r) => <li key={r}>{r}</li>)}
        </ul>
      )}
      {!citizen && <Button variant="primary" icon={UserCheck} onClick={() => setOpen(true)}>{t("hold.clear")}</Button>}
      <Dialog open={open} onClose={() => setOpen(false)} title={t("hold.clearTitle")}>
        <form onSubmit={submit} className="stack-4" noValidate>
          <p>{t("hold.clearBody")}</p>
          <Field htmlFor="hold-note" label={t("hold.note")} hint={t("hold.noteHint")} error={err}>
            <textarea id="hold-note" className="input" rows={4} value={note} onChange={(e) => setNote(e.target.value)} autoFocus
              aria-invalid={!!err} aria-describedby={describedBy("hold-note", true, err)} />
          </Field>
          {clear.isError && <Notice tone="danger">{errorMessage(clear.error, t("hold.failed"))}</Notice>}
          <div className="row-end">
            <Button variant="ghost" onClick={() => setOpen(false)}>{t("action.cancel")}</Button>
            <Button type="submit" variant="primary" icon={ShieldCheck} loading={clear.isPending}>{t("hold.confirm")}</Button>
          </div>
        </form>
      </Dialog>
    </section>
  );
}

/* ---------- Read-back (voice) and undo window ---------- */

export function ReadbackPanel({ proposal }: { proposal: LiveProposal | null }) {
  const { t } = useTranslation();
  const { startUndo, caseId } = useCaseCtx();
  const qc = useQueryClient();
  const confirm = useMutation({
    mutationFn: (id: string) => api.confirmProposal(id),
    onSuccess: (r, id) => {
      const left = undoSecondsLeft(r);
      if (left > 0) startUndo(id, left);
      void qc.invalidateQueries({ queryKey: ["case", caseId] });
    },
  });
  if (!proposal || proposal.state === "superseded" || proposal.state === "committed" || proposal.state === "undone") return null;
  return (
    <section className="readback" aria-labelledby="rb-title">
      <p className="label" id="rb-title">{t("readback.title")} · {t(`readback.state.${proposal.state}`, { defaultValue: humanize(proposal.state) })}</p>
      <blockquote className="quote">{proposal.readback}</blockquote>
      {proposal.state === "awaiting_confirmation" && (
        <>
          <p className="small muted">{t("readback.hint")}</p>
          <Button variant="primary" icon={CheckCircle2} loading={confirm.isPending} onClick={() => confirm.mutate(proposal.id)}>{t("readback.agreed")}</Button>
          {confirm.isError && <Notice tone="danger">{errorMessage(confirm.error, t("cards.approval.failed"))}</Notice>}
        </>
      )}
    </section>
  );
}

export function UndoBar({ undo, onEnd }: { undo: CaseEventsState["undo"]; onEnd: () => void }) {
  const { t } = useTranslation();
  const { caseId } = useCaseCtx();
  const qc = useQueryClient();
  const [now, setNow] = useState(() => Date.now());
  const doUndo = useMutation({
    mutationFn: (id: string) => api.undoProposal(id),
    onSuccess: () => {
      onEnd();
      void qc.invalidateQueries({ queryKey: ["case", caseId] });
    },
  });
  useEffect(() => {
    if (!undo) return;
    const id = setInterval(() => setNow(Date.now()), 250);
    return () => clearInterval(id);
  }, [undo]);
  const left = undo ? Math.max(0, undo.seconds - (now - undo.at) / 1000) : 0;
  useEffect(() => {
    if (undo && left <= 0) {
      onEnd();
      void qc.invalidateQueries({ queryKey: ["case", caseId] });
    }
  }, [undo, left, onEnd, qc, caseId]);
  if (!undo || left <= 0) return null;
  const secs = Math.ceil(left);
  return (
    <div className="undo-bar" role="region" aria-label={t("undo.label")}>
      <div className="undo-text">
        <p className="undo-title">{t("undo.title")}</p>
        <p className="small" aria-live="off">{t("undo.seconds", { count: secs })}</p>
      </div>
      <Button icon={Undo2} loading={doUndo.isPending} onClick={() => doUndo.mutate(undo.proposalId)}>{t("undo.undo")}</Button>
      <span className="undo-track" aria-hidden><span style={{ transform: `scaleX(${left / undo.seconds})` }} /></span>
      {doUndo.isError && <p className="field-error">{errorMessage(doUndo.error, t("undo.failed"))}</p>}
    </div>
  );
}

/* ---------- Human checkpoints ---------- */

export function HitlPanel({ caseId }: { caseId: string }) {
  const { t } = useTranslation();
  const hitl = useQuery({ queryKey: ["hitl", caseId], queryFn: () => api.hitl(caseId), refetchInterval: 30_000 });
  const count = hitl.data?.length ?? 0;
  return (
    <Card title={<>{t("hitl.title")}{count ? <span className="count-pill">{count}</span> : null}</>} icon={UserCheck} id="checkpoints">
      <QueryView query={hitl} skeleton={<Skeleton lines={1} />} isEmpty={(d) => d.length === 0}
        empty={<p className="muted">{t("hitl.empty")}</p>}>
        {(list) => <div className="stack-4">{list.map((h) => <HitlCard key={h.id} h={h} />)}</div>}
      </QueryView>
    </Card>
  );
}

function HitlCard({ h }: { h: Hitl }) {
  const { t } = useTranslation();
  const qc = useQueryClient();
  const uid = useId();
  const options = (h.context.options as string[] | undefined) ?? [];
  const [value, setValue] = useState(h.kind === "affidavit" || h.kind === "escalation" ? String(h.context.draft ?? "") : "");
  const [choice, setChoice] = useState(options[0] ?? "");
  const resolve = useMutation({
    mutationFn: (resolution: unknown) => api.resolveHitl(h.id, resolution),
    onSuccess: () => void qc.invalidateQueries({ queryKey: ["hitl"] }),
  });
  const kindLabel = t(`hitl.kind.${h.kind}`, { defaultValue: humanize(h.kind) });
  return (
    <div className="hitl">
      <p className="label">{kindLabel}</p>
      <p>{h.prompt}</p>
      {h.kind === "field_entry" && (
        <form className="row" onSubmit={(e) => { e.preventDefault(); if (value.trim()) resolve.mutate({ value: value.trim() }); }}>
          <label htmlFor={`${uid}-v`} className="sr-only">{t("hitl.value")}</label>
          <input id={`${uid}-v`} className="input" placeholder={h.context.heard ? t("hitl.heard", { heard: String(h.context.heard) }) : ""} value={value} onChange={(e) => setValue(e.target.value)} />
          <Button type="submit" variant="primary" loading={resolve.isPending} disabled={!value.trim()}>{t("action.save")}</Button>
        </form>
      )}
      {h.kind === "scheme_choice" && (
        <div className="row">
          <label htmlFor={`${uid}-s`} className="sr-only">{t("client.scheme")}</label>
          <select id={`${uid}-s`} className="input" value={choice} onChange={(e) => setChoice(e.target.value)}>
            {options.map((o) => <option key={o}>{o}</option>)}
          </select>
          <Button variant="primary" loading={resolve.isPending} onClick={() => resolve.mutate({ scheme: choice })}>{t("hitl.choose")}</Button>
        </div>
      )}
      {h.kind !== "field_entry" && h.kind !== "scheme_choice" && (
        <>
          {h.context.draft != null && (
            <>
              <label htmlFor={`${uid}-d`} className="sr-only">{t("hitl.draftText")}</label>
              <textarea id={`${uid}-d`} className="input" rows={5} value={value} onChange={(e) => setValue(e.target.value)} />
            </>
          )}
          <div className="row">
            <Button variant="primary" icon={CheckCircle2} loading={resolve.isPending && (resolve.variables as { approved?: boolean })?.approved}
              onClick={() => resolve.mutate({ approved: true, text: value || undefined })}>{t("hitl.approve")}</Button>
            <Button icon={XCircle} onClick={() => resolve.mutate({ approved: false })}>{t("hitl.reject")}</Button>
          </div>
        </>
      )}
      {resolve.isError && <Notice tone="danger">{errorMessage(resolve.error, t("state.errorBody"))}</Notice>}
    </div>
  );
}

/* ---------- Documents ---------- */

export function DocumentsPanel({ c }: { c: CaseCard }) {
  const { t } = useTranslation();
  const qc = useQueryClient();
  const { find, schemes, docLabel } = useSchemeLabels();
  const types = find(c.scheme)?.documents ?? [...new Map(schemes.flatMap((s) => s.documents).map((d) => [d.type, d])).values()];
  const [docType, setDocType] = useState("");
  const [file, setFile] = useState<File | null>(null);
  const [inputKey, setInputKey] = useState(0);
  const upload = useMutation({
    mutationFn: () => api.uploadDocument(c.id, file as File, docType || undefined),
    onSuccess: () => {
      setFile(null);
      setInputKey((k) => k + 1);
      void qc.invalidateQueries({ queryKey: ["case", c.id] });
    },
  });
  const have = new Set(c.documents.map((d) => d.doc_type));
  // Without a scheme we cannot know what is required, so list nothing as missing.
  const missing = c.scheme ? types.filter((d) => d.required && !have.has(d.type)) : [];

  return (
    <Card title={t("docs.title")} icon={FileText}>
      {c.documents.length === 0 ? (
        <p className="muted">{t("docs.empty")}</p>
      ) : (
        <ul className="list list-compact">
          {c.documents.map((d) => (
            <li key={d.id} className="list-row static">
              <span className="list-main">
                <span className="list-title">{docLabel(c.scheme, d.doc_type)}</span>
                {d.holder_name && <span className="list-meta">{t("doc.holder", { name: d.holder_name })}</span>}
                {d.issues && d.issues.length > 0 && <span className="list-note">{d.issues.join("; ")}</span>}
              </span>
              <span className="list-side"><StatusBadge status={d.status} kind="doc" /></span>
            </li>
          ))}
        </ul>
      )}
      {missing.length > 0 && (
        <p className="small warn-text">{t("docs.stillNeeded")}: {missing.map((d) => docLabel(c.scheme, d.type)).join(", ")}</p>
      )}
      <form className="upload" onSubmit={(e) => { e.preventDefault(); if (file) upload.mutate(); }}>
        <Field htmlFor="doc-type" label={t("docs.type")}>
          <select id="doc-type" className="input" value={docType} onChange={(e) => setDocType(e.target.value)}>
            <option value="">{t("docs.autoDetect")}</option>
            {types.map((d) => <option key={d.type} value={d.type}>{docLabel(c.scheme, d.type)}{have.has(d.type) ? ` (${t("docs.replace")})` : ""}</option>)}
          </select>
        </Field>
        <Field htmlFor="doc-file" label={t("docs.file")} hint={t("docs.fileHint")}>
          <input key={inputKey} id="doc-file" className="input input-file" type="file" accept="image/jpeg,image/png,application/pdf"
            onChange={(e) => setFile(e.target.files?.[0] ?? null)} aria-describedby="doc-file-hint" />
        </Field>
        {upload.isError && <Notice tone="danger">{errorMessage(upload.error, t("docs.failed"))}</Notice>}
        {upload.isSuccess && upload.data && (
          <Notice tone={upload.data.status === "verified" ? "success" : "warning"}>
            {t("docs.result", { type: docLabel(c.scheme, upload.data.doc_type), status: t(`status.doc.${upload.data.status}`, { defaultValue: upload.data.status }) })}
            {upload.data.issues?.length ? ` ${upload.data.issues.join("; ")}` : ""}
          </Notice>
        )}
        <Button type="submit" icon={FileUp} disabled={!file} loading={upload.isPending}>{t("docs.upload")}</Button>
      </form>
    </Card>
  );
}

/* ---------- Agent timeline ---------- */

const STEP_TONE: Record<string, string> = { done: "ok", running: "run", retry: "warn", human: "human", escalated: "bad", failed: "bad" };

export function TimelinePanel({ caseId, events }: { caseId: string; events: CaseEventsState }) {
  const { t, i18n } = useTranslation();
  const history = useQuery({ queryKey: ["timeline", caseId], queryFn: () => api.caseTimeline(caseId) });
  const past: AuditEvent[] = history.data?.events ?? [];
  return (
    <Card title={t("timeline.title")} icon={Activity}
      actions={<Badge tone={events.connection === "open" ? "success" : events.connection === "unauthorized" ? "danger" : "neutral"} icon={null}>{t(`timeline.conn.${events.connection}`)}</Badge>}>
      {events.steps.length === 0 && events.notes.length === 0 ? (
        <p className="muted">{t("timeline.waiting")}</p>
      ) : (
        <ol className="timeline">
          {events.steps.map((s) => (
            <li key={s.name}>
              <span className={`tl-dot ${STEP_TONE[s.status] ?? "run"}`} aria-hidden />
              <div>
                <p className="tl-name">{t(`tools.${s.name}`, { defaultValue: humanize(s.name) })}</p>
                <p className="tl-status small">
                  {t(`toolStatus.${s.status}`, { defaultValue: s.status })}
                  {s.attempt && s.attempt > 1 ? ` · ${t("timeline.attempt", { n: s.attempt })}` : ""}
                  {s.reason ? ` · ${s.reason}` : ""}
                </p>
              </div>
            </li>
          ))}
        </ol>
      )}
      {events.notes.length > 0 && (
        <ul className="notes" aria-label={t("timeline.notes")}>
          {events.notes.map((n, i) => <li key={i}>{n}</li>)}
        </ul>
      )}
      {events.whatsapp.length > 0 && (
        <div className="case-sec">
          <h3 className="sec-title"><MessageCircle aria-hidden size={16} /> {t("timeline.whatsapp")}</h3>
          <ul className="wa">{events.whatsapp.map((m, i) => <li key={i} className={m.dir}>{m.body}</li>)}</ul>
        </div>
      )}
      <details className="case-sec history">
        <summary><History aria-hidden size={16} /> {t("timeline.history")}</summary>
        <QueryView query={history} skeleton={<Skeleton lines={2} />} isEmpty={() => past.length === 0} empty={<p className="muted">{t("timeline.noHistory")}</p>}>
          {() => (
            <ol className="audit-mini">
              {past.map((e, i) => (
                <li key={e.seq ?? i}>
                  <time dateTime={e.ts}>{formatDateTime(e.ts, i18n.language)}</time>
                  <span>{t(`audit.action.${e.action}`, { defaultValue: e.action })}</span>
                  {e.actor && <span className="muted small">{e.actor}</span>}
                </li>
              ))}
            </ol>
          )}
        </QueryView>
      </details>
    </Card>
  );
}

