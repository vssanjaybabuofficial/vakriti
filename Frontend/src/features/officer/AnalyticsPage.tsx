import { useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { useTranslation } from "react-i18next";
import { api } from "../../api/endpoints";
import type { GroupBy } from "../../api/types";
import { BarList, ColumnChart, type Datum } from "../../components/charts";
import { Card, EmptyState, Field, PageHeader, QueryView, Skeleton } from "../../components/ui";
import { humanize } from "../../lib/format";
import { useSchemeLabels } from "../../lib/schemes";

const GROUPS: GroupBy[] = ["scheme", "status", "csc", "week"];
const day = (d: Date) => d.toISOString().slice(0, 10);

export default function AnalyticsPage() {
  const { t } = useTranslation();
  const { schemeName } = useSchemeLabels();
  const [group, setGroup] = useState<GroupBy>("scheme");
  const [from, setFrom] = useState(day(new Date(Date.now() - 56 * 86400_000)));
  const [to, setTo] = useState(day(new Date()));
  const valid = !from || !to || from <= to;
  const q = useQuery({ queryKey: ["analytics", group, from, to], enabled: valid, queryFn: () => api.analytics(group, from || undefined, to || undefined), placeholderData: (p) => p });

  const label = (key: string) => {
    if (group === "scheme") return schemeName(key);
    if (group === "status") return t(`status.case.${key}`, { defaultValue: humanize(key) });
    if (group === "week") return key.replace(/^\d{4}-/, "");
    return key;
  };

  return (
    <div className="page page-wide">
      <PageHeader title={t("analytics.title")} description={t("analytics.subtitle")} />
      <Card>
        <div className="filters">
          <div className="segmented" role="radiogroup" aria-label={t("analytics.groupBy")}>
            {GROUPS.map((g) => (
              <label key={g} className={`seg${group === g ? " on" : ""}`}>
                <input type="radio" name="group" value={g} checked={group === g} onChange={() => setGroup(g)} />
                <span>{t(`analytics.by.${g}`)}</span>
              </label>
            ))}
          </div>
          <Field htmlFor="an-from" label={t("analytics.from")} error={valid ? undefined : t("analytics.badRange")}>
            <input id="an-from" type="date" className="input" value={from} max={to} onChange={(e) => setFrom(e.target.value)} aria-invalid={!valid} />
          </Field>
          <Field htmlFor="an-to" label={t("analytics.to")}>
            <input id="an-to" type="date" className="input" value={to} min={from} onChange={(e) => setTo(e.target.value)} />
          </Field>
        </div>
        <QueryView query={q} skeleton={<Skeleton lines={6} />} isEmpty={(d) => d.length === 0}
          empty={<EmptyState title={t("analytics.empty")}>{t("analytics.emptyBody")}</EmptyState>}>
          {(rows) => {
            const data: Datum[] = rows.map((r) => ({ key: r.key, value: r.count, label: label(r.key) }));
            const title = t("analytics.chartTitle", { by: t(`analytics.by.${group}`) });
            return group === "week"
              ? <ColumnChart title={title} data={data} keyHeader={t("analytics.by.week")} valueHeader={t("analytics.cases")} />
              : <BarList title={title} data={[...data].sort((a, b) => b.value - a.value)} keyHeader={t(`analytics.by.${group}`)} valueHeader={t("analytics.cases")} />;
          }}
        </QueryView>
      </Card>
    </div>
  );
}
