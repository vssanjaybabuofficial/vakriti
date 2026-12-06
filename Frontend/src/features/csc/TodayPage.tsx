import { Link } from "react-router-dom";
import { useQuery } from "@tanstack/react-query";
import { useTranslation } from "react-i18next";
import { ArrowRight, ClipboardCheck, FileCheck2, PauseCircle, Search, Sun } from "lucide-react";
import { api } from "../../api/endpoints";
import type { CaseListItem, Hitl } from "../../api/types";
import { ButtonLink, Card, EmptyState, Mono, PageHeader, QueryView, Skeleton } from "../../components/ui";
import { formatDateTime, humanize, reasonText } from "../../lib/format";
import { useSchemeLabels } from "../../lib/schemes";
import { RiskBadge, StatusBadge } from "../common/badges";

export default function TodayPage() {
  const { t } = useTranslation();
  const drafts = useQuery({ queryKey: ["cases", { status: "draft_saved" }], queryFn: () => api.cases({ status: "draft_saved" }) });
  const holds = useQuery({ queryKey: ["cases", { status: "on_hold_review" }], queryFn: () => api.cases({ status: "on_hold_review" }) });
  const hitl = useQuery({ queryKey: ["hitl", "all"], queryFn: () => api.hitl() });

  return (
    <div className="page">
      <PageHeader
        title={t("today.title")}
        description={t("today.subtitle")}
        actions={<ButtonLink to="/csc/clients" variant="primary" icon={Search}>{t("today.findClient")}</ButtonLink>}
      />
      <div className="today-grid">
        <Card title={<>{t("today.drafts")}{drafts.data ? <Count n={drafts.data.length} /> : null}</>} icon={FileCheck2}>
          <p className="card-sub">{t("today.draftsHelp")}</p>
          <QueryView query={drafts} skeleton={<Skeleton lines={3} />} isEmpty={(d) => d.length === 0}
            empty={<EmptyState icon={FileCheck2} title={t("today.draftsEmpty")}>{t("today.draftsEmptyBody")}</EmptyState>}>
            {(d) => <CaseList cases={d} variant="draft" />}
          </QueryView>
        </Card>
        <Card title={<>{t("today.holds")}{holds.data ? <Count n={holds.data.length} /> : null}</>} icon={PauseCircle}>
          <p className="card-sub">{t("today.holdsHelp")}</p>
          <QueryView query={holds} skeleton={<Skeleton lines={2} />} isEmpty={(d) => d.length === 0}
            empty={<EmptyState icon={PauseCircle} title={t("today.holdsEmpty")} />}>
            {(d) => <CaseList cases={d} variant="hold" />}
          </QueryView>
        </Card>
        <Card title={<>{t("today.checkpoints")}{hitl.data ? <Count n={hitl.data.length} /> : null}</>} icon={ClipboardCheck} className="today-wide">
          <p className="card-sub">{t("today.checkpointsHelp")}</p>
          <QueryView query={hitl} skeleton={<Skeleton lines={2} />} isEmpty={(d) => d.length === 0}
            empty={<EmptyState icon={Sun} title={t("today.checkpointsEmpty")} />}>
            {(d) => <CheckpointList items={d} />}
          </QueryView>
        </Card>
      </div>
    </div>
  );
}

function Count({ n }: { n: number }) {
  return <span className={`count-pill${n === 0 ? " count-pill-zero" : ""}`}>{n > 999 ? "999+" : n}</span>;
}

function CaseList({ cases, variant }: { cases: CaseListItem[]; variant: "draft" | "hold" }) {
  const { t, i18n } = useTranslation();
  const { schemeName } = useSchemeLabels();
  return (
    <ul className="list">
      {cases.map((c) => (
        <li key={c.id}>
          <Link to={`/csc/cases/${c.id}`} className="list-row">
            <span className="list-main">
              <span className="list-title">{c.client_name ?? t("case.unnamedClient")}</span>
              <span className="list-meta">
                {c.scheme ? schemeName(c.scheme) : null}
                {c.scheme && variant === "draft" && c.beneficiary ? " · " : null}
                {variant === "draft" && c.beneficiary ? c.beneficiary : null}
                {variant === "draft" && c.arn ? <> · <Mono>{c.arn}</Mono></> : null}
              </span>
              {variant === "hold" && (c.hold_reason || c.risk?.reasons[0]) && (
                <span className="list-note">{c.hold_reason ?? reasonText(c.risk?.reasons[0])}</span>
              )}
            </span>
            <span className="list-side">
              {variant === "hold" && c.risk ? <RiskBadge score={c.risk.score} reasons={c.risk.reasons} /> : <StatusBadge status={c.status} />}
              <span className="list-time">{formatDateTime(c.updated_at ?? c.created_at, i18n.language)}</span>
            </span>
            <ArrowRight aria-hidden size={18} className="list-chevron" />
          </Link>
        </li>
      ))}
    </ul>
  );
}

function CheckpointList({ items }: { items: Hitl[] }) {
  const { t, i18n } = useTranslation();
  return (
    <ul className="list">
      {items.map((h) => (
        <li key={h.id}>
          <Link to={`/csc/cases/${h.case_id}#checkpoints`} className="list-row">
            <span className="list-main">
              <span className="list-title">{t(`hitl.kind.${h.kind}`, { defaultValue: humanize(h.kind) })}</span>
              <span className="list-note">{h.prompt}</span>
            </span>
            {h.created_at && (
              <span className="list-side">
                <span className="list-time">{formatDateTime(h.created_at, i18n.language)}</span>
              </span>
            )}
            <ArrowRight aria-hidden size={18} className="list-chevron" />
          </Link>
        </li>
      ))}
    </ul>
  );
}
