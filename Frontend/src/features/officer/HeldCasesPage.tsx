import { useState, type FormEvent } from "react";
import { Link } from "react-router-dom";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useTranslation } from "react-i18next";
import { CheckCircle2, History, PauseCircle, ShieldCheck } from "lucide-react";
import { api } from "../../api/endpoints";
import type { CaseListItem } from "../../api/types";
import { Button, Card, Dialog, EmptyState, Field, Notice, PageHeader, QueryView, Skeleton } from "../../components/ui";
import { describedBy, errorMessage, formatDateTime, reasonTexts } from "../../lib/format";
import { useSchemeLabels } from "../../lib/schemes";
import { RiskBadge } from "../common/badges";

export default function HeldCasesPage() {
  const { t } = useTranslation();
  const q = useQuery({ queryKey: ["officer-cases", "on_hold_review"], queryFn: () => api.officerCases({ status: "on_hold_review" }) });
  const [target, setTarget] = useState<CaseListItem | null>(null);
  return (
    <div className="page page-wide">
      <PageHeader title={t("held.title")} description={t("held.subtitle")} />
      <QueryView query={q} skeleton={<Skeleton lines={3} variant="cards" />} isEmpty={(d) => d.length === 0}
        empty={<Card><EmptyState icon={CheckCircle2} title={t("held.empty")}>{t("held.emptyBody")}</EmptyState></Card>}>
        {(list) => (
          <div className="stack-4">
            {list.map((c) => <HeldRow key={c.id} c={c} onClear={() => setTarget(c)} />)}
          </div>
        )}
      </QueryView>
      {target && <ClearDialog c={target} onClose={() => setTarget(null)} />}
    </div>
  );
}

function HeldRow({ c, onClear }: { c: CaseListItem; onClear: () => void }) {
  const { t, i18n } = useTranslation();
  const { schemeName } = useSchemeLabels();
  return (
    <Card title={<>{c.client_name ?? t("case.unnamedClient")} · {schemeName(c.scheme)}</>} icon={PauseCircle}
      actions={c.risk ? <RiskBadge score={c.risk.score} reasons={c.risk.reasons} /> : undefined}>
      <p className="list-meta">{t("held.since", { date: formatDateTime(c.updated_at ?? c.created_at, i18n.language) })}</p>
      <ul className="plain-list">
        {c.hold_reason && <li>{c.hold_reason}</li>}
        {reasonTexts(c.risk?.reasons, c.hold_reason).map((r) => <li key={r}>{r}</li>)}
      </ul>
      <div className="row">
        <Button variant="primary" icon={ShieldCheck} onClick={onClear}>{t("hold.clear")}</Button>
        <Link className="btn btn-ghost btn-md" to={`/officer/audit?case=${encodeURIComponent(c.id)}`}><History aria-hidden size={18} /><span>{t("held.audit")}</span></Link>
      </div>
    </Card>
  );
}

function ClearDialog({ c, onClose }: { c: CaseListItem; onClose: () => void }) {
  const { t } = useTranslation();
  const qc = useQueryClient();
  const [note, setNote] = useState("");
  const [err, setErr] = useState<string | null>(null);
  const m = useMutation({
    mutationFn: () => api.clearHold(c.id, note.trim()),
    onSuccess: () => {
      void qc.invalidateQueries({ queryKey: ["officer-cases"] });
      void qc.invalidateQueries({ queryKey: ["overview"] });
      onClose();
    },
  });
  function submit(e: FormEvent) {
    e.preventDefault();
    if (note.trim().length < 10) {
      setErr(t("hold.noteTooShort"));
      return;
    }
    m.mutate();
  }
  return (
    <Dialog open onClose={onClose} title={t("hold.clearTitle")}>
      <form onSubmit={submit} className="stack-4" noValidate>
        <p>{t("hold.clearBody")}</p>
        <Field htmlFor="held-note" label={t("hold.note")} hint={t("hold.noteHint")} error={err}>
          <textarea id="held-note" className="input" rows={4} value={note} onChange={(e) => setNote(e.target.value)} autoFocus
            aria-invalid={!!err} aria-describedby={describedBy("held-note", true, err)} />
        </Field>
        {m.isError && <Notice tone="danger">{errorMessage(m.error, t("hold.failed"))}</Notice>}
        <div className="row-end">
          <Button variant="ghost" onClick={onClose}>{t("action.cancel")}</Button>
          <Button type="submit" variant="primary" icon={ShieldCheck} loading={m.isPending}>{t("hold.confirm")}</Button>
        </div>
      </form>
    </Dialog>
  );
}
