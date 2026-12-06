import { useState, type FormEvent, type ReactNode } from "react";
import { Link } from "react-router-dom";
import { useTranslation } from "react-i18next";
import { ArrowRight, FolderOpen, ShieldCheck } from "lucide-react";
import type { CaseListItem, ConsentPurpose, Lang } from "../../api/types";
import { Button, EmptyState, Mono, Notice } from "../../components/ui";
import { errorMessage, formatDate } from "../../lib/format";
import { useSchemeLabels } from "../../lib/schemes";
import { StatusBadge } from "../common/badges";
import { CITIZEN_PURPOSES, useSaveConsents } from "./useCitizen";

/** What the citizen does next, in one line, for each case status. */
function nextStepKey(status: string): string {
  switch (status) {
    case "intake":
    case "eligibility":
      return "citizen.next.talk";
    case "documents":
      return "citizen.next.documents";
    case "readback":
      return "citizen.next.approve";
    case "on_hold_review":
      return "citizen.next.hold";
    case "draft_saving":
      return "citizen.next.saving";
    case "draft_saved":
      return "citizen.next.submit";
    case "submitted":
    case "under_review":
      return "citizen.next.wait";
    case "query_raised":
      return "citizen.next.query";
    case "approved":
    case "completed":
      return "citizen.next.done";
    case "ineligible":
      return "citizen.next.ineligible";
    default:
      return "citizen.next.open";
  }
}

export function ApplicationList({ items, emptyAction }: { items: CaseListItem[]; emptyAction?: ReactNode }) {
  const { t, i18n } = useTranslation();
  const { schemeName } = useSchemeLabels();
  if (items.length === 0) {
    return (
      <EmptyState icon={FolderOpen} title={t("citizen.apps.empty")} action={emptyAction}>
        {t("citizen.apps.emptyBody")}
      </EmptyState>
    );
  }
  return (
    <ul className="list">
      {items.map((k) => (
        <li key={k.id}>
          <Link to={`/my/cases/${encodeURIComponent(k.id)}`} className="list-row">
            <span className="list-main">
              <span className="list-title">{k.scheme ? schemeName(k.scheme) : t("citizen.apps.noScheme")}</span>
              <span className="list-note">{t(nextStepKey(String(k.status)))}</span>
              <span className="list-meta">
                {t("client.started", { date: formatDate(k.created_at, i18n.language) })}
                {k.arn ? <> · {t("case.arn")} <Mono>{k.arn}</Mono></> : null}
              </span>
            </span>
            <span className="list-side"><StatusBadge status={k.status} /></span>
            <ArrowRight aria-hidden size={18} className="list-chevron" />
          </Link>
        </li>
      ))}
    </ul>
  );
}

/** Plain-language consent, one checkbox per purpose. Only "assist" is needed to use the assistant. */
export function ConsentForm({ current, onSaved, submitLabel }: {
  current: Partial<Record<ConsentPurpose, boolean>>;
  onSaved?: () => void;
  submitLabel?: string;
}) {
  const { t, i18n } = useTranslation();
  const save = useSaveConsents();
  const [choice, setChoice] = useState<Partial<Record<ConsentPurpose, boolean>>>(current);
  const [error, setError] = useState<string | null>(null);
  const [saved, setSaved] = useState(false);

  async function submit(e: FormEvent) {
    e.preventDefault();
    if (!choice.assist) {
      setError(t("citizen.consent.assistRequired"));
      return;
    }
    setError(null);
    setSaved(false);
    const changes = CITIZEN_PURPOSES.filter((p) => !!current[p] !== !!choice[p]).map((p) => ({ purpose: p, granted: !!choice[p] }));
    try {
      if (changes.length) await save.mutateAsync({ changes, language: (i18n.resolvedLanguage ?? "en") as Lang });
      setSaved(true);
      onSaved?.();
    } catch (err) {
      setError(errorMessage(err, t("citizen.consent.saveFailed")));
    }
  }

  return (
    <form onSubmit={submit} className="stack-4" noValidate>
      <ul className="consent-list">
        {CITIZEN_PURPOSES.map((p) => (
          <li key={p}>
            <label className={`consent-opt${choice[p] ? " on" : ""}`}>
              <input type="checkbox" checked={!!choice[p]} onChange={(e) => { setChoice((c) => ({ ...c, [p]: e.target.checked })); setSaved(false); }} />
              <span className="consent-text">
                <span className="consent-title">{t(`citizen.consent.purpose.${p}`)}</span>
                <span className="consent-body">{t(`consent.text.${p}`)}</span>
                <span className="consent-req">{p === "assist" ? t("citizen.consent.required") : t("citizen.consent.optional")}</span>
              </span>
            </label>
          </li>
        ))}
      </ul>
      <p className="muted small">{t("citizen.consent.withdrawAnyTime")}</p>
      {error && <Notice tone="danger">{error}</Notice>}
      {saved && !error && <Notice tone="success">{t("settings.saved")}</Notice>}
      <Button type="submit" variant="primary" icon={ShieldCheck} loading={save.isPending} className="btn-block-sm">
        {submitLabel ?? t("citizen.consent.save")}
      </Button>
    </form>
  );
}
