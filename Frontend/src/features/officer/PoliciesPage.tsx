import { useState, type FormEvent } from "react";
import { Link, useNavigate } from "react-router-dom";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useTranslation } from "react-i18next";
import { ArrowRight, FileText, FileUp, History, RotateCcw, X } from "lucide-react";
import { api } from "../../api/endpoints";
import type { SchemeVersions } from "../../api/types";
import { useAuth } from "../../auth/AuthContext";
import { Badge, Button, Card, Dialog, EmptyState, Field, Notice, PageHeader, QueryView, Skeleton } from "../../components/ui";
import { describedBy, errorMessage, formatDate, versionLabel } from "../../lib/format";
import { useSchemeLabels } from "../../lib/schemes";
import { StatusBadge } from "../common/badges";

export default function PoliciesPage() {
  const { t, i18n } = useTranslation();
  const [uploading, setUploading] = useState(false);
  const policies = useQuery({
    queryKey: ["policies"],
    queryFn: api.policies,
    refetchInterval: (q) => (q.state.data?.some((p) => p.status === "processing") ? 4000 : false),
  });
  const { schemeName } = useSchemeLabels();
  return (
    <div className="page page-wide">
      <PageHeader title={t("policies.title")} description={t("policies.subtitle")}
        actions={!uploading && <Button variant="primary" icon={FileUp} onClick={() => setUploading(true)}>{t("policies.upload")}</Button>} />
      <div className="stack-6">
        {uploading && <UploadPolicy onClose={() => setUploading(false)} />}
        <Card title={t("policies.listTitle")} icon={FileText}>
          <QueryView query={policies} skeleton={<Skeleton lines={3} />} isEmpty={(d) => d.length === 0}
            empty={<EmptyState icon={FileText} title={t("policies.empty")} action={<Button icon={FileUp} onClick={() => setUploading(true)}>{t("policies.upload")}</Button>}>{t("policies.emptyBody")}</EmptyState>}>
            {(list) => (
              <ul className="list">
                {list.map((p) => (
                  <li key={p.id}>
                    <Link to={`/officer/policies/${p.id}`} className="list-row">
                      <span className="list-main">
                        <span className="list-title">{p.title}</span>
                        <span className="list-meta">
                          {p.scheme_code ? schemeName(p.scheme_code) : t("policies.anyScheme")}
                          {p.proposed_version != null ? ` · ${t("policies.version", { v: versionLabel(p.proposed_version) })}` : ""}
                          {p.created_at ? ` · ${formatDate(p.created_at, i18n.language)}` : ""}
                        </span>
                      </span>
                      <span className="list-side"><StatusBadge status={p.status} kind="policy" /></span>
                      <ArrowRight aria-hidden size={18} className="list-chevron" />
                    </Link>
                  </li>
                ))}
              </ul>
            )}
          </QueryView>
        </Card>
        <VersionsCard />
      </div>
    </div>
  );
}

function UploadPolicy({ onClose }: { onClose: () => void }) {
  const { t } = useTranslation();
  const navigate = useNavigate();
  const qc = useQueryClient();
  const { schemes, schemeName } = useSchemeLabels();
  const [file, setFile] = useState<File | null>(null);
  const [title, setTitle] = useState("");
  const [scheme, setScheme] = useState("");
  const [errors, setErrors] = useState<Record<string, string>>({});
  const m = useMutation({
    mutationFn: () => api.uploadPolicy({ file: file as File, title: title.trim(), scheme_code: scheme || undefined }),
    onSuccess: (r) => {
      void qc.invalidateQueries({ queryKey: ["policies"] });
      navigate(`/officer/policies/${r.id}`);
    },
  });
  function submit(e: FormEvent) {
    e.preventDefault();
    const errs: Record<string, string> = {};
    if (!title.trim()) errs.title = t("policies.titleRequired");
    if (!file) errs.file = t("policies.fileRequired");
    else if (!/\.pdf$/i.test(file.name) && file.type !== "application/pdf") errs.file = t("policies.pdfOnly");
    setErrors(errs);
    if (!Object.keys(errs).length) m.mutate();
  }
  return (
    <Card title={t("policies.uploadTitle")} icon={FileUp}
      actions={<button type="button" className="icon-btn" onClick={onClose} aria-label={t("action.close")} title={t("action.close")}><X aria-hidden size={20} /></button>}>
      <p className="card-sub">{t("policies.uploadHelp")}</p>
      <form onSubmit={submit} className="form-grid" noValidate>
        <Field htmlFor="pol-title" label={t("policies.docTitle")} error={errors.title}>
          <input id="pol-title" className="input" value={title} onChange={(e) => setTitle(e.target.value)} autoFocus aria-invalid={!!errors.title} aria-describedby={describedBy("pol-title", false, errors.title)} />
        </Field>
        <Field htmlFor="pol-scheme" label={t("policies.scheme")} optional hint={t("policies.schemeHint")}>
          <select id="pol-scheme" className="input" value={scheme} onChange={(e) => setScheme(e.target.value)} aria-describedby="pol-scheme-hint">
            <option value="">{t("policies.detect")}</option>
            {schemes.map((s) => <option key={s.code} value={s.code}>{schemeName(s.code)}</option>)}
          </select>
        </Field>
        <Field htmlFor="pol-file" label={t("policies.file")} hint={t("policies.fileHint")} error={errors.file}>
          <input id="pol-file" className="input input-file" type="file" accept="application/pdf,.pdf" onChange={(e) => setFile(e.target.files?.[0] ?? null)}
            aria-invalid={!!errors.file} aria-describedby={describedBy("pol-file", true, errors.file)} />
        </Field>
        {m.isError && <div className="form-span"><Notice tone="danger">{errorMessage(m.error, t("policies.uploadFailed"))}</Notice></div>}
        <div className="form-span row-end">
          <Button variant="ghost" onClick={onClose}>{t("action.cancel")}</Button>
          <Button type="submit" variant="primary" icon={FileUp} loading={m.isPending}>{t("policies.uploadButton")}</Button>
        </div>
      </form>
    </Card>
  );
}

