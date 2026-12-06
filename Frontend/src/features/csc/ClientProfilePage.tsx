import { useState } from "react";
import { Link, useNavigate, useParams } from "react-router-dom";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useTranslation } from "react-i18next";
import {
  ArrowLeft, ArrowRight, CheckCircle2, FileText, FolderOpen, Link2, Link2Off, MessageSquareShare, Plus, ShieldCheck, Unlink,
} from "lucide-react";
import { api } from "../../api/endpoints";
import type { ClientDetail, ConsentPurpose, Lang } from "../../api/types";
import { Badge, Button, ButtonLink, Card, Dialog, EmptyState, Field, Mono, Notice, PageHeader, QueryView, Skeleton } from "../../components/ui";
import { errorMessage, formatDate, maskPhone } from "../../lib/format";
import { useSchemeLabels } from "../../lib/schemes";
import { LANGUAGES } from "../../i18n";
import { StatusBadge } from "../common/badges";
import { useStartPortalLink } from "./portalLink";

const PURPOSES: ConsentPurpose[] = ["assist", "portal_draft", "wa_import", "notify"];

export default function ClientProfilePage() {
  const { clientId = "" } = useParams();
  const { t } = useTranslation();
  const client = useQuery({ queryKey: ["client", clientId], queryFn: () => api.client(clientId) });
  return (
    <div className="page">
      <QueryView query={client} skeleton={<><Skeleton lines={1} variant="block" /><Skeleton lines={4} variant="cards" /></>}>
        {(c) => <Profile c={c} />}
      </QueryView>
      {client.isError && <BackLink label={t("clients.back")} />}
    </div>
  );
}

function BackLink({ label }: { label: string }) {
  return (
    <Link to="/csc/clients" className="back-link">
      <ArrowLeft aria-hidden size={18} />
      <span>{label}</span>
    </Link>
  );
}

function Profile({ c }: { c: ClientDetail }) {
  const { t, i18n } = useTranslation();
  const navigate = useNavigate();
  const qc = useQueryClient();
  const { schemes, schemeName, docLabel } = useSchemeLabels();
  const [scheme, setScheme] = useState("");
  const [startOpen, setStartOpen] = useState(false);
  const newCase = useMutation({
    mutationFn: () => api.createCase({ client_id: c.id, scheme: scheme || undefined }),
    onSuccess: (k) => {
      void qc.invalidateQueries({ queryKey: ["client", c.id] });
      navigate(`/csc/cases/${k.id}`);
    },
  });
  const lang = LANGUAGES.find((l) => l.code === c.language)?.native;

  return (
    <>
      <PageHeader
        back={<BackLink label={t("clients.back")} />}
        title={<span lang={c.language ?? undefined}>{c.name}</span>}
        description={[maskPhone(c.phone), lang, c.district_id ? t(`district.${c.district_id}`, { defaultValue: c.district_id }) : null].filter(Boolean).join(" · ")}
        actions={
          <>
            <ButtonLink to={`/csc/import?client=${encodeURIComponent(c.id)}`} icon={MessageSquareShare}>{t("client.importChat")}</ButtonLink>
            <Button variant="primary" icon={Plus} onClick={() => setStartOpen(true)}>{t("client.newCase")}</Button>
          </>
        }
      />
      <div className="profile-grid">
        <div className="stack-6">
          <Card title={t("client.cases")} icon={FolderOpen}>
            {c.cases.length === 0 ? (
              <EmptyState icon={FolderOpen} title={t("client.casesEmpty")}
                action={<Button icon={Plus} onClick={() => setStartOpen(true)}>{t("client.newCase")}</Button>}>
                {t("client.casesEmptyBody")}
              </EmptyState>
            ) : (
              <ul className="list">
                {c.cases.map((k) => (
                  <li key={k.id}>
                    <Link to={`/csc/cases/${k.id}`} className="list-row">
                      <span className="list-main">
                        <span className="list-title">{k.scheme ? schemeName(k.scheme) : t("case.schemeUnknown")}</span>
                        <span className="list-meta">
                          {t("client.started", { date: formatDate(k.created_at, i18n.language) })}
                          {k.arn ? <> · <Mono>{k.arn}</Mono></> : null}
                        </span>
                      </span>
                      <span className="list-side"><StatusBadge status={k.status} /></span>
                      <ArrowRight aria-hidden size={18} className="list-chevron" />
                    </Link>
                  </li>
                ))}
              </ul>
            )}
          </Card>
          <Card title={t("client.documents")} icon={FileText}>
            {c.documents.length === 0 ? (
              <EmptyState icon={FileText} title={t("client.documentsEmpty")}>{t("client.documentsEmptyBody")}</EmptyState>
            ) : (
              <ul className="list list-compact">
                {c.documents.map((d) => (
                  <li key={d.id} className="list-row static">
                    <span className="list-main">
                      <span className="list-title">{docLabel(null, d.doc_type)}</span>
                      {d.holder_name && <span className="list-meta">{t("doc.holder", { name: d.holder_name })}</span>}
                      {d.issues && d.issues.length > 0 && <span className="list-note">{d.issues.join("; ")}</span>}
                    </span>
                    <span className="list-side"><StatusBadge status={d.status} kind="doc" /></span>
                  </li>
                ))}
              </ul>
            )}
          </Card>
        </div>
        <div className="stack-6">
          <PortalLinkCard clientId={c.id} />
          <ConsentsCard c={c} />
        </div>
      </div>

      <Dialog open={startOpen} onClose={() => setStartOpen(false)} title={t("client.newCaseTitle")}
        footer={
          <>
            <Button variant="ghost" onClick={() => setStartOpen(false)}>{t("action.cancel")}</Button>
            <Button variant="primary" icon={ArrowRight} loading={newCase.isPending} onClick={() => newCase.mutate()}>{t("client.startCase")}</Button>
          </>
        }>
        <div className="stack-4">
          <p>{t("client.newCaseBody")}</p>
          <Field htmlFor="nc-scheme" label={t("client.scheme")} optional hint={t("client.schemeHint")}>
            <select id="nc-scheme" className="input" value={scheme} onChange={(e) => setScheme(e.target.value)}>
              <option value="">{t("client.schemeLater")}</option>
              {schemes.map((s) => <option key={s.code} value={s.code}>{schemeName(s.code)}</option>)}
            </select>
          </Field>
          {newCase.isError && <Notice tone="danger">{errorMessage(newCase.error, t("client.newCaseFailed"))}</Notice>}
        </div>
      </Dialog>
    </>
  );
}

