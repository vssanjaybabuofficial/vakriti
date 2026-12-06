// Types for the Vakriti backend API (Docs/CONTRACT.md section 5), reconciled with the running backend's
// /openapi.json and the serializers in Backend/app (public_client, case_item, cases.card, public_link,
// public_notification, public_import, Guardian Proposal.public ...).
// Fields marked optional are not guaranteed by the contract; the UI treats them as nice-to-have.

/** Standard API error codes the UI reacts to ({"detail": {"code", "message"}}). */
export const ERROR_CODES = {
  stepUpRequired: "step_up_required",
  consentRequired: "consent_required",
  accountBlocked: "account_blocked",
} as const;

export type Role = "citizen" | "csc_operator" | "district_officer" | "platform_admin";
export type Lang = "en" | "ta" | "hi";
export type I18nText = Partial<Record<Lang, string>>;

export interface Me {
  id: string;
  role: Role;
  name: string | null;
  phone: string | null;
  email: string | null;
  language: Lang | null;
  district_id: string | null;
  csc_id: string | null;
  status: "active" | "blocked" | string;
  self_client_id: string | null;
}

export interface DevLoginBody {
  role: Role;
  email?: string;
  phone?: string;
  name?: string;
  csc_id?: string;
  district_id?: string;
}

export interface DevLoginResponse {
  token: string;
  user: Me;
}

export interface SchemeField {
  key: string;
  type: string;
  required: boolean;
  label: I18nText;
}
export interface SchemeDocument {
  type: string;
  required: boolean;
  label: I18nText;
}
export interface Scheme {
  code: string;
  version: string | number;
  kind: "claim" | "pension" | "certificate" | string;
  display_name: I18nText;
  fee: number;
  fields: SchemeField[];
  documents: SchemeDocument[];
}

export type ConsentPurpose = "assist" | "portal_draft" | "wa_import" | "notify";
export interface Consent {
  id?: string;
  client_id: string;
  purpose: ConsentPurpose;
  granted: boolean;
  language?: Lang | string | null;
  text_version?: string | null;
  granted_by?: string | null;
  created_at?: string | null;
  withdrawn_at?: string | null;
}

export interface Client {
  id: string;
  name: string | null;
  phone: string | null;
  language: Lang | null;
  district_id: string | null;
  csc_id?: string | null;
  owner_user_id?: string | null;
  /** True for a citizen's own "self" client. */
  self?: boolean;
  created_at?: string | null;
  case_count?: number;
}

export type CaseStatus =
  | "intake" | "eligibility" | "ineligible" | "documents" | "readback" | "on_hold_review"
  | "draft_saving" | "draft_saved" | "submitted" | "under_review" | "query_raised"
  | "approved" | "completed" | "rejected" | "failed";

export interface CaseDocument {
  /** Absent on prototype (pre-2.0) cases, whose documents come from documents_by_type. */
  id?: string;
  doc_type: string;
  status: "verified" | "needs_retake" | "unreadable" | string;
  issues?: string[];
  holder_name?: string | null;
  bytes?: number | null;
  pages?: number | null;
  mime?: string | null;
  case_id?: string | null;
  client_id?: string | null;
  created_at?: string | null;
}

export interface FailedRule {
  id: string;
  text?: string;
}

export interface Decision {
  outcome: "eligible" | "ineligible" | "needs_info" | "needs_documents" | string;
  cited_rules: string[];
  failed_rules: (FailedRule | string)[];
  missing_documents: DocRef[];
  missing_facts?: string[];
}

/** One claim-check reason (Backend app/abuse/claim_checks.py Reason.public). Older data may hold plain strings. */
export interface RiskReasonObject {
  kind: string;
  text: string;
  score?: number;
}
export type RiskReason = RiskReasonObject | string;
export interface Risk {
  score: number;
  reasons: RiskReason[];
}

export interface PortalDraft {
  draft_ref: string;
  state?: string;
  arn: string | null;
  status: string | null;
  portal_url: string | null;
}

/** GET /api/cases/{id} (and POST /api/cases). */
export interface CaseCard {
  id: string;
  client_id: string;
  client_name?: string | null;
  scheme: string | null;
  scheme_version?: string | number | null;
  status: CaseStatus | string;
  facts: Record<string, unknown>;
  decision: Decision | null;
  documents: CaseDocument[];
  risk: Risk | null;
  portal_draft: PortalDraft | null;
  hold_reason?: string | null;
  created_at: string | null;
  updated_at?: string | null;
  // Prototype fields the backend keeps on the card.
  arn?: string | null;
  portal_status?: string | null;
  language?: string | null;
  channel?: string | null;
}

