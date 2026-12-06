import { useMemo, useState, type FormEvent } from "react";
import { Link, useNavigate, useSearchParams } from "react-router-dom";
import { useMutation, useQuery } from "@tanstack/react-query";
import { useTranslation } from "react-i18next";
import {
  ArrowRight, CheckSquare, FileArchive, FileImage, Lightbulb, ListChecks, MessageSquareQuote, RefreshCw, StickyNote, Upload,
} from "lucide-react";
import { api } from "../../api/endpoints";
import type { ImportApplyResult, ImportItem, ImportItemKind, ImportJob } from "../../api/types";
import { Badge, Button, Card, EmptyState, ErrorState, Field, Notice, PageHeader, Skeleton, Stepper } from "../../components/ui";
import { describedBy, errorMessage, formatDateTime, formatValue } from "../../lib/format";
import { useSchemeLabels } from "../../lib/schemes";

const isoDay = (d: Date) => d.toISOString().slice(0, 10);

export default function ImportWizardPage() {
  const { t } = useTranslation();
  const [params, setParams] = useSearchParams();
  const jobId = params.get("job");
  const steps = [t("import.step.upload"), t("import.step.reading"), t("import.step.review"), t("import.step.apply")];
  const job = useQuery({
    queryKey: ["import", jobId],
    enabled: !!jobId,
    queryFn: () => api.importJob(jobId ?? ""),
    refetchInterval: (q) => (q.state.data?.status === "processing" || !q.state.data ? 2000 : false),
  });
  const [applied, setApplied] = useState<ImportApplyResult | null>(null);
  const current = applied ? 3 : !jobId ? 0 : job.data?.status === "ready" ? 2 : 1;

  return (
    <div className="page">
      <PageHeader title={t("import.title")} description={t("import.subtitle")} />
      <Stepper steps={steps} current={current} />
      {!jobId && <UploadStep onStarted={(id, clientId) => setParams({ job: id, client: clientId })} />}
      {jobId && (job.isPending || job.data?.status === "processing") && !job.isError && (
        <Card title={t("import.readingTitle")} icon={RefreshCw}>
          <p>{t("import.readingBody")}</p>
          <Skeleton lines={3} />
        </Card>
      )}
      {jobId && job.isError && <Card><ErrorState error={job.error} onRetry={() => void job.refetch()} /></Card>}
      {job.data?.status === "failed" && (
        <Card>
          <ErrorState error={{ message: job.data.error ?? t("import.failed") }} />
          <div className="row-center"><Button onClick={() => setParams({})}>{t("import.startOver")}</Button></div>
        </Card>
      )}
      {job.data?.status === "ready" && !applied && (
        <ReviewStep job={job.data} clientId={params.get("client") ?? job.data.client_id ?? ""} onPartial={setApplied} />
      )}
      {applied && job.data && <AppliedStep job={job.data} result={applied} />}
    </div>
  );
}