/** Portal link status and actions. `citizen` switches the wording to "your account" (citizen web area). */
export function PortalLinkCard({ clientId, returnTo, citizen = false }: { clientId: string; returnTo?: string; citizen?: boolean }) {
  const { t, i18n } = useTranslation();
  const qc = useQueryClient();
  const links = useQuery({ queryKey: ["portal-links", clientId], queryFn: () => api.portalLinks(clientId) });
  const start = useStartPortalLink(clientId, returnTo ?? `/csc/clients/${clientId}`);
  const [confirmUnlink, setConfirmUnlink] = useState<string | null>(null);
  const unlink = useMutation({
    mutationFn: (id: string) => api.removePortalLink(id),
    onSuccess: () => {
      setConfirmUnlink(null);
      void qc.invalidateQueries({ queryKey: ["portal-links", clientId] });
    },
  });

  return (
    <Card title={t("portalLink.cardTitle")} icon={Link2}>
      <QueryView query={links} skeleton={<Skeleton lines={2} />}>
        {(list) => {
          // "paused": linked, but drafts wait 24 h after a new-device login (link_status stays "active").
          const active = list.find((l) => l.status === "active" || l.status === "paused");
          return (
            <div className="stack-4">
              {active ? (
                <>
                  <p className="ok-line"><CheckCircle2 aria-hidden size={20} /><span>{t("portalLink.linked")}</span></p>
                  {active.status === "paused" && <Notice tone="warning">{t("blocked.portal_link_paused")}</Notice>}
                  <dl className="kv">
                    {active.portal_user_ref && (<><dt>{t("portalLink.account")}</dt><dd><Mono>{active.portal_user_ref}</Mono></dd></>)}
                    {active.linked_at && (<><dt>{t("portalLink.since")}</dt><dd>{formatDate(active.linked_at, i18n.language)}</dd></>)}
                    <dt>{t("portalLink.allows")}</dt><dd>{t("portalLink.scope")}</dd>
                  </dl>
                  <Button variant="ghost" icon={Unlink} onClick={() => setConfirmUnlink(active.id)}>{t("portalLink.unlink")}</Button>
                </>
              ) : (
                <>
                  <p className="warn-line"><Link2Off aria-hidden size={20} /><span>{t("portalLink.notLinked")}</span></p>
                  <p className="muted">{t(citizen ? "citizen.portal.explain" : "portalLink.explain")}</p>
                  {start.isError && <Notice tone="danger">{errorMessage(start.error, t("portalLink.startFailed"))}</Notice>}
                  <Button variant="secondary" icon={Link2} loading={start.isPending} onClick={() => start.mutate()}>{t("portalLink.link")}</Button>
                </>
              )}
            </div>
          );
        }}
      </QueryView>
      <Dialog open={!!confirmUnlink} onClose={() => setConfirmUnlink(null)} title={t("portalLink.unlinkTitle")}
        footer={
          <>
            <Button variant="ghost" onClick={() => setConfirmUnlink(null)}>{t("action.cancel")}</Button>
            <Button variant="danger" icon={Unlink} loading={unlink.isPending} onClick={() => confirmUnlink && unlink.mutate(confirmUnlink)}>{t("portalLink.unlink")}</Button>
          </>
        }>
        <p>{t(citizen ? "citizen.portal.unlinkBody" : "portalLink.unlinkBody")}</p>
        {unlink.isError && <Notice tone="danger">{errorMessage(unlink.error, t("state.errorBody"))}</Notice>}
      </Dialog>
    </Card>
  );
}

