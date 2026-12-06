import { useState, type FormEvent } from "react";
import { Link } from "react-router-dom";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useTranslation } from "react-i18next";
import { Ban, CheckCircle2, Eye, Flag as FlagIcon, PauseCircle, ShieldAlert } from "lucide-react";
import { api } from "../../api/endpoints";
import type { Flag, FlagAction } from "../../api/types";
import { Badge, Button, Card, Dialog, EmptyState, Field, Notice, PageHeader, QueryView, Skeleton } from "../../components/ui";
import { describedBy, errorMessage, formatDateTime, riskTone, scoreOf } from "../../lib/format";

type Action = FlagAction;
const STATUSES = ["open", "resolved", "dismissed"] as const;

export default function FlagsPage() {
  const { t } = useTranslation();
  const [status, setStatus] = useState("open");
  const flags = useQuery({ queryKey: ["flags", status], queryFn: () => api.flags(status) });
  return (
    <div className="page page-wide">
      <PageHeader title={t("flags.title")} description={t("flags.subtitle")} />
      <Notice tone="info">{t("flags.fairness")}</Notice>
      <div className="segmented" role="radiogroup" aria-label={t("flags.show")}>
        {STATUSES.map((s) => (
          <label key={s} className={`seg${status === s ? " on" : ""}`}>
            <input type="radio" name="flag-status" value={s} checked={status === s} onChange={() => setStatus(s)} />
            <span>{t(`flags.status.${s}`)}</span>
          </label>
        ))}
      </div>
      <QueryView query={flags} skeleton={<Skeleton lines={3} variant="cards" />} isEmpty={(d) => d.length === 0}
        empty={<Card><EmptyState icon={CheckCircle2} title={status === "open" ? t("flags.empty") : status === "dismissed" ? t("flags.emptyDismissed") : t("flags.emptyResolved")}>{status === "open" ? t("flags.emptyBody") : null}</EmptyState></Card>}>
        {(list) => <div className="stack-4">{[...list].sort((a, b) => scoreOf(b.score) - scoreOf(a.score)).map((f) => <FlagCard key={f.id} f={f} />)}</div>}
      </QueryView>
    </div>
  );
}

function FlagCard({ f }: { f: Flag }) {
  const { t, i18n } = useTranslation();
  const [action, setAction] = useState<Action | null>(null);
  const [viewing, setViewing] = useState(false);
  const score = scoreOf(f.score);
  const tone = riskTone(score);
  return (
    <article className="card flag-card" aria-labelledby={`flag-${f.id}`}>
      <header className="flag-head">
        <div className="flag-score" aria-hidden>
          <span className={`score score-${tone}`}>{score}</span>
        </div>
        <div className="flag-main">
          <h2 id={`flag-${f.id}`} className="card-title">
            <span>{t(`flags.kind.${f.kind}`, { defaultValue: f.kind.replace(/_/g, " ") })}</span>
            <span className="sr-only">, {t("flags.score", { score })}</span>
          </h2>
          <p className="list-meta">
            {f.user_name ?? f.user_id ?? t("flags.noUser")} · {formatDateTime(f.created_at, i18n.language)}
            {f.case_id && <> · <Link className="link" to={`/officer/audit?case=${encodeURIComponent(f.case_id)}`}>{t("flags.caseAudit")}</Link></>}
          </p>
        </div>
        <Badge tone={tone === "neutral" ? "info" : tone} icon={ShieldAlert}>{t("flags.score", { score })}</Badge>
      </header>
      <div className="flag-body">
        {f.reasons.length > 0 && (
          <>
            <p className="label">{t("flags.reasons")}</p>
            <ul className="plain-list">{f.reasons.map((r, i) => <li key={i}>{r}</li>)}</ul>
          </>
        )}
        {f.excerpt && f.excerpt !== "—" && (
          <>
            <p className="label">{t("flags.excerpt")}</p>
            <blockquote className="quote">{f.excerpt}</blockquote>
          </>
        )}
      </div>
      {f.status !== "open" && f.resolution && (
        <div className="flag-body">
          <p className="label">{t("flags.outcome")}</p>
          <ul className="plain-list">
            <li>{t(`flags.outcomeAction.${f.resolution.action}`, { defaultValue: String(f.resolution.action) })}
              {f.resolved_at ? ` · ${formatDateTime(f.resolved_at, i18n.language)}` : ""}</li>
            {f.resolution.held_cases && <li>{t("flags.heldCount", { count: f.resolution.held_cases.length })}</li>}
            {f.resolution.note && <li>{f.resolution.note}</li>}
          </ul>
        </div>
      )}
      {f.status === "open" ? (
        <footer className="flag-actions">
          <Button icon={Eye} variant="ghost" onClick={() => setViewing(true)}>{t("flags.viewConversation")}</Button>
          <span className="spacer" />
          <Button icon={CheckCircle2} onClick={() => setAction("dismiss")}>{t("flags.dismiss")}</Button>
          {(f.case_id || f.user_id) && <Button icon={PauseCircle} onClick={() => setAction("hold_cases")}>{t("flags.hold")}</Button>}
          {f.user_id && <Button icon={Ban} variant="danger" onClick={() => setAction("block")}>{t("flags.block")}</Button>}
        </footer>
      ) : (
        <footer className="flag-actions"><Badge>{t(`flags.status.${f.status}`, { defaultValue: f.status })}</Badge><span className="spacer" />
          <Button icon={Eye} variant="ghost" onClick={() => setViewing(true)}>{t("flags.viewConversation")}</Button></footer>
      )}
      {action && <ResolveDialog f={f} action={action} onClose={() => setAction(null)} />}
      {viewing && <ConversationDialog f={f} onClose={() => setViewing(false)} />}
    </article>
  );
}

