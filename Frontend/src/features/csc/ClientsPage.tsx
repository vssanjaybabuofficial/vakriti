import { useState, type FormEvent } from "react";
import { Link, useNavigate, useSearchParams } from "react-router-dom";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useTranslation } from "react-i18next";
import { ArrowRight, Search, UserPlus, Users, X } from "lucide-react";
import { api } from "../../api/endpoints";
import type { Lang } from "../../api/types";
import { useAuth } from "../../auth/AuthContext";
import { Button, Card, EmptyState, Field, Notice, PageHeader, QueryView, Skeleton } from "../../components/ui";
import { useDistricts } from "../../lib/reference";
import { describedBy, errorMessage, formatDate, formatNumber, initials, maskPhone } from "../../lib/format";
import { useDebounced } from "../../lib/useDebounced";
import { LANGUAGES } from "../../i18n";

export default function ClientsPage() {
  const { t, i18n } = useTranslation();
  const [params, setParams] = useSearchParams();
  const [q, setQ] = useState(params.get("q") ?? "");
  const [adding, setAdding] = useState(params.get("add") === "1");
  const dq = useDebounced(q.trim(), 300);
  const clients = useQuery({ queryKey: ["clients", dq], queryFn: () => api.clients(dq || undefined), placeholderData: (prev) => prev });

  return (
    <div className="page">
      <PageHeader
        title={t("clients.title")}
        description={t("clients.subtitle")}
        actions={!adding && <Button variant="primary" icon={UserPlus} onClick={() => setAdding(true)}>{t("clients.add")}</Button>}
      />
      {adding && <AddClient onCancel={() => setAdding(false)} />}
      <Card>
        <div className="search">
          <Search aria-hidden size={20} className="search-icon" />
          <label htmlFor="client-search" className="sr-only">{t("clients.search")}</label>
          <input
            id="client-search"
            className="input search-input"
            type="search"
            placeholder={t("clients.searchPlaceholder")}
            value={q}
            onChange={(e) => {
              setQ(e.target.value);
              setParams(e.target.value ? { q: e.target.value } : {}, { replace: true });
            }}
          />
          {clients.isFetching && !clients.isPending && <span className="search-busy" aria-hidden />}
        </div>
        <QueryView
          query={clients}
          skeleton={<Skeleton lines={5} />}
          isEmpty={(d) => d.length === 0}
          empty={
            dq ? (
              <EmptyState icon={Search} title={t("clients.noMatch", { q: dq })}
                action={<Button icon={UserPlus} onClick={() => setAdding(true)}>{t("clients.add")}</Button>}>
                {t("clients.noMatchBody")}
              </EmptyState>
            ) : (
              <EmptyState icon={Users} title={t("clients.empty")}
                action={<Button variant="primary" icon={UserPlus} onClick={() => setAdding(true)}>{t("clients.addFirst")}</Button>}>
                {t("clients.emptyBody")}
              </EmptyState>
            )
          }
        >
          {(list) => (
            <>
              <p className="sr-only" role="status">{t("clients.resultCount", { count: list.length })}</p>
              <ul className="list">
                {list.map((c) => (
                  <li key={c.id}>
                    <Link to={`/csc/clients/${c.id}`} className="list-row">
                      <span className="avatar" aria-hidden>{initials(c.name)}</span>
                      <span className="list-main">
                        <span className="list-title" lang={c.language ?? undefined}>{c.name}</span>
                        {(c.phone || c.language) && (
                          <span className="list-meta">
                            {[c.phone ? maskPhone(c.phone) : null, c.language ? LANGUAGES.find((l) => l.code === c.language)?.native ?? c.language : null]
                              .filter(Boolean).join(" · ")}
                          </span>
                        )}
                      </span>
                      <span className="list-side list-side-meta">
                        {c.case_count != null && <span className="list-meta">{t("clients.cases", { count: c.case_count, formatted: formatNumber(c.case_count, i18n.language) })}</span>}
                        {c.created_at && <span className="list-time">{t("clients.added", { date: formatDate(c.created_at, i18n.language) })}</span>}
                      </span>
                      <ArrowRight aria-hidden size={18} className="list-chevron" />
                    </Link>
                  </li>
                ))}
              </ul>
            </>
          )}
        </QueryView>
      </Card>
    </div>
  );
}

