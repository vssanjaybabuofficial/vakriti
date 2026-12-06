// Assistant cards rendered in chat (contract: eligibility, documents_needed, approval, draft_saved, hold, link_portal, info).
import { useState, type ReactNode } from "react";
import { useMutation, useQueryClient } from "@tanstack/react-query";
import { useTranslation } from "react-i18next";
import {
  CheckCircle2, CircleAlert, ClipboardCheck, ExternalLink, FileUp, FileWarning, Info, Link2, ListChecks, PauseCircle, PencilLine, Scale, ShieldCheck, XCircle,
} from "lucide-react";
import { api } from "../../api/endpoints";
import type { ApprovalCardData, ChatCard, DraftSavedCardData, EligibilityCardData, FailedRule } from "../../api/types";
import { PORTAL_URL } from "../../config";
import { useAuth } from "../../auth/AuthContext";
import { Badge, Button, ButtonLink, Mono, Notice } from "../../components/ui";
import { docRefType, errorMessage, formatValue, undoSecondsLeft } from "../../lib/format";
import { useSchemeLabels } from "../../lib/schemes";
import { StatusBadge } from "../common/badges";
import { portalHref, useCaseCtx } from "./caseContext";

export function ChatCardView({ card }: { card: ChatCard }) {
  const d = card.data ?? {};
  switch (card.type) {
    case "eligibility":
      return <EligibilityCard d={d as unknown as EligibilityCardData} />;
    case "documents_needed":
      return <DocumentsNeededCard docs={(d.documents as { type: string; label?: string }[]) ?? []} />;
    case "approval":
      return <ApprovalCard d={d as unknown as ApprovalCardData} />;
    case "draft_saved":
      return <DraftSavedCard d={d as unknown as DraftSavedCardData} />;
    case "hold":
      return <HoldCard reason={String(d.reason ?? "")} />;
    case "link_portal":
      return <LinkPortalCard />;
    default:
      return <InfoCard text={String(d.text ?? "")} action={typeof d.action === "string" ? d.action : undefined} />;
  }
}

function CardShell({ icon: Icon, title, tone = "neutral", children }: { icon: typeof Info; title: string; tone?: string; children: ReactNode }) {
  return (
    <div className={`chat-card chat-card-${tone}`}>
      <p className="chat-card-title">
        <Icon aria-hidden size={18} />
        <span>{title}</span>
      </p>
      {children}
    </div>
  );
}

function ruleId(r: FailedRule | string): string {
  return typeof r === "string" ? r : r.id;
}

export function RuleChips({ ids, failed }: { ids: (FailedRule | string)[]; failed?: boolean }) {
  return (
    <ul className="chips">
      {ids.map((r) => (
        <li key={ruleId(r)}>
          <span className={`rule-chip${failed ? " rule-chip-failed" : ""}`} title={typeof r === "string" ? undefined : r.text}>
            {failed ? <XCircle aria-hidden size={14} /> : <CheckCircle2 aria-hidden size={14} />}
            <code>{ruleId(r)}</code>
          </span>
        </li>
      ))}
    </ul>
  );
}

function EligibilityCard({ d }: { d: EligibilityCardData }) {
  const { t } = useTranslation();
  const { schemeName, docLabel } = useSchemeLabels();
  const failed = d.failed_rules ?? [];
  return (
    <CardShell icon={Scale} title={t("cards.eligibility.title", { scheme: schemeName(d.scheme) })} tone={d.outcome === "eligible" ? "success" : d.outcome === "ineligible" ? "danger" : "warning"}>
      <p><StatusBadge status={d.outcome} kind="outcome" /></p>
      {d.cited_rules?.length > 0 && (
        <div className="chat-card-sec">
          <p className="label">{t("cards.eligibility.checked")}</p>
          <RuleChips ids={d.cited_rules} />
        </div>
      )}
      {failed.length > 0 && (
        <div className="chat-card-sec">
          <p className="label">{t("cards.eligibility.failed")}</p>
          <RuleChips ids={failed} failed />
          <ul className="plain-list">
            {failed.filter((r): r is FailedRule => typeof r !== "string" && !!r.text).map((r) => (
              <li key={r.id}><Mono>{r.id}</Mono> {r.text}</li>
            ))}
          </ul>
        </div>
      )}
      {d.missing_documents?.length > 0 && (
        <div className="chat-card-sec">
          <p className="label">{t("cards.eligibility.missingDocs")}</p>
          <ul className="plain-list">{d.missing_documents.map((m) => {
            const type = docRefType(m);
            return <li key={type}>{docLabel(d.scheme, type) || (typeof m === "string" ? m : m.label)}</li>;
          })}</ul>
        </div>
      )}
      <p className="chat-card-why">{t("cards.eligibility.why")}</p>
    </CardShell>
  );
}

