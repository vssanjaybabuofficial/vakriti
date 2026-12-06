import { useState, type FormEvent } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useTranslation } from "react-i18next";
import { Power, ShieldCheck, UserPlus } from "lucide-react";
import { api } from "../../api/endpoints";
import { Badge, Button, Card, Dialog, EmptyState, Field, Notice, PageHeader, QueryView, Skeleton } from "../../components/ui";
import { useDistricts } from "../../lib/reference";
import { describedBy, errorMessage, formatDateTime } from "../../lib/format";
import { UsersTable } from "./UsersPage";

export default function AdminOfficersPage() {
  const { t } = useTranslation();
  const qc = useQueryClient();
  const officers = useQuery({ queryKey: ["users", "district_officer", ""], queryFn: () => api.users({ role: "district_officer" }) });
  const [name, setName] = useState("");
  const [email, setEmail] = useState("");
  const districts = useDistricts();
  const [picked, setPicked] = useState("");
  const district = picked || districts.data?.[0]?.id || "";
  const [errors, setErrors] = useState<Record<string, string>>({});
  const create = useMutation({
    mutationFn: () => api.createOfficer({ name: name.trim(), email: email.trim(), district_id: district }),
    onSuccess: () => {
      setName("");
      setEmail("");
      void qc.invalidateQueries({ queryKey: ["users"] });
    },
  });
  function submit(e: FormEvent) {
    e.preventDefault();
    const errs: Record<string, string> = {};
    if (!name.trim()) errs.name = t("users.nameRequired");
    if (!/^\S+@\S+\.\S+$/.test(email.trim())) errs.email = t("users.emailInvalid");
    if (!district) errs.district = t("admin.districtRequired");
    setErrors(errs);
    if (!Object.keys(errs).length) create.mutate();
  }
  return (
    <div className="page page-wide">
      <PageHeader title={t("admin.title")} description={t("admin.subtitle")} />
      <div className="stack-6">
        <Card title={t("admin.createTitle")} icon={UserPlus}>
          <p className="card-sub">{t("admin.createHelp")}</p>
          <form onSubmit={submit} className="form-grid" noValidate>
            <Field htmlFor="of-name" label={t("users.name")} error={errors.name}>
              <input id="of-name" className="input" value={name} onChange={(e) => setName(e.target.value)} aria-invalid={!!errors.name} aria-describedby={describedBy("of-name", false, errors.name)} />
            </Field>
            <Field htmlFor="of-email" label={t("users.email")} error={errors.email}>
              <input id="of-email" className="input" type="email" value={email} onChange={(e) => setEmail(e.target.value)} aria-invalid={!!errors.email} aria-describedby={describedBy("of-email", false, errors.email)} />
            </Field>
            <Field htmlFor="of-district" label={t("clients.district")} error={errors.district ?? (districts.isError ? errorMessage(districts.error, t("state.errorBody")) : undefined)}>
              <select id="of-district" className="input" value={district} onChange={(e) => setPicked(e.target.value)} disabled={districts.isPending}
                aria-invalid={!!errors.district} aria-describedby={describedBy("of-district", false, errors.district)}>
                {districts.isPending && <option value="">{t("state.loading")}</option>}
                {districts.data?.map((d) => <option key={d.id} value={d.id}>{t(`district.${d.id}`, { defaultValue: d.name })}</option>)}
              </select>
            </Field>
            {create.isError && <div className="form-span"><Notice tone="danger">{errorMessage(create.error, t("users.createFailed"))}</Notice></div>}
            {create.isSuccess && <div className="form-span"><Notice tone="success">{t("admin.created", { email: create.data?.email ?? "" })}</Notice></div>}
            <div className="form-span row-end">
              <Button type="submit" variant="primary" icon={UserPlus} loading={create.isPending}>{t("admin.create")}</Button>
            </div>
          </form>
        </Card>
        <KillSwitchCard />
        <Card title={t("admin.listTitle")} icon={ShieldCheck}>
          <QueryView query={officers} skeleton={<Skeleton lines={3} />} isEmpty={(d) => d.length === 0} empty={<EmptyState title={t("admin.empty")} />}>
            {(list) => <UsersTable users={list} />}
          </QueryView>
        </Card>
      </div>
    </div>
  );
}

/** Runtime kill switch (GET/POST /api/admin/kill-switch): pauses live voice in this backend instance. */
function KillSwitchCard() {
  const { t, i18n } = useTranslation();
  const qc = useQueryClient();
  const q = useQuery({ queryKey: ["kill-switch"], queryFn: api.killSwitch });
  const [confirm, setConfirm] = useState(false);
  const [reason, setReason] = useState("");
  const turnOn = !q.data?.runtime_kill_switch;
  const m = useMutation({
    mutationFn: () => api.setKillSwitch(turnOn, reason.trim() || undefined),
    onSuccess: (state) => {
      qc.setQueryData(["kill-switch"], state);
      void qc.invalidateQueries({ queryKey: ["overview"] });
      setConfirm(false);
      setReason("");
    },
  });
  return (
    <Card title={t("admin.kill.title")} icon={Power}>
      <p className="card-sub">{t("admin.kill.help")}</p>
      <QueryView query={q} skeleton={<Skeleton lines={2} />}>
        {(k) => (
          <div className="stack-4">
            <p className="row">
              <Badge tone={k.kill_switch ? "warning" : "success"}>{k.kill_switch ? t("admin.kill.on") : t("admin.kill.off")}</Badge>
              {k.kill_switch && k.since && <span className="small muted">{t("admin.kill.since", { date: formatDateTime(k.since, i18n.language) })}</span>}
            </p>
            {k.kill_switch && k.reason && <p className="small">{t("admin.kill.reason", { reason: k.reason })}</p>}
            {k.kill_switch && !k.runtime_kill_switch && <Notice tone="info">{t("admin.kill.fromEnv")}</Notice>}
            <div className="row-end">
              <Button variant={turnOn ? "danger" : "primary"} icon={Power} onClick={() => setConfirm(true)}>
                {turnOn ? t("admin.kill.pause") : t("admin.kill.resume")}
              </Button>
            </div>
          </div>
        )}
      </QueryView>
      <Dialog open={confirm} onClose={() => setConfirm(false)} title={turnOn ? t("admin.kill.pauseTitle") : t("admin.kill.resumeTitle")}
        footer={<><Button variant="ghost" onClick={() => setConfirm(false)}>{t("action.cancel")}</Button>
          <Button variant={turnOn ? "danger" : "primary"} icon={Power} loading={m.isPending} onClick={() => m.mutate()}>{turnOn ? t("admin.kill.pause") : t("admin.kill.resume")}</Button></>}>
        <div className="stack-4">
          <p>{turnOn ? t("admin.kill.pauseBody") : t("admin.kill.resumeBody")}</p>
          <Field htmlFor="kill-reason" label={t("users.reason")} optional>
            <input id="kill-reason" className="input" value={reason} onChange={(e) => setReason(e.target.value)} />
          </Field>
          {m.isError && <Notice tone="danger">{errorMessage(m.error, t("state.errorBody"))}</Notice>}
        </div>
      </Dialog>
    </Card>
  );
}