function UploadStep({ onStarted }: { onStarted: (jobId: string, clientId: string) => void }) {
  const { t, i18n } = useTranslation();
  const [params] = useSearchParams();
  const clients = useQuery({ queryKey: ["clients", ""], queryFn: () => api.clients() });
  const today = new Date();
  const [clientId, setClientId] = useState(params.get("client") ?? "");
  const [file, setFile] = useState<File | null>(null);
  const [from, setFrom] = useState(isoDay(new Date(today.getTime() - 30 * 86400_000)));
  const [to, setTo] = useState(isoDay(today));
  const [sender, setSender] = useState("");
  const [consent, setConsent] = useState(false);
  const [errors, setErrors] = useState<Record<string, string>>({});
  const start = useMutation({
    mutationFn: () => api.startImport({ file: file as File, client_id: clientId, date_from: from, date_to: to, sender: sender.trim() || undefined }),
    onSuccess: (r) => onStarted(r.id, clientId),
  });
  const clientName = clients.data?.find((c) => c.id === clientId)?.name;

  function submit(e: FormEvent) {
    e.preventDefault();
    const errs: Record<string, string> = {};
    if (!clientId) errs.client = t("import.err.client");
    if (!file) errs.file = t("import.err.file");
    else if (!/\.zip$/i.test(file.name)) errs.file = t("import.err.zip");
    if (!from || !to || from > to) errs.dates = t("import.err.dates");
    if (!consent) errs.consent = t("import.err.consent");
    setErrors(errs);
    if (Object.keys(errs).length === 0) start.mutate();
  }

  return (
    <Card title={t("import.uploadTitle")} icon={FileArchive}>
      <form onSubmit={submit} className="form-grid" noValidate>
        <Field htmlFor="im-client" label={t("import.client")} error={errors.client}>
          <select id="im-client" className="input" value={clientId} onChange={(e) => setClientId(e.target.value)}
            aria-invalid={!!errors.client} aria-describedby={describedBy("im-client", false, errors.client)} disabled={clients.isPending}>
            <option value="">{clients.isPending ? t("state.loading") : t("import.chooseClient")}</option>
            {clients.data?.map((c) => <option key={c.id} value={c.id}>{c.name}</option>)}
          </select>
        </Field>
        <Field htmlFor="im-file" label={t("import.file")} hint={t("import.fileHint")} error={errors.file}>
          <input id="im-file" className="input input-file" type="file" accept=".zip,application/zip"
            onChange={(e) => setFile(e.target.files?.[0] ?? null)}
            aria-invalid={!!errors.file} aria-describedby={describedBy("im-file", true, errors.file)} />
        </Field>
        <Field htmlFor="im-from" label={t("import.from")} error={errors.dates}>
          <input id="im-from" className="input" type="date" value={from} max={to} onChange={(e) => setFrom(e.target.value)}
            aria-invalid={!!errors.dates} aria-describedby={describedBy("im-from", false, errors.dates)} />
        </Field>
        <Field htmlFor="im-to" label={t("import.to")}>
          <input id="im-to" className="input" type="date" value={to} min={from} max={isoDay(today)} onChange={(e) => setTo(e.target.value)} />
        </Field>
        <Field htmlFor="im-sender" label={t("import.sender")} hint={t("import.senderHint")} optional>
          <input id="im-sender" className="input" value={sender} onChange={(e) => setSender(e.target.value)} aria-describedby="im-sender-hint" />
        </Field>
        <div className="form-span">
          <div className={`consent-box${errors.consent ? " invalid" : ""}`}>
            <label className="check">
              <input type="checkbox" checked={consent} onChange={(e) => setConsent(e.target.checked)}
                aria-invalid={!!errors.consent} aria-describedby={errors.consent ? "im-consent-error" : undefined} />
              <span>{t("import.consent", { name: clientName ?? t("import.theClient"), from, to })}</span>
            </label>
            <p className="small muted">{t("import.consentNote")}</p>
            {errors.consent && <p className="field-error" id="im-consent-error">{errors.consent}</p>}
          </div>
        </div>
        {start.isError && <div className="form-span"><Notice tone="danger">{errorMessage(start.error, t("import.uploadFailed"))}</Notice></div>}
        <div className="form-span row-end">
          <Button type="submit" variant="primary" icon={Upload} loading={start.isPending}>{t("import.uploadButton")}</Button>
        </div>
      </form>
      <p className="small muted">{t("import.privacy", { lng: i18n.language })}</p>
    </Card>
  );
}

const GROUPS: { kind: ImportItemKind; icon: typeof Lightbulb }[] = [
  { kind: "need", icon: Lightbulb },
  { kind: "fact", icon: ListChecks },
  { kind: "document", icon: FileImage },
  { kind: "note", icon: StickyNote },
];

function confidenceTone(c: number) {
  return c >= 0.85 ? "success" : c >= 0.65 ? "neutral" : "warning";
}