function DocumentsNeededCard({ docs }: { docs: { type: string; label?: string }[] }) {
  const { t } = useTranslation();
  const { scheme } = useCaseCtx();
  const { docLabel } = useSchemeLabels();
  return (
    <CardShell icon={FileWarning} title={t("cards.docs.title")} tone="warning">
      <ul className="check-list">
        {docs.map((d) => (
          <li key={d.type}>
            <ListChecks aria-hidden size={16} />
            <span>{docLabel(scheme, d.type) || d.label}</span>
            <DocUploadButton docType={d.type} label={docLabel(scheme, d.type) || d.label || d.type} />
          </li>
        ))}
      </ul>
      <p className="chat-card-why">{t("cards.docs.hint")}</p>
    </CardShell>
  );
}

/** Upload one requested document straight from the chat card (same API as the Documents panel). */
function DocUploadButton({ docType, label }: { docType: string; label: string }) {
  const { t } = useTranslation();
  const { caseId } = useCaseCtx();
  const qc = useQueryClient();
  const inputId = `chat-doc-${docType}`;
  const upload = useMutation({
    mutationFn: (file: File) => api.uploadDocument(caseId, file, docType),
    onSuccess: () => void qc.invalidateQueries({ queryKey: ["case", caseId] }),
  });
  return (
    <span className="chat-doc-upload">
      <input id={inputId} type="file" accept="image/jpeg,image/png,application/pdf" className="sr-only"
             aria-label={`${t("docs.upload")}: ${label}`}
             onChange={(e) => { const f = e.target.files?.[0]; if (f) upload.mutate(f); e.target.value = ""; }} />
      <Button type="button" size="sm" variant="secondary" icon={FileUp} loading={upload.isPending}
              onClick={() => document.getElementById(inputId)?.click()}>{t("docs.upload")}</Button>
      {upload.isError && <Notice tone="danger">{errorMessage(upload.error, t("docs.failed"))}</Notice>}
      {upload.isSuccess && upload.data && (
        <Badge tone={upload.data.status === "verified" ? "success" : "warning"}>
          {t(`status.doc.${upload.data.status}`, { defaultValue: upload.data.status })}
        </Badge>
      )}
    </span>
  );
}

export function LeftForCitizen({ items }: { items: string[] }) {
  const { t } = useTranslation();
  if (!items?.length) return null;
  return (
    <div className="left-for">
      <p className="label">{t("cards.leftFor")}</p>
      <ul className="check-list">
        {items.map((x) => (
          <li key={x}><span className="box" aria-hidden /><span>{x}</span></li>
        ))}
      </ul>
    </div>
  );
}

export function ApprovalCard({ d }: { d: ApprovalCardData }) {
  const { t, i18n } = useTranslation();
  const { startUndo, caseId, scheme } = useCaseCtx();
  const { fieldLabel, schemeName } = useSchemeLabels();
  const qc = useQueryClient();
  const [editing, setEditing] = useState(false);
  const [values, setValues] = useState<Record<string, string>>(() =>
    Object.fromEntries(d.fields.map((f) => [f.key, f.value === null || f.value === undefined ? "" : String(f.value)])),
  );
  const [done, setDone] = useState(false);
  const confirm = useMutation({
    mutationFn: () => {
      const corrections: Record<string, unknown> = {};
      for (const f of d.fields) {
        const orig = f.value === null || f.value === undefined ? "" : String(f.value);
        if (values[f.key] !== orig) corrections[f.key] = typeof f.value === "number" && values[f.key].trim() !== "" ? Number(values[f.key]) : values[f.key];
      }
      return api.confirmProposal(d.proposal_id, Object.keys(corrections).length ? corrections : undefined);
    },
    onSuccess: (r) => {
      setDone(true);
      setEditing(false);
      const left = undoSecondsLeft(r);
      if (left > 0) startUndo(d.proposal_id, left);
      void qc.invalidateQueries({ queryKey: ["case", caseId] });
    },
  });
  const code = d.scheme ?? scheme;

  return (
    <CardShell icon={ClipboardCheck} title={t("cards.approval.title", { scheme: schemeName(code) })} tone="primary">
      <p>{t("cards.approval.intro")}</p>
      <dl className="kv kv-fill">
        {d.fields.map((f) => (
          <div key={f.key} className="kv-row">
            <dt><label htmlFor={`ap-${d.proposal_id}-${f.key}`}>{fieldLabel(code, f.key) || f.label}</label></dt>
            <dd>
              {editing ? (
                <input id={`ap-${d.proposal_id}-${f.key}`} className="input input-sm" value={values[f.key] ?? ""}
                  onChange={(e) => setValues((v) => ({ ...v, [f.key]: e.target.value }))} />
              ) : (
                <span>{formatValue(f.key, values[f.key] !== String(f.value ?? "") ? values[f.key] : f.value, i18n.language)}</span>
              )}
            </dd>
          </div>
        ))}
      </dl>
      {d.readback && (
        <div className="chat-card-sec">
          <p className="label">{t("cards.approval.readback")}</p>
          <blockquote className="quote">{d.readback}</blockquote>
        </div>
      )}
      <LeftForCitizen items={d.left_for_citizen} />
      {confirm.isError && <Notice tone="danger">{errorMessage(confirm.error, t("cards.approval.failed"))}</Notice>}
      {done ? (
        <p className="ok-line"><CheckCircle2 aria-hidden size={18} /><span>{t("cards.approval.approved")}</span></p>
      ) : (
        <div className="row">
          <Button variant="primary" icon={CheckCircle2} loading={confirm.isPending} onClick={() => confirm.mutate()}>
            {editing ? t("cards.approval.approveCorrected") : t("cards.approval.approve")}
          </Button>
          <Button icon={PencilLine} onClick={() => setEditing((e) => !e)} aria-pressed={editing}>
            {editing ? t("cards.approval.stopEditing") : t("cards.approval.correct")}
          </Button>
        </div>
      )}
    </CardShell>
  );
}