/** GET /api/cases and the case summaries inside GET /api/clients/{id}: no facts, decision or documents. */
export interface CaseListItem {
  id: string;
  client_id: string | null;
  client_name?: string | null;
  scheme: string | null;
  scheme_version?: string | number | null;
  status: CaseStatus | string;
  arn?: string | null;
  beneficiary?: string | null;
  risk_score?: number;
  risk?: Risk | null;
  hold_reason?: string | null;
  channel?: string | null;
  csc_id?: string | null;
  district_id?: string | null;
  created_at: string | null;
  updated_at?: string | null;
}

export interface ClientDetail extends Client {
  cases: CaseListItem[];
  documents: CaseDocument[];
  consents: Consent[];
}

export interface Conversation {
  id: string;
  client_id: string | null;
  case_id: string | null;
  created_at?: string | null;
}

export type ChatCardType = "eligibility" | "documents_needed" | "approval" | "draft_saved" | "hold" | "link_portal" | "info";
export interface ChatCard {
  type: ChatCardType | string;
  data: Record<string, unknown>;
}

export interface ChatMessage {
  id?: string;
  seq: number;
  role: "user" | "assistant" | "system";
  modality: "text" | "voice_note" | "live";
  text: string;
  cards: ChatCard[];
  created_at: string;
}

export interface ToolEvent {
  name: string;
  status: "running" | "done" | "human" | "failed";
  summary?: string;
}

/** A document reference: the eligibility chat card sends {type, label}; the case decision sends plain types. */
export type DocRef = string | { type: string; label?: string };

export interface EligibilityCardData {
  scheme: string;
  outcome: string;
  cited_rules: string[];
  failed_rules: (FailedRule | string)[];
  missing_documents: DocRef[];
}
export interface ApprovalCardData {
  proposal_id: string;
  scheme: string;
  fields: { key: string; label: string; value: unknown }[];
  left_for_citizen: string[];
  readback: string;
}
export interface DraftSavedCardData {
  draft_ref: string;
  portal_url: string;
  left_for_citizen: string[];
}

/** POST /api/cases/{id}/draft/propose. */
export interface Proposal {
  proposal_id: string;
  scheme?: string;
  readback: string;
  fields: { key: string; label: string; value: unknown }[];
  left_for_citizen: string[];
}

export type ProposalState = "awaiting_confirmation" | "undo_window" | "committed" | "undone" | "rejected" | "failed" | "superseded" | string;

/** Guardian proposal (GET /api/proposals/{id}, undo, commit). */
export interface ProposalPublic {
  id: string;
  case_id: string;
  action: string;
  changes: Record<string, unknown>;
  readback: string;
  state: ProposalState;
  audience: string;
  left_for_citizen: string[];
}

/** POST /api/proposals/{id}/confirm: the proposal plus the undo window (undo_until is null outside it). */
export interface ConfirmResult extends ProposalPublic {
  undo_seconds: number;
  undo_until: string | null;
}

export interface PortalLink {
  id: string;
  client_id: string;
  portal_user_ref?: string | null;
  /** "paused" while a new-device pause is running; link_status is the stored status. */
  status: "active" | "revoked" | "paused" | string;
  link_status?: string;
  scopes?: string | null;
  linked_at?: string | null;
  paused_until?: string | null;
  revoked_at?: string | null;
}

export interface Hitl {
  id: string;
  case_id: string;
  kind: string;
  audience?: string;
  prompt: string;
  context: Record<string, unknown>;
  created_at?: string;
}

export interface Notification {
  id: string;
  kind: string | null;
  title: string | null;
  body: string | null;
  data?: Record<string, unknown>;
  case_id: string | null;
  client_id?: string | null;
  channels?: string[];
  read: boolean;
  read_at?: string | null;
  created_at: string | null;
}

export type ImportItemKind = "fact" | "document" | "need" | "note";
export interface ImportItem {
  id: string;
  kind: ImportItemKind;
  field?: string;
  value?: unknown;
  doc_type?: string;
  /** Free text for notes (e.g. a voice note's transcript, or "transcription unavailable offline"). */
  text?: string;
  source: { ts: string; sender: string; text?: string; media?: string };
  confidence: number;
  applied: boolean;
  /** Document items: size of the attached media. */
  bytes?: number;
  /** Why an item cannot be used as is (e.g. unreadable media). */
  problem?: string | null;
  /** Voice notes: true when a transcript was made. */
  transcribed?: boolean;
}
export interface ImportJob {
  id: string;
  status: "processing" | "ready" | "failed" | string;
  summary: string | null;
  needs: string[];
  items: ImportItem[];
  client_id?: string;
  case_id?: string | null;
  date_from?: string | null;
  date_to?: string | null;
  sender?: string | null;
  error?: string | null;
  created_at?: string | null;
  expires_at?: string | null;
}