/** An item that cannot be applied as is (e.g. media missing from the ZIP) or was already applied. */
const usable = (i: ImportItem) => !i.applied && !i.problem;

function ReviewStep({ job, clientId, onPartial }: { job: ImportJob; clientId: string; onPartial: (r: ImportApplyResult) => void }) {
  const { t, i18n } = useTranslation();
  const navigate = useNavigate();
  const { schemes, schemeName, fieldLabel, docLabel } = useSchemeLabels();
  const [selected, setSelected] = useState<Set<string>>(() => new Set(job.items.filter((i) => usable(i) && i.confidence >= 0.75 && i.kind !== "note").map((i) => i.id)));
  const [target, setTarget] = useState<string>("new");
  // A new case needs a service: default to the first need the reader found (the backend does the same).
  const firstNeed = job.items.find((i) => i.kind === "need" && typeof i.value === "string")?.value as string | undefined;
  const [scheme, setScheme] = useState("");
  const schemeChoice = scheme || (firstNeed && schemes.some((s) => s.code === firstNeed) ? firstNeed : "");
  const cases = useQuery({ queryKey: ["cases", { client_id: clientId }], enabled: !!clientId, queryFn: () => api.cases({ client_id: clientId }) });
  const openCases = (cases.data ?? []).filter((c) => !["completed", "rejected", "failed"].includes(String(c.status)));
  const apply = useMutation({
    mutationFn: () => api.applyImport(job.id, { item_ids: [...selected], case_id: target === "new" ? undefined : target, scheme: target === "new" && schemeChoice ? schemeChoice : undefined }),
    // Everything applied: straight to the case. Something rejected: show what and why first.
    onSuccess: (r) => (r.rejected && Object.keys(r.rejected).length ? onPartial(r) : navigate(`/csc/cases/${r.case_id}`)),
  });
  const grouped = useMemo(() => GROUPS.map((g) => ({ ...g, items: job.items.filter((i) => i.kind === g.kind) })).filter((g) => g.items.length), [job.items]);

  const toggle = (id: string) => setSelected((s) => {
    const n = new Set(s);
    if (n.has(id)) n.delete(id);
    else n.add(id);
    return n;
  });

  const itemTitle = (it: ImportItem) => {
    if (it.kind === "fact") return `${fieldLabel(schemeChoice || null, it.field ?? "")}: ${formatValue(it.field ?? "", it.value, i18n.language)}`;
    if (it.kind === "document") return docLabel(schemeChoice || null, it.doc_type ?? "");
    if (it.kind === "need" && typeof it.value === "string" && schemes.some((s) => s.code === it.value)) return schemeName(it.value);
    return String(it.text ?? it.value ?? "");
  };

  return (
    <div className="stack-6">
      <Card title={t("import.summaryTitle")} icon={MessageSquareQuote}>
        <p>{job.summary ?? t("import.noSummary")}</p>
        {job.needs.length > 0 && (
          <>
            <p className="label">{t("import.needs")}</p>
            <ul className="plain-list">{job.needs.map((n) => <li key={n}>{n}</li>)}</ul>
          </>
        )}
        <p className="small muted">{t("import.untrusted")}</p>
      </Card>

      {job.items.length === 0 ? (
        <Card><EmptyState icon={ListChecks} title={t("import.noItems")}>{t("import.noItemsBody")}</EmptyState></Card>
      ) : (
        grouped.map((g) => (
          <Card key={g.kind} title={<>{t(`import.group.${g.kind}`)}<span className="count-pill">{g.items.length}</span></>} icon={g.icon}>
            <ul className="review-list">
              {g.items.map((it) => (
                <li key={it.id} className={`review-item${selected.has(it.id) ? " on" : ""}`}>
                  <label className="check review-check">
                    <input type="checkbox" checked={selected.has(it.id)} onChange={() => toggle(it.id)} disabled={!usable(it)} />
                    <span className="review-main">
                      <span className="review-title">{itemTitle(it)}</span>
                      <span className="review-source">
                        <span className="muted small">{it.source.sender} · {formatDateTime(it.source.ts, i18n.language)}</span>
                        {it.source.text && <q className="snippet">{it.source.text}</q>}
                        {it.source.media && <span className="small mono-inline">{it.source.media}</span>}
                        {it.problem && <span className="field-error small">{t("import.problem", { problem: it.problem })}</span>}
                      </span>
                    </span>
                  </label>
                  <span className="review-side">
                    <Badge tone={confidenceTone(it.confidence)} icon={null} title={t("import.confidenceHelp")}>
                      {t(`import.conf.${it.confidence >= 0.85 ? "high" : it.confidence >= 0.65 ? "medium" : "low"}`)} · {Math.round(it.confidence * 100)}%
                    </Badge>
                    {it.applied && <Badge tone="success">{t("import.applied")}</Badge>}
                  </span>
                </li>
              ))}
            </ul>
          </Card>
        ))
      )}

      <Card title={t("import.applyTitle")} icon={CheckSquare}>
        <div className="form-grid">
          <Field htmlFor="im-target" label={t("import.target")}>
            <select id="im-target" className="input" value={target} onChange={(e) => setTarget(e.target.value)}>
              <option value="new">{t("import.newCase")}</option>
              {openCases.map((c) => <option key={c.id} value={c.id}>{schemeName(c.scheme)} · {t(`status.case.${c.status}`, { defaultValue: String(c.status) })}</option>)}
            </select>
          </Field>
          {target === "new" && (
            <Field htmlFor="im-scheme" label={t("client.scheme")}>
              <select id="im-scheme" className="input" value={schemeChoice} onChange={(e) => setScheme(e.target.value)}>
                <option value="">{t("import.chooseScheme")}</option>
                {schemes.map((s) => <option key={s.code} value={s.code}>{schemeName(s.code)}</option>)}
              </select>
            </Field>
          )}
        </div>
        {apply.isError && <Notice tone="danger">{errorMessage(apply.error, t("import.applyFailed"))}</Notice>}
        <div className="row-end">
          <span className="muted" role="status">{t("import.selected", { count: selected.size })}</span>
          <Button variant="primary" icon={ArrowRight} disabled={selected.size === 0 || (target === "new" && !schemeChoice)} loading={apply.isPending} onClick={() => apply.mutate()}>
            {t("import.applyButton")}
          </Button>
        </div>
      </Card>
    </div>
  );
}

