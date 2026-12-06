import { useState, type FormEvent } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useTranslation } from "react-i18next";
import { Ban, Search, ShieldCheck, UserPlus, Users, X } from "lucide-react";
import { api } from "../../api/endpoints";
import type { StaffUser } from "../../api/types";
import { useAuth } from "../../auth/AuthContext";
import { canManageUser } from "../../auth/guards";
import { Button, Card, Dialog, EmptyState, Field, Notice, PageHeader, QueryView, Skeleton } from "../../components/ui";
import { useCscCentres } from "../../lib/reference";
import { describedBy, errorMessage, formatDate, maskPhone } from "../../lib/format";
import { useDebounced } from "../../lib/useDebounced";
import { StatusBadge } from "../common/badges";

const ROLE_FILTERS = ["csc_operator", "district_officer", "citizen", ""] as const;

export default function UsersPage() {
  const { t } = useTranslation();
  const [role, setRole] = useState<string>("csc_operator");
  const [q, setQ] = useState("");
  const [adding, setAdding] = useState(false);
  const dq = useDebounced(q.trim());
  const users = useQuery({ queryKey: ["users", role, dq], queryFn: () => api.users({ role: role || undefined, q: dq || undefined }), placeholderData: (p) => p });

  return (
    <div className="page page-wide">
      <PageHeader
        title={t("users.title")}
        description={t("users.subtitle")}
        actions={!adding && <Button variant="primary" icon={UserPlus} onClick={() => setAdding(true)}>{t("users.addOperator")}</Button>}
      />
      {adding && <AddOperator onClose={() => setAdding(false)} />}
      <Card>
        <div className="filters">
          <Field htmlFor="u-role" label={t("users.show")}>
            <select id="u-role" className="input" value={role} onChange={(e) => setRole(e.target.value)}>
              {ROLE_FILTERS.map((r) => <option key={r} value={r}>{r ? t(`users.roles.${r}`) : t("users.roles.all")}</option>)}
            </select>
          </Field>
          <Field htmlFor="u-q" label={t("users.search")}>
            <div className="search">
              <Search aria-hidden size={20} className="search-icon" />
              <input id="u-q" type="search" className="input search-input" value={q} onChange={(e) => setQ(e.target.value)} placeholder={t("users.searchPlaceholder")} />
            </div>
          </Field>
        </div>
        <QueryView query={users} skeleton={<Skeleton lines={5} />} isEmpty={(d) => d.length === 0}
          empty={<EmptyState icon={Users} title={dq ? t("users.noMatch") : t("users.empty")} />}>
          {(list) => <UsersTable users={list} />}
        </QueryView>
      </Card>
    </div>
  );
}