function ResolveDialog({ f, action, onClose }: { f: Flag; action: Action; onClose: () => void }) {
  const { t } = useTranslation();
  const qc = useQueryClient();
  const [note, setNote] = useState("");
  const [err, setErr] = useState<string | null>(null);
  const m = useMutation({
    mutationFn: () => api.resolveFlag(f.id, action, note.trim()),
    onSuccess: () => {
      void qc.invalidateQueries({ queryKey: ["flags"] });
      void qc.invalidateQueries({ queryKey: ["overview"] });
      void qc.invalidateQueries({ queryKey: ["officer-cases"] });
      void qc.invalidateQueries({ queryKey: ["users"] });
      onClose();
    },
  });
  function submit(e: FormEvent) {
    e.preventDefault();
    if (note.trim().length < 5) {
      setErr(t("flags.noteRequired"));
      return;
    }
    m.mutate();
  }
  return (
    <Dialog open onClose={onClose} title={t(`flags.confirm.${action}.title`)}>
      <form onSubmit={submit} className="stack-4" noValidate>
        <p>{t(`flags.confirm.${action}.body`)}</p>
        <Field htmlFor="flag-note" label={t("flags.note")} hint={t("flags.noteHint")} error={err}>
          <textarea id="flag-note" className="input" rows={3} value={note} onChange={(e) => setNote(e.target.value)} autoFocus
            aria-invalid={!!err} aria-describedby={describedBy("flag-note", true, err)} />
        </Field>
        {m.isError && <Notice tone="danger">{errorMessage(m.error, t("state.errorBody"))}</Notice>}
        <div className="row-end">
          <Button variant="ghost" onClick={onClose}>{t("action.cancel")}</Button>
          <Button type="submit" variant={action === "block" ? "danger" : "primary"} loading={m.isPending}>{t(`flags.confirm.${action}.button`)}</Button>
        </div>
      </form>
    </Dialog>
  );
}

function ConversationDialog({ f, onClose }: { f: Flag; onClose: () => void }) {
  const { t, i18n } = useTranslation();
  const [reason, setReason] = useState("");
  const [err, setErr] = useState<string | null>(null);
  const load = useMutation({ mutationFn: () => api.flagConversation(f.id, reason.trim()) });
  const messages = load.data?.messages;
  function submit(e: FormEvent) {
    e.preventDefault();
    if (reason.trim().length < 5) {
      setErr(t("flags.viewReasonRequired"));
      return;
    }
    setErr(null);
    load.mutate();
  }
  return (
    <Dialog open onClose={onClose} title={t("flags.conversationTitle")} size="lg">
      {!messages ? (
        <form onSubmit={submit} className="stack-4" noValidate>
          <Notice tone="warning" title={t("flags.auditedTitle")}>{t("flags.auditedBody")}</Notice>
          <Field htmlFor="view-reason" label={t("flags.viewReason")} hint={t("flags.viewReasonHint")} error={err}>
            <textarea id="view-reason" className="input" rows={3} value={reason} onChange={(e) => setReason(e.target.value)} autoFocus
              aria-invalid={!!err} aria-describedby={describedBy("view-reason", true, err)} />
          </Field>
          {load.isError && <Notice tone="danger">{errorMessage(load.error, t("state.errorBody"))}</Notice>}
          <div className="row-end">
            <Button variant="ghost" onClick={onClose}>{t("action.cancel")}</Button>
            <Button type="submit" variant="primary" icon={Eye} loading={load.isPending}>{t("flags.viewConfirm")}</Button>
          </div>
        </form>
      ) : messages.length === 0 ? (
        <EmptyState icon={FlagIcon} title={t("flags.noMessages")} />
      ) : (
        <ol className="msgs msgs-readonly">
          {messages.map((m) => (
            <li key={m.seq} className={`msg ${m.role === "user" ? "msg-user" : "msg-assistant"}`}>
              <p className="msg-meta">
                <span>{m.role === "user" ? t("flags.citizen") : t("chat.assistant")}</span>
                <time dateTime={m.created_at}>{formatDateTime(m.created_at, i18n.language)}</time>
              </p>
              <div className="bubble">{m.text}</div>
            </li>
          ))}
        </ol>
      )}
    </Dialog>
  );
}
