import { useQuery } from "@tanstack/react-query";
import { useTranslation } from "react-i18next";
import { Flag, PauseCircle } from "lucide-react";
import { useDistrictLabel } from "../../lib/reference";
import { api } from "../../api/endpoints";
import type { Overview } from "../../api/types";
import { BarList, StatTile } from "../../components/charts";
import { ButtonLink, Card, Notice, PageHeader, QueryView, Skeleton } from "../../components/ui";
import { formatCompact, formatNumber, humanize } from "../../lib/format";
import { useSchemeLabels } from "../../lib/schemes";
import { useAuth } from "../../auth/AuthContext";

export default function OverviewPage() {
  const { t } = useTranslation();
  const { me } = useAuth();
  const districtLabel = useDistrictLabel();
  const q = useQuery({ queryKey: ["overview"], queryFn: api.overview, refetchInterval: 60_000 });
  const district = q.data ? q.data.district_id : me?.district_id;
  const scope = me?.role === "platform_admin" && !district ? t("role.allDistricts") : districtLabel(district ?? me?.district_id);
  return (
    <div className="page page-wide">
      <PageHeader title={t("overview.title")} description={t("overview.subtitle", { scope })} />
      <QueryView query={q} skeleton={<><Skeleton lines={1} variant="block" /><div className="two-col"><Skeleton lines={6} /><Skeleton lines={3} /></div></>}>
        {(o) => <OverviewBody o={o} />}
      </QueryView>
    </div>
  );
}

function OverviewBody({ o }: { o: Overview }) {
  const { t, i18n } = useTranslation();
  const { schemeName } = useSchemeLabels();
  const lang = i18n.language;
  const statusData = Object.entries(o.by_status).map(([key, value]) => ({ key, value, label: t(`status.case.${key}`, { defaultValue: humanize(key) }) })).sort((a, b) => b.value - a.value);
  const schemeData = Object.entries(o.by_scheme).map(([key, value]) => ({ key, value, label: schemeName(key) })).sort((a, b) => b.value - a.value);
  return (
    <div className="stack-6">
      {o.live_paused && <Notice tone="warning" title={t("overview.livePaused")}>{t("overview.livePausedBody")}</Notice>}
      {(o.flags_open > 0 || o.on_hold > 0) && (
        <div className="attention">
          {o.flags_open > 0 && (
            <Notice tone="warning" title={t("overview.flagsWaiting", { count: o.flags_open })}
              action={<ButtonLink to="/officer/flags" size="sm" icon={Flag}>{t("overview.reviewFlags")}</ButtonLink>} />
          )}
          {o.on_hold > 0 && (
            <Notice tone="warning" title={t("overview.heldWaiting", { count: o.on_hold })}
              action={<ButtonLink to="/officer/held" size="sm" icon={PauseCircle}>{t("overview.reviewHeld")}</ButtonLink>} />
          )}
        </div>
      )}
      <section className="stats" aria-label={t("overview.kpis")}>
        <StatTile label={t("overview.casesTotal")} value={formatCompact(o.cases_total, lang)} />
        <StatTile label={t("overview.draftsSaved")} value={formatCompact(o.drafts_saved, lang)} note={t("overview.draftsNote")} />
        <StatTile label={t("overview.submitted")} value={formatCompact(o.submitted, lang)} />
        <StatTile label={t("overview.completed")} value={formatCompact(o.completed, lang)} />
        <StatTile label={t("overview.onHold")} value={formatCompact(o.on_hold, lang)} />
        <StatTile label={t("overview.activeUsers")} value={formatCompact(o.active_users_7d, lang)} />
        <StatTile label={t("overview.avgDays")} value={o.avg_days_to_submit == null ? "—" : formatNumber(o.avg_days_to_submit, lang)} note={t("overview.avgDaysNote")} />
      </section>
      <div className="two-col">
        <Card><BarList title={t("overview.byStatus")} data={statusData} keyHeader={t("analytics.status")} valueHeader={t("analytics.cases")} /></Card>
        <Card><BarList title={t("overview.byScheme")} data={schemeData} keyHeader={t("analytics.scheme")} valueHeader={t("analytics.cases")} /></Card>
      </div>
    </div>
  );
}
