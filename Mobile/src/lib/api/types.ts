/**
 * Types for the Vakriti backend API, written from Docs/CONTRACT.md section 5 and checked
 * against the live backend (Backend/app/api/*.py, /openapi.json) on 2026-12-06.
 * Fields not listed in the contract are optional and read defensively.
 *
 * Note: some backend timestamps come back without a timezone (SQLite rows). They are UTC;
 * read them with `parseServerDate` from '@/lib/dates'.
 */

export type Localized = { en?: string; ta?: string; hi?: string };

export type Role = 'citizen' | 'csc_operator' | 'district_officer' | 'platform_admin';

export interface Me {
  id: string;
  role: Role;
  name: string | null;
  phone: string | null;
  email?: string | null;
  language: string | null;
  district_id?: string | null;
  csc_id?: string | null;
  status: string;
  self_client_id: string | null;
}

export interface DevLoginResponse {
  token: string;
  user: Partial<Me> & { id: string };
}

export type ConsentPurpose = 'assist' | 'portal_draft' | 'wa_import' | 'notify';

export interface Consent {
  id?: string;
  client_id: string;
  purpose: ConsentPurpose;
  granted: boolean;
  language?: string;
  text_version?: string;
  granted_by?: string | null;
  created_at?: string;
  /** Set on earlier grants when the purpose is withdrawn. A withdrawn row never counts as granted. */
  withdrawn_at?: string | null;
}

export interface SchemeField {
  key: string;
  type: string;
  required: boolean;
  label: Localized;
}

export interface Scheme {
  code: string;
  version: string | number;
  kind: string;
  display_name: Localized;
  fee: number;
  fields: SchemeField[];
  documents: { type: string; required: boolean; label: Localized }[];
}

export type CaseStatus =
  | 'intake'
  | 'eligibility'
  | 'ineligible'
  | 'documents'
  | 'readback'
  | 'on_hold_review'
  | 'draft_saving'
  | 'draft_saved'
  | 'submitted'
  | 'under_review'
  | 'query_raised'
  | 'approved'
  | 'completed'
  | 'rejected'
  | 'failed';

export interface PortalDraft {
  draft_ref: string;
  state?: string;
  arn: string | null;
  status: string | null;
  portal_url: string | null;
}

export type DocumentStatus = 'verified' | 'needs_retake' | 'unreadable' | 'check_unavailable';

export interface CaseDocument {
  id?: string;
  doc_type: string | null;
  status: DocumentStatus | string;
  issues?: string[];
  holder_name?: string | null;
  bytes?: number;
  pages?: number | null;
  mime?: string | null;
  case_id?: string | null;
  client_id?: string | null;
  created_at?: string | null;
}

/** One reason behind a case's risk score (backend abuse/claim_checks Reason.public()). */
export interface RiskReason {
  kind: string;
  text: string;
  score?: number;
}

export interface CaseRisk {
  score: number;
  /** Objects from the live backend; plain strings are accepted from older builds. */
  reasons: (RiskReason | string)[];
}

/** Item of GET /api/cases. Has no portal_draft; the ARN (once submitted) is top level. */
export interface CaseSummary {
  id: string;
  client_id: string | null;
  client_name?: string | null;
  scheme: string | null;
  scheme_version?: string | number | null;
  status: CaseStatus | string;
  arn?: string | null;
  beneficiary?: string | null;
  risk_score?: number;
  risk?: CaseRisk | null;
  /** Only set while status is on_hold_review. Staff wording; the app shows its own calm text. */
  hold_reason?: string | null;
  channel?: string | null;
  portal_draft?: PortalDraft | null;
  created_at: string | null;
  updated_at?: string | null;
}

/** GET /api/cases/{id} ("case card"). */
export interface CaseCard extends CaseSummary {
  facts?: Record<string, unknown>;
  decision?: EligibilityDecision | null;
  documents?: CaseDocument[];
  risk?: CaseRisk | null;
  portal_draft: PortalDraft | null;
  language?: string | null;
  portal_status?: string | null;
}

export interface EligibilityDecision {
  scheme: string;
  version?: string;
  outcome: 'eligible' | 'ineligible' | 'needs_info' | string;
  cited_rules: string[];
  failed_rules: { id: string; text?: string; detail?: string }[];
  missing_facts?: string[];
  missing_documents?: string[];
}

/** One masked audit event of GET /api/cases/{id}/timeline ({chain_valid, events}). */
export interface TimelineEvent {
  seq?: number;
  ts?: string;
  kind?: string;
  action?: string;
  actor?: string;
  case_id?: string;
  payload?: Record<string, unknown>;
  // Older/mock shapes
  id?: string;
  created_at?: string;
  type?: string;
  summary?: string;
  text?: string;
}

export interface TimelineResponse {
  chain_valid?: boolean;
  events: TimelineEvent[];
}

export interface Conversation {
  id: string;
  client_id: string;
  case_id: string | null;
  created_at?: string;
}

export type MessageRole = 'user' | 'assistant' | 'system';

export interface ChatMessage {
  id?: string;
  seq: number;
  role: MessageRole;
  modality: 'text' | 'voice_note' | 'live';
  text: string;
  cards: ChatCard[];
  created_at: string;
}

// ---- Cards ------------------------------------------------------------------