/** Shown only when the backend rejected some items: what was added, what was not and why. */
function AppliedStep({ job, result }: { job: ImportJob; result: ImportApplyResult }) {
  const { t } = useTranslation();
  const { fieldLabel } = useSchemeLabels();
  const rejected = Object.entries(result.rejected ?? {});
  const label = (key: string) => {
    const it = job.items.find((i) => i.id === key);
    if (!it) return fieldLabel(null, key);
    return it.kind === "fact" ? fieldLabel(null, it.field ?? "") : String(it.text ?? it.value ?? it.doc_type ?? key);
  };
  return (
    <Card title={t("import.appliedTitle")} icon={CheckSquare}>
      <p>{t("import.appliedBody", { applied: result.applied?.length ?? 0, documents: result.documents?.length ?? 0 })}</p>
      <Notice tone="warning" title={t("import.rejectedTitle", { count: rejected.length })}>
        <ul className="plain-list">{rejected.map(([k, why]) => <li key={k}><b>{label(k)}</b>: {why}</li>)}</ul>
      </Notice>
      <div className="row-end">
        <Link className="btn btn-primary btn-md" to={`/csc/cases/${encodeURIComponent(result.case_id)}`}>
          <ArrowRight aria-hidden size={18} /><span>{t("import.openCase")}</span>
        </Link>
      </div>
    </Card>
  );
}
