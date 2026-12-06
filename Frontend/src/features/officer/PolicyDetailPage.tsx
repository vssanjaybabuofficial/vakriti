import { useState } from "react";
import { Link, useParams } from "react-router-dom";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useTranslation } from "react-i18next";
import { ArrowLeft, CheckCircle2, FileDiff, FlaskConical, ScrollText, Send, XCircle } from "lucide-react";
import { api } from "../../api/endpoints";
import type { Policy } from "../../api/types";
import { Badge, Button, Card, Dialog, EmptyState, Mono, Notice, PageHeader, QueryView, Skeleton } from "../../components/ui";
import { errorMessage, formatDateTime, versionLabel } from "../../lib/format";
import { useSchemeLabels } from "../../lib/schemes";
import { StatusBadge } from "../common/badges";

export default function PolicyDetailPage() {
  const { policyId = "" } = useParams();
  const { t } = useTranslation();
  const q = useQuery({
    queryKey: ["policy", policyId],
    queryFn: () => api.policy(policyId),
    refetchInterval: (s) => (s.state.data?.status === "processing" ? 2500 : false),
  });
  return (
    <div className="page page-wide">
      <Link to="/officer/policies" className="back-link"><ArrowLeft aria-hidden size={18} /><span>{t("policies.back")}</span></Link>
      <QueryView query={q} skeleton={<><Skeleton lines={1} variant="block" /><Skeleton lines={5} /></>}>
        {(p) => <Detail p={p} />}
      </QueryView>
    </div>
  );
}

function show(v: unknown): string {
  if (v === null || v === undefined || v === "") return "—";
  return typeof v === "string" ? v : JSON.stringify(v, null, 1);
}

