import { useState, type FormEvent } from "react";
import { useSearchParams } from "react-router-dom";
import { useQuery } from "@tanstack/react-query";
import { useTranslation } from "react-i18next";
import { History, Search, ShieldAlert, ShieldCheck } from "lucide-react";
import { api } from "../../api/endpoints";
import { Badge, Button, Card, EmptyState, Field, Mono, PageHeader, QueryView, Skeleton } from "../../components/ui";
import { formatDateTime, humanize } from "../../lib/format";

export default function AuditPage() {
  const { t, i18n } = useTranslation();
  const [params, setParams] = useSearchParams();
  const caseId = params.get("case") ?? "";
  const [input, setInput] = useState(caseId);
  const q = useQuery({ queryKey: ["audit", caseId], queryFn: () => api.audit(caseId || undefined) });
  function submit(e: FormEvent) {
    e.preventDefault();
    setParams(input.trim() ? { case: input.trim() } : {});
  }
  return (
    <div className="page page-wide">
      <PageHeader title={t("audit.title")} description={t("audit.subtitle")} />
      <Card>
        <form className="filters" onSubmit={submit}>
          <Field htmlFor="audit-case" label={t("audit.caseId")} optional hint={t("audit.caseHint")}>
            <input id="audit-case" className="input mono-input" value={input} onChange={(e) => setInput(e.target.value)} aria-describedby="audit-case-hint" />
          </Field>
          <Button type="submit" icon={Search}>{t("audit.find")}</Button>
        </form>
        <QueryView query={q} skeleton={<Skeleton lines={6} />}>
          {(log) => (
            <div className="stack-4">
              {log.chain_valid ? (
                <p className="chain chain-ok"><ShieldCheck aria-hidden size={22} /><span><b>{t("audit.chainOk")}</b> {t("audit.chainOkBody")}</span></p>
              ) : (
                <p className="chain chain-bad" role="alert"><ShieldAlert aria-hidden size={22} /><span><b>{t("audit.chainBad")}</b> {t("audit.chainBadBody")}</span></p>
              )}
              {log.events.length === 0 ? <EmptyState icon={History} title={t("audit.empty")} /> : (
                <div className="table-wrap">
                  <table className="table table-stack">
                    <thead><tr><th scope="col">{t("audit.when")}</th><th scope="col">{t("audit.who")}</th><th scope="col">{t("audit.what")}</th><th scope="col">{t("audit.details")}</th></tr></thead>
                    <tbody>
                      {log.events.map((e, i) => (
                        <tr key={e.seq ?? i}>
                          <td data-label={t("audit.when")}><time dateTime={e.ts}>{formatDateTime(e.ts, i18n.language)}</time></td>
                          <td data-label={t("audit.who")}>
                            <span className="cell-title break">{e.actor ?? "—"}</span>
                            {e.actor_role && <span className="cell-sub">{t(`role.${e.actor_role}`, { defaultValue: e.actor_role })}</span>}
                          </td>
                          <td data-label={t("audit.what")}>
                            <span className="cell-title">{t(`audit.action.${e.action}`, { defaultValue: humanize(e.action) })}</span>
                            {e.case_id && !caseId && <span className="cell-sub">{t("audit.subject.case")} <Mono>{e.case_id}</Mono></span>}
                            {!e.case_id && e.subject_type && (
                              <span className="cell-sub">{t(`audit.subject.${e.subject_type}`, { defaultValue: humanize(e.subject_type) })} {e.subject_id && <Mono>{e.subject_id}</Mono>}</span>
                            )}
                          </td>
                          <td data-label={t("audit.details")}>
                            {(() => {
                              // The case timeline sends `payload` (masked); the district audit sends `detail`.
                              const d = e.detail ?? (e.payload && Object.keys(e.payload).length ? e.payload : null);
                              return d ? <code className="detail">{typeof d === "string" ? d : JSON.stringify(d)}</code> : "—";
                            })()}
                            {e.hash && <span className="cell-sub">{t("audit.hash")} <Mono>{e.hash}</Mono></span>}
                          </td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              )}
              <p className="small muted"><Badge icon={null}>{t("audit.count", { count: log.events.length })}</Badge></p>
            </div>
          )}
        </QueryView>
      </Card>
    </div>
  );
}