function versionOf(v: SchemeVersions["versions"][number]) {
  return { version: String(v.version), at: v.created_at ?? undefined, source: v.source ?? null, retired: v.status === "retired" };
}

function VersionsCard() {
  const { t, i18n } = useTranslation();
  const { me } = useAuth();
  const isAdmin = me?.role === "platform_admin";
  const { schemeName } = useSchemeLabels();
  const q = useQuery({ queryKey: ["scheme-versions"], queryFn: api.schemeVersions });
  const [rollback, setRollback] = useState<{ code: string; version: string } | null>(null);
  return (
    <Card title={t("policies.versionsTitle")} icon={History}>
      <p className="card-sub">{isAdmin ? t("policies.versionsHelpAdmin") : t("policies.versionsHelp")}</p>
      <QueryView query={q} skeleton={<Skeleton lines={3} />} isEmpty={(d) => d.length === 0} empty={<EmptyState title={t("policies.noVersions")} />}>
        {(list) => (
          <div className="table-wrap">
            <table className="table table-stack">
              <thead><tr><th scope="col">{t("policies.scheme")}</th><th scope="col">{t("policies.versionCol")}</th><th scope="col">{t("policies.published")}</th><th scope="col"><span className="sr-only">{t("users.actions")}</span></th></tr></thead>
              <tbody>
                {list.flatMap((s) => [...s.versions].map(versionOf).reverse().map((v) => {
                  const active = String(s.active_version) === v.version;
                  return (
                    <tr key={`${s.code}-${v.version}`}>
                      <td data-label={t("policies.scheme")}>{schemeName(s.code)}</td>
                      <td data-label={t("policies.versionCol")}>
                        <span className="mono-inline" title={v.version}>{versionLabel(v.version)}</span> {active && <Badge tone="success">{t("policies.active")}</Badge>}
                        {v.source && v.source !== "yaml" && <span className="cell-sub">{t("policies.fromPolicy")}</span>}
                      </td>
                      <td data-label={t("policies.published")}>{formatDate(v.at, i18n.language)}</td>
                      <td className="cell-actions">
                        {isAdmin && !active && <Button size="sm" icon={RotateCcw} onClick={() => setRollback({ code: s.code, version: v.version })}>{t("policies.rollback")}</Button>}
                      </td>
                    </tr>
                  );
                }))}
              </tbody>
            </table>
          </div>
        )}
      </QueryView>
      {rollback && <RollbackDialog {...rollback} onClose={() => setRollback(null)} />}
    </Card>
  );
}

function RollbackDialog({ code, version, onClose }: { code: string; version: string; onClose: () => void }) {
  const { t } = useTranslation();
  const qc = useQueryClient();
  const { schemeName } = useSchemeLabels();
  const m = useMutation({
    mutationFn: () => api.rollbackScheme(code, version),
    onSuccess: () => {
      void qc.invalidateQueries({ queryKey: ["scheme-versions"] });
      void qc.invalidateQueries({ queryKey: ["schemes"] });
      onClose();
    },
  });
  return (
    <Dialog open onClose={onClose} title={t("policies.rollbackTitle", { scheme: schemeName(code), v: versionLabel(version) })}
      footer={<><Button variant="ghost" onClick={onClose}>{t("action.cancel")}</Button><Button variant="danger" icon={RotateCcw} loading={m.isPending} onClick={() => m.mutate()}>{t("policies.rollbackConfirm")}</Button></>}>
      <p>{t("policies.rollbackBody")}</p>
      {m.isError && <Notice tone="danger">{errorMessage(m.error, t("state.errorBody"))}</Notice>}
    </Dialog>
  );
}