export function UsersTable({ users }: { users: StaffUser[] }) {
  const { t, i18n } = useTranslation();
  const { me } = useAuth();
  const [target, setTarget] = useState<StaffUser | null>(null);
  return (
    <>
      <div className="table-wrap">
        <table className="table table-stack">
          <thead>
            <tr>
              <th scope="col">{t("users.name")}</th>
              <th scope="col">{t("users.role")}</th>
              <th scope="col">{t("users.centre")}</th>
              <th scope="col">{t("users.status")}</th>
              <th scope="col">{t("users.lastActive")}</th>
              <th scope="col"><span className="sr-only">{t("users.actions")}</span></th>
            </tr>
          </thead>
          <tbody>
            {users.map((u) => (
              <tr key={u.id}>
                <td data-label={t("users.name")}>
                  <span className="cell-title">{u.name ?? "—"}</span>
                  <span className="cell-sub break">{u.role === "citizen" ? maskPhone(u.phone) : u.email}</span>
                </td>
                <td data-label={t("users.role")}>{t(`role.${u.role}`)}</td>
                <td data-label={t("users.centre")}>{u.csc_id ?? u.district_id ? <span className="mono-inline">{u.csc_id ?? u.district_id}</span> : "—"}</td>
                <td data-label={t("users.status")}>
                  <StatusBadge status={u.status} kind="user" />
                  {u.blocked_reason && <span className="cell-sub">{u.blocked_reason}</span>}
                </td>
                <td data-label={t("users.lastActive")}>{u.last_active_at ? formatDate(u.last_active_at, i18n.language) : "—"}</td>
                <td className="cell-actions">
                  {canManageUser(me, u) && (
                    u.status === "blocked"
                      ? <Button size="sm" icon={ShieldCheck} onClick={() => setTarget(u)}>{t("users.unblock")}</Button>
                      : <Button size="sm" variant="ghost" icon={Ban} onClick={() => setTarget(u)}>{t("users.block")}</Button>
                  )}
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      {target && <BlockDialog user={target} onClose={() => setTarget(null)} />}
    </>
  );
}

function BlockDialog({ user, onClose }: { user: StaffUser; onClose: () => void }) {
  const { t } = useTranslation();
  const qc = useQueryClient();
  const blocking = user.status !== "blocked";
  const [reason, setReason] = useState("");
  const [err, setErr] = useState<string | null>(null);
  const m = useMutation({
    mutationFn: () => (blocking ? api.blockUser(user.id, reason.trim()) : api.unblockUser(user.id, reason.trim())),
    onSuccess: () => {
      void qc.invalidateQueries({ queryKey: ["users"] });
      onClose();
    },
  });
  function submit(e: FormEvent) {
    e.preventDefault();
    if (reason.trim().length < 5) {
      setErr(t("users.reasonRequired"));
      return;
    }
    m.mutate();
  }
  return (
    <Dialog open onClose={onClose} title={blocking ? t("users.blockTitle", { name: user.name ?? user.email }) : t("users.unblockTitle", { name: user.name ?? user.email })}>
      <form onSubmit={submit} className="stack-4" noValidate>
        <p>{blocking ? t("users.blockBody") : t("users.unblockBody")}</p>
        <Field htmlFor="block-reason" label={t("users.reason")} hint={t("users.reasonHint")} error={err}>
          <textarea id="block-reason" className="input" rows={3} value={reason} onChange={(e) => setReason(e.target.value)} autoFocus
            aria-invalid={!!err} aria-describedby={describedBy("block-reason", true, err)} />
        </Field>
        {m.isError && <Notice tone="danger">{errorMessage(m.error, t("state.errorBody"))}</Notice>}
        <div className="row-end">
          <Button variant="ghost" onClick={onClose}>{t("action.cancel")}</Button>
          <Button type="submit" variant={blocking ? "danger" : "primary"} icon={blocking ? Ban : ShieldCheck} loading={m.isPending}>
            {blocking ? t("users.confirmBlock") : t("users.confirmUnblock")}
          </Button>
        </div>
      </form>
    </Dialog>
  );
}

function AddOperator({ onClose }: { onClose: () => void }) {
  const { t } = useTranslation();
  const qc = useQueryClient();
  // Officers get their own district's centres; platform admins get every centre.
  const centres = useCscCentres();
  const [name, setName] = useState("");
  const [email, setEmail] = useState("");
  const [csc, setCsc] = useState("");
  const [errors, setErrors] = useState<Record<string, string>>({});
  const m = useMutation({
    mutationFn: () => api.createOperator({ name: name.trim(), email: email.trim(), csc_id: csc }),
    onSuccess: () => {
      void qc.invalidateQueries({ queryKey: ["users"] });
      onClose();
    },
  });
  function submit(e: FormEvent) {
    e.preventDefault();
    const errs: Record<string, string> = {};
    if (!name.trim()) errs.name = t("users.nameRequired");
    if (!/^\S+@\S+\.\S+$/.test(email.trim())) errs.email = t("users.emailInvalid");
    if (!csc) errs.csc = t("users.cscRequired");
    setErrors(errs);
    if (!Object.keys(errs).length) m.mutate();
  }
  return (
    <Card title={t("users.addOperatorTitle")} icon={UserPlus}
      actions={<button type="button" className="icon-btn" onClick={onClose} aria-label={t("action.close")} title={t("action.close")}><X aria-hidden size={20} /></button>}>
      <p className="card-sub">{t("users.addOperatorHelp")}</p>
      <form onSubmit={submit} className="form-grid" noValidate>
        <Field htmlFor="op-name" label={t("users.name")} error={errors.name}>
          <input id="op-name" className="input" value={name} onChange={(e) => setName(e.target.value)} autoFocus aria-invalid={!!errors.name} aria-describedby={describedBy("op-name", false, errors.name)} />
        </Field>
        <Field htmlFor="op-email" label={t("users.email")} error={errors.email}>
          <input id="op-email" className="input" type="email" value={email} onChange={(e) => setEmail(e.target.value)} aria-invalid={!!errors.email} aria-describedby={describedBy("op-email", false, errors.email)} />
        </Field>
        <Field htmlFor="op-csc" label={t("users.centre")} hint={t("users.cscHint")} error={errors.csc ?? (centres.isError ? errorMessage(centres.error, t("state.errorBody")) : undefined)}>
          <select id="op-csc" className="input" value={csc} onChange={(e) => setCsc(e.target.value)} disabled={centres.isPending}
            aria-invalid={!!errors.csc} aria-describedby={describedBy("op-csc", true, errors.csc)}>
            <option value="">{centres.isPending ? t("state.loading") : t("users.chooseCentre")}</option>
            {centres.data?.map((c) => <option key={c.id} value={c.id}>{c.name} ({c.id})</option>)}
          </select>
        </Field>
        {m.isError && <div className="form-span"><Notice tone="danger">{errorMessage(m.error, t("users.createFailed"))}</Notice></div>}
        <div className="form-span row-end">
          <Button variant="ghost" onClick={onClose}>{t("action.cancel")}</Button>
          <Button type="submit" variant="primary" icon={UserPlus} loading={m.isPending}>{t("users.create")}</Button>
        </div>
      </form>
    </Card>
  );
}