export interface EligibilityCardData {
  scheme: string;
  outcome: 'eligible' | 'ineligible' | 'needs_info' | string;
  cited_rules: (string | { id: string; text?: string })[];
  failed_rules: (string | { id: string; text?: string; detail?: string; reason?: string })[];
  missing_documents: (string | { type: string; label?: string })[];
}

export interface DocumentsNeededCardData {
  documents: { type: string; label: string }[];
  case_id?: string;
}

export interface ApprovalCardData {
  proposal_id: string;
  scheme: string;
  fields: { key: string; label: string; value: string }[];
  left_for_citizen: string[];
  readback: string;
  /** Older builds: a final-submit read-back with no fields. */
  mode?: string;
}

export interface DraftSavedCardData {
  draft_ref: string;
  portal_url: string;
  left_for_citizen: string[];
}

export type ChatCard =
  | { type: 'eligibility'; data: EligibilityCardData }
  | { type: 'documents_needed'; data: DocumentsNeededCardData }
  | { type: 'approval'; data: ApprovalCardData }
  | { type: 'draft_saved'; data: DraftSavedCardData }
  | { type: 'hold'; data: { reason: string } }
  | { type: 'link_portal'; data: Record<string, never> | Record<string, unknown> }
  | { type: 'info'; data: { text: string } };

export type ChatCardType = ChatCard['type'];

// ---- SSE events ---------------------------------------------------------------

export type ToolStatus = 'running' | 'done' | 'human' | 'failed';

export type StreamEvent =
  | { event: 'user_message'; data: ChatMessage }
  | { event: 'transcript'; data: { text: string; language?: string } }
  | { event: 'delta'; data: { text: string } }
  | { event: 'tool'; data: { name: string; status: ToolStatus; summary?: string } }
  | { event: 'card'; data: ChatCard }
  | { event: 'done'; data: { message: ChatMessage; replayed?: boolean } }
  | { event: 'error'; data: { code: StreamErrorCode | string; message: string } };

/**
 * `error` event codes seen on the live backend. consent_required arrives as an SSE event with
 * HTTP 200 (not as an HTTP error), so the chat must route to the consent screen itself.
 */
export type StreamErrorCode =
  | 'consent_required'
  | 'in_progress'
  | 'assistant_failed'
  | 'transcription_failed'
  | 'transcription_unavailable';

/** Standard API error codes (`{detail:{code,message}}`) the app reacts to. */
export const ErrorCodes = {
  stepUpRequired: 'step_up_required',
  stepUpFailed: 'step_up_failed',
  consentRequired: 'consent_required',
  accountBlocked: 'account_blocked',
  unauthenticated: 'unauthenticated',
  rateLimited: 'rate_limited',
  quotaExceeded: 'quota_exceeded',
  validation: 'validation_error',
} as const;

// ---- Documents, portal links, notifications ---------------------------------------

export interface UploadResult {
  id: string;
  doc_type: string | null;
  status: DocumentStatus | string;
  issues: string[];
  holder_name: string | null;
  bytes: number;
  pages?: number | null;
  mime?: string | null;
  case_id?: string | null;
  client_id?: string | null;
  created_at?: string | null;
}

/** RN file part ({uri,name,type}) or a real Blob/File (expo-file-system File, web, Node tests). */
export type UploadFile = { uri: string; name: string; type: string } | { blob: Blob; name: string };

/**
 * `status` is pending | active | paused | revoked | failed. "paused" is derived: the link is active
 * but paused for 24 h after a new-device login (`link_status` keeps the stored value).
 */
export interface PortalLink {
  id: string;
  client_id: string;
  status?: 'pending' | 'active' | 'paused' | 'revoked' | 'failed' | string;
  link_status?: string;
  scopes?: string | null;
  portal_user_ref?: string | null;
  linked_at?: string | null;
  paused_until?: string | null;
  revoked_at?: string | null;
  created_at?: string;
}

export interface PortalLinkStart {
  authorize_url: string;
  link_id?: string;
}

/** Response of POST /api/proposals/{id}/confirm. */
export interface ProposalResult {
  id: string;
  case_id: string;
  action: string;
  state: 'awaiting_confirmation' | 'undo_window' | 'committed' | 'undone' | 'rejected' | 'superseded' | 'failed' | string;
  readback?: string;
  audience?: string;
  left_for_citizen?: string[];
  changes?: Record<string, unknown>;
  undo_seconds?: number;
  /** ISO time the undo window closes; null unless state is undo_window. */
  undo_until?: string | null;
}

export interface DeviceRegistration {
  id: string;
  new_device: boolean;
  portal_links_paused?: number;
}

/** Known notification kinds. `new_device_login` drives the "New login" security notice. */
export type NotificationKind = 'new_device_login' | string;

export interface AppNotification {
  id: string;
  kind?: NotificationKind;
  /** Older/mock builds. */
  type?: string;
  title?: string;
  body?: string;
  text?: string;
  case_id?: string | null;
  client_id?: string | null;
  data?: Record<string, unknown>;
  channels?: string[];
  read?: boolean;
  read_at?: string | null;
  created_at: string;
}

export interface ApiErrorBody {
  /** FastAPI validation errors (422) come back as an array. */
  detail?: { code?: string; message?: string } | string | { msg?: string; loc?: unknown[] }[];
}