function DraftSavedCard({ d }: { d: DraftSavedCardData }) {
  const { t } = useTranslation();
  const href = portalHref(d.portal_url, PORTAL_URL);
  return (
    <CardShell icon={CheckCircle2} title={t("cards.draft.title")} tone="info">
      <p>{t("cards.draft.body")} <Mono>{d.draft_ref}</Mono></p>
      <LeftForCitizen items={d.left_for_citizen} />
      {href && (
        <a className="btn btn-primary btn-md" href={href} target="_blank" rel="noopener noreferrer">
          <ExternalLink aria-hidden size={18} />
          <span>{t("cards.draft.open")}</span>
          <span className="sr-only"> {t("a11y.newTab")}</span>
        </a>
      )}
      <p className="chat-card-why">{t("cards.draft.onlyDraft")}</p>
    </CardShell>
  );
}

function HoldCard({ reason }: { reason: string }) {
  const { t } = useTranslation();
  return (
    <CardShell icon={PauseCircle} title={t("cards.hold.title")} tone="warning">
      <p>{t("cards.hold.body")}</p>
      {reason && <p className="chat-card-why"><CircleAlert aria-hidden size={14} /> {reason}</p>}
      <p><a href="#hold-panel" className="link">{t("cards.hold.goTo")}</a></p>
    </CardShell>
  );
}

function LinkPortalCard() {
  const { t } = useTranslation();
  const { linkPortal, linking } = useCaseCtx();
  return (
    <CardShell icon={Link2} title={t("cards.link.title")} tone="info">
      <p>{t("portalLink.explain")}</p>
      <Button icon={Link2} loading={linking} onClick={linkPortal}>{t("portalLink.link")}</Button>
    </CardShell>
  );
}

function InfoCard({ text, action }: { text: string; action?: string }) {
  const { t } = useTranslation();
  return (
    <CardShell icon={Info} title={t("cards.info.title")}>
      <p>{text}</p>
      {action === "consent" && <ConsentLink />}
    </CardShell>
  );
}

/** The assistant needs a consent first: open the consent section the message names (citizen profile or client page). */
function ConsentLink() {
  const { t } = useTranslation();
  const { me } = useAuth();
  const { clientId } = useCaseCtx();
  const citizen = me?.role === "citizen";
  return (
    <ButtonLink size="sm" variant="primary" icon={ShieldCheck} to={citizen ? "/my/profile#consent" : `/csc/clients/${clientId}#consent`}>
      {citizen ? t("citizen.consent.give") : t("chat.recordConsent")}
    </ButtonLink>
  );
}

export function ToolChips({ tools }: { tools: { name: string; status: string; summary?: string }[] }) {
  const { t } = useTranslation();
  if (!tools.length) return null;
  return (
    <ul className="tool-chips" aria-label={t("chat.toolsLabel")}>
      {tools.map((x) => (
        <li key={x.name} className={`tool-chip tool-${x.status}`}>
          {x.status === "running" ? <span className="dot-pulse" aria-hidden /> : x.status === "done" ? <CheckCircle2 aria-hidden size={14} /> : x.status === "failed" ? <XCircle aria-hidden size={14} /> : <CircleAlert aria-hidden size={14} />}
          <span>{t(`tools.${x.name}`, { defaultValue: x.name.replace(/_/g, " ") })}</span>
          <Badge tone={x.status === "done" ? "success" : x.status === "failed" ? "danger" : x.status === "human" ? "warning" : "info"} icon={null}>
            {t(`toolStatus.${x.status}`, { defaultValue: x.status })}
          </Badge>
        </li>
      ))}
    </ul>
  );
}