/** POST /api/imports/{id}/apply (contract section 7): a superset of the section-5 {case_id}. */
export interface ImportApplyResult {
  case_id: string;
  applied?: string[];
  /** item id (or field) -> reason it was not applied. */
  rejected?: Record<string, string>;
  documents?: DocumentUploadResult[];
}

/** GET /api/districts (contract section 7). */
export interface District {
  id: string;
  name: string;
  state?: string | null;
}

/** GET /api/csc-centres (contract section 7). */
export interface CscCentre {
  id: string;
  name: string;
  district_id: string;
}

export interface Overview {
  cases_total: number;
  by_status: Record<string, number>;
  by_scheme: Record<string, number>;
  drafts_saved: number;
  submitted: number;
  completed: number;
  on_hold: number;
  active_users_7d: number;
  flags_open: number;
  avg_days_to_submit: number | null;
  /** null = every district (platform admin). */
  district_id?: string | null;
  /** True while the runtime kill switch pauses live voice. */
  live_paused?: boolean;
}

export type GroupBy = "scheme" | "status" | "csc" | "week";
export interface AnalyticsRow {
  key: string;
  count: number;
}

export interface StaffUser {
  id: string;
  role: Role;
  name: string | null;
  email: string | null;
  phone?: string | null;
  csc_id: string | null;
  district_id: string | null;
  status: "active" | "blocked" | string;
  blocked_reason?: string | null;
  created_at?: string;
  last_active_at?: string | null;
}

export type FlagStatus = "open" | "resolved" | "dismissed";
export type FlagAction = "dismiss" | "block" | "hold_cases";
export interface FlagResolution {
  action: FlagAction | string;
  note?: string;
  /** action=block: the blocked user's id. */
  blocked_user?: string;
  /** action=hold_cases: the cases moved to on_hold_review. */
  held_cases?: string[];
}
/** GET /api/officer/flags (contract section 7). */
export interface Flag {
  id: string;
  user_id: string | null;
  user_name?: string | null;
  client_id?: string | null;
  case_id: string | null;
  district_id?: string | null;
  kind: string;
  /** 0-100. */
  score: number;
  reasons: string[];
  excerpt: string;
  status: FlagStatus | string;
  resolution?: FlagResolution | null;
  created_at: string;
  resolved_at?: string | null;
}
/** GET /api/officer/flags/{id}/conversation?reason= (audited access). */
export interface FlagConversation {
  flag_id: string;
  conversation_id: string | null;
  conversations: string[];
  messages: ChatMessage[];
}

export type PolicyStatus = "processing" | "ready" | "published" | "failed";
export interface RuleDiff {
  op: "add" | "change" | "remove";
  rule_id: string;
  before: unknown;
  after: unknown;
}
export interface Policy {
  id: string;
  title: string;
  status: PolicyStatus;
  summary: string | null;
  scheme_code: string | null;
  proposed_version: string | number | null;
  rules_diff: RuleDiff[];
  /** Golden test run; while no version could be drafted it holds only {notes}. */
  golden: { passed?: number; failed?: number; details?: { name: string; passed: boolean; message?: string }[]; notes?: string[] } | null;
  notes?: string[];
  district_id?: string | null;
  created_at?: string | null;
  published_at?: string | null;
}
export interface SchemeVersion {
  version: string;
  status: "active" | "retired" | string;
  /** "yaml" (shipped) or the policy that produced it. */
  source?: string | null;
  created_at?: string | null;
}
/** GET /api/officer/schemes and POST /api/admin/schemes/{code}/rollback. */
export interface SchemeVersions {
  code: string;
  active_version: string;
  versions: SchemeVersion[];
}

/** GET/POST /api/admin/kill-switch (contract section 7). */
export interface KillSwitchState {
  /** Effective state (env VAKRITI_KILL_SWITCH or the runtime switch). */
  kill_switch: boolean;
  runtime_kill_switch: boolean;
  reason: string | null;
  since: string | null;
  last_budget_alert: unknown;
}

export interface AuditEvent {
  seq?: number;
  ts: string;
  actor?: string;
  actor_role?: string;
  /** Event kind; the backend sends it as both `kind` and `action`. */
  action: string;
  kind?: string;
  case_id?: string | null;
  /** Events not on a case chain: user, flag, policy, client, scheme or security. */
  subject_type?: string | null;
  subject_id?: string | null;
  actor_user_id?: string | null;
  /** Masked. */
  payload?: Record<string, unknown>;
  detail?: unknown;
  hash?: string;
}
export interface AuditLog {
  chain_valid: boolean;
  events: AuditEvent[];
}

export interface DocumentUploadResult {
  id: string;
  doc_type: string;
  status: string;
  issues: string[];
  holder_name: string | null;
  bytes: number;
  pages?: number | null;
  mime?: string | null;
}