function Detail({ p }: { p: Policy }) {
  const { t, i18n } = useTranslation();
  const { schemeName } = useSchemeLabels();
  const qc = useQueryClient();
  const [confirm, setConfirm] = useState(false);
  const publish = useMutation({
    mutationFn: () => api.publishPolicy(p.id),
    onSuccess: () => {
      setConfirm(false);
      void qc.invalidateQueries({ queryKey: ["policy", p.id] });
      void qc.invalidateQueries({ queryKey: ["policies"] });
      void qc.invalidateQueries({ queryKey: ["scheme-versions"] });
    },
  });
  // A golden run has passed/failed counts; while no version could be drafted the backend sends only {notes}.
  const golden = p.golden && typeof p.golden.passed === "number" ? p.golden : null;
  const notes = [...new Set([...(p.notes ?? []), ...(p.golden?.notes ?? [])])];
  const details = Array.isArray(golden?.details) ? (golden?.details as { name: string; passed: boolean; message?: string }[]) : [];
  const failing = (golden?.failed ?? 0) > 0;
  const canPublish = p.status === "ready" && !failing;

  return (
    <>
      <PageHeader
        title={p.title}
        description={
          <span className="head-meta">
            <StatusBadge status={p.status} kind="policy" />
            <span>{p.scheme_code ? schemeName(p.scheme_code) : t("policies.anyScheme")}</span>
            {p.proposed_version != null && <span>{t("policies.version", { v: versionLabel(p.proposed_version) })}</span>}
            {p.published_at && <span>{t("policies.publishedAt", { date: formatDateTime(p.published_at, i18n.language) })}</span>}
          </span>
        }
        actions={p.status === "ready" && <Button variant="primary" icon={Send} disabled={!canPublish} onClick={() => setConfirm(true)}>{t("policies.publish")}</Button>}
      />
      {p.status === "processing" && (
        <Card title={t("policies.processingTitle")} icon={ScrollText}>
          <p>{t("policies.processingBody")}</p>
          <Skeleton lines={3} />
        </Card>
      )}
      {p.status === "failed" && <Notice tone="danger" title={t("policies.failedTitle")}>{t("policies.failedBody")}</Notice>}
      {p.status === "ready" && failing && <Notice tone="warning" title={t("policies.cannotPublish")}>{t("policies.cannotPublishBody", { count: golden?.failed ?? 0 })}</Notice>}
      {p.status !== "processing" && (
        <div className="stack-6">
          <Card title={t("policies.summary")} icon={ScrollText}>
            <p className="prose">{p.summary ?? t("policies.noSummary")}</p>
            <p className="small muted">{t("policies.summaryNote")}</p>
            {notes.length > 0 && <ul className="plain-list small">{notes.map((n) => <li key={n}>{n}</li>)}</ul>}
          </Card>
          <Card title={t("policies.diff")} icon={FileDiff}>
            {p.rules_diff.length === 0 ? <EmptyState title={t("policies.noChanges")} /> : (
              <div className="table-wrap">
                <table className="table table-stack diff">
                  <thead><tr><th scope="col">{t("policies.change")}</th><th scope="col">{t("policies.rule")}</th><th scope="col">{t("policies.before")}</th><th scope="col">{t("policies.after")}</th></tr></thead>
                  <tbody>
                    {p.rules_diff.map((d) => (
                      <tr key={`${d.op}-${d.rule_id}`} className={`diff-${d.op}`}>
                        <td data-label={t("policies.change")}><Badge tone={d.op === "add" ? "success" : d.op === "remove" ? "danger" : "warning"} icon={null}>{t(`policies.op.${d.op}`)}</Badge></td>
                        <td data-label={t("policies.rule")}><Mono>{d.rule_id}</Mono></td>
                        <td data-label={t("policies.before")}><pre className="code-cell before">{show(d.before)}</pre></td>
                        <td data-label={t("policies.after")}><pre className="code-cell after">{show(d.after)}</pre></td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )}
          </Card>
          <Card title={t("policies.golden")} icon={FlaskConical}
            actions={golden ? <Badge tone={failing ? "danger" : "success"}>{t("policies.goldenCount", { passed: golden.passed ?? 0, total: (golden.passed ?? 0) + (golden.failed ?? 0) })}</Badge> : undefined}>
            <p className="card-sub">{t("policies.goldenHelp")}</p>
            {!golden ? <p className="muted">{t("policies.goldenNone")}</p> : details.length === 0 ? (
              <p>{t("policies.goldenSummary", { passed: golden.passed ?? 0, failed: golden.failed ?? 0 })}</p>
            ) : (
              <ul className="list list-compact">
                {[...details].sort((a, b) => Number(a.passed) - Number(b.passed)).map((d) => (
                  <li key={d.name} className="list-row static">
                    {d.passed ? <CheckCircle2 aria-hidden size={20} className="ok-icon" /> : <XCircle aria-hidden size={20} className="bad-icon" />}
                    <span className="list-main">
                      <span className="list-title">{d.name}</span>
                      {d.message && <span className="list-note">{d.message}</span>}
                    </span>
                    <span className="list-side"><Badge tone={d.passed ? "success" : "danger"}>{d.passed ? t("policies.pass") : t("policies.fail")}</Badge></span>
                  </li>
                ))}
              </ul>
            )}
          </Card>
        </div>
      )}
      <Dialog open={confirm} onClose={() => setConfirm(false)} title={t("policies.publishTitle")}
        footer={<><Button variant="ghost" onClick={() => setConfirm(false)}>{t("action.cancel")}</Button><Button variant="primary" icon={Send} loading={publish.isPending} onClick={() => publish.mutate()}>{t("policies.publishConfirm")}</Button></>}>
        <p>{t("policies.publishBody", { scheme: p.scheme_code ? schemeName(p.scheme_code) : "", v: versionLabel(p.proposed_version) })}</p>
        {publish.isError && <Notice tone="danger">{errorMessage(publish.error, t("policies.publishFailed"))}</Notice>}
      </Dialog>
    </>
  );
}