function AddClient({ onCancel }: { onCancel: () => void }) {
  const { t, i18n } = useTranslation();
  const { me } = useAuth();
  const navigate = useNavigate();
  const qc = useQueryClient();
  const [name, setName] = useState("");
  const [phone, setPhone] = useState("");
  const [language, setLanguage] = useState<Lang>((i18n.resolvedLanguage as Lang) ?? "ta");
  const districts = useDistricts();
  const [picked, setPicked] = useState(me?.district_id ?? "");
  const district = picked || districts.data?.[0]?.id || "";
  // The backend files a CSC operator's clients under the operator's own district (it ignores district_id).
  const ownDistrict = me?.role === "csc_operator" && me.district_id ? me.district_id : null;
  const [errors, setErrors] = useState<{ name?: string; phone?: string }>({});
  const create = useMutation({
    mutationFn: api.createClient,
    onSuccess: (c) => {
      void qc.invalidateQueries({ queryKey: ["clients"] });
      navigate(`/csc/clients/${c.id}`);
    },
  });

  function submit(e: FormEvent) {
    e.preventDefault();
    const digits = phone.replace(/\D/g, "");
    const errs: typeof errors = {};
    if (!name.trim()) errs.name = t("clients.nameRequired");
    if (digits.length !== 10) errs.phone = t("clients.phoneInvalid");
    setErrors(errs);
    if (Object.keys(errs).length) return;
    create.mutate({ name: name.trim(), phone: `+91${digits}`, language, ...(ownDistrict || !district ? {} : { district_id: district }) });
  }

  return (
    <Card title={t("clients.addTitle")} icon={UserPlus}
      actions={<button type="button" className="icon-btn" onClick={onCancel} aria-label={t("action.close")} title={t("action.close")}><X aria-hidden size={20} /></button>}>
      <form onSubmit={submit} className="form-grid" noValidate>
        <Field htmlFor="c-name" label={t("clients.name")} error={errors.name}>
          <input id="c-name" className="input" autoComplete="off" value={name} onChange={(e) => setName(e.target.value)} autoFocus
            aria-invalid={!!errors.name} aria-describedby={describedBy("c-name", false, errors.name)} />
        </Field>
        <Field htmlFor="c-phone" label={t("clients.phone")} hint={t("clients.phoneHint")} error={errors.phone}>
          <div className="input-prefix">
            <span aria-hidden>+91</span>
            <input id="c-phone" className="input" inputMode="numeric" autoComplete="off" maxLength={11} value={phone}
              onChange={(e) => setPhone(e.target.value.replace(/[^\d ]/g, ""))}
              aria-invalid={!!errors.phone} aria-describedby={describedBy("c-phone", true, errors.phone)} />
          </div>
        </Field>
        <Field htmlFor="c-lang" label={t("clients.language")}>
          <select id="c-lang" className="input" value={language} onChange={(e) => setLanguage(e.target.value as Lang)}>
            {LANGUAGES.map((l) => <option key={l.code} value={l.code} lang={l.code}>{l.native}</option>)}
          </select>
        </Field>
        <Field htmlFor="c-district" label={t("clients.district")}>
          <select id="c-district" className="input" value={ownDistrict ?? district} disabled={!!ownDistrict || districts.isPending} onChange={(e) => setPicked(e.target.value)}>
            {districts.isPending && <option value={ownDistrict ?? district}>{t("state.loading")}</option>}
            {ownDistrict && !districts.data?.some((d) => d.id === ownDistrict) && !districts.isPending && (
              <option value={ownDistrict}>{t(`district.${ownDistrict}`, { defaultValue: ownDistrict })}</option>
            )}
            {districts.data?.map((d) => <option key={d.id} value={d.id}>{t(`district.${d.id}`, { defaultValue: d.name })}</option>)}
          </select>
        </Field>
        {create.isError && <div className="form-span"><Notice tone="danger">{errorMessage(create.error, t("clients.createFailed"))}</Notice></div>}
        <div className="form-span row-end">
          <Button variant="ghost" onClick={onCancel}>{t("action.cancel")}</Button>
          <Button type="submit" variant="primary" icon={UserPlus} loading={create.isPending}>{t("clients.save")}</Button>
        </div>
      </form>
    </Card>
  );
}