function ConsentsCard({ c }: { c: ClientDetail }) {
  const { t, i18n } = useTranslation();
  const qc = useQueryClient();
  const [ask, setAsk] = useState<{ purpose: ConsentPurpose; granted: boolean } | null>(null);
  const save = useMutation({
    mutationFn: (v: { purpose: ConsentPurpose; granted: boolean }) =>
      api.setConsent({ client_id: c.id, purpose: v.purpose, granted: v.granted, language: (c.language ?? i18n.language) as Lang, text_version: "v1" }),
    onSuccess: () => {
      setAsk(null);
      void qc.invalidateQueries({ queryKey: ["client", c.id] });
    },
  });
  const latest = (p: ConsentPurpose) => c.consents.filter((x) => x.purpose === p).at(-1);

  return (
    <Card title={t("consent.title")} icon={ShieldCheck} id="consent">
      <p className="card-sub">{t("consent.help")}</p>
      <ul className="list list-compact">
        {PURPOSES.map((p) => {
          const cur = latest(p);
          const granted = !!cur?.granted;
          return (
            <li key={p} className="list-row static">
              <span className="list-main">
                <span className="list-title">{t(`consent.purpose.${p}`)}</span>
                <span className="list-meta">{cur ? t("consent.recorded", { date: formatDate(cur.created_at, i18n.language) }) : t("consent.none")}</span>
              </span>
              <span className="list-side">
                {granted ? <Badge tone="success">{t("consent.given")}</Badge> : <Badge>{t("consent.notGiven")}</Badge>}
                <Button size="sm" variant="ghost" onClick={() => setAsk({ purpose: p, granted: !granted })}>
                  {granted ? t("consent.withdraw") : t("consent.record")}
                </Button>
              </span>
            </li>
          );
        })}
      </ul>
      <Dialog open={!!ask} onClose={() => setAsk(null)} title={ask?.granted ? t("consent.recordTitle") : t("consent.withdrawTitle")}
        footer={
          <>
            <Button variant="ghost" onClick={() => setAsk(null)}>{t("action.cancel")}</Button>
            <Button variant={ask?.granted ? "primary" : "danger"} loading={save.isPending} onClick={() => ask && save.mutate(ask)}>
              {ask?.granted ? t("consent.confirmGive") : t("consent.confirmWithdraw")}
            </Button>
          </>
        }>
        {ask && (
          <div className="stack-4">
            <p>{t("consent.readAloud")}</p>
            <blockquote className="quote" lang={c.language ?? undefined}>{t(`consent.text.${ask.purpose}`, { lng: c.language ?? undefined })}</blockquote>
            <p className="muted">{ask.granted ? t("consent.recordNote") : t("consent.withdrawNote")}</p>
            {save.isError && <Notice tone="danger">{errorMessage(save.error, t("state.errorBody"))}</Notice>}
          </div>
        )}
      </Dialog>
    </Card>
  );
}
