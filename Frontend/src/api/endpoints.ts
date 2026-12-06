// Typed client for the contract endpoints the web app uses.
import { request } from "./http";
import { streamSSE } from "./sse";
import type {
  AnalyticsRow, AuditLog, CaseCard, CaseListItem, ChatMessage, Client, ClientDetail, ConfirmResult, Consent, ConsentPurpose,
  Conversation, CscCentre, DevLoginBody, DevLoginResponse, District, DocumentUploadResult, Flag, FlagAction, FlagConversation,
  GroupBy, Hitl, ImportApplyResult, ImportJob, KillSwitchState, Lang, Me, Notification, Overview, Policy, PortalLink, Proposal,
  ProposalPublic, Scheme, SchemeVersions, StaffUser,
} from "./types";

const post = <T>(path: string, json?: unknown) => request<T>(path, { method: "POST", json: json ?? {} });

export const api = {
  // Identity
  devLogin: (body: DevLoginBody) => request<DevLoginResponse>("/api/dev/login", { method: "POST", json: body, noStepUp: true }),
  me: () => request<Me>("/api/me"),
  updateMe: (body: { name?: string; language?: Lang }) => request<Me>("/api/me", { method: "PATCH", json: body }),
  stepUp: (otp_token: string) => request<{ step_up_until: string }>("/api/me/step-up", { method: "POST", json: { otp_token }, noStepUp: true }),

  // Reference data (contract section 7): scoped by role (officers and operators get their own district/centre).
  districts: () => request<District[]>("/api/districts"),
  cscCentres: (district_id?: string) => request<CscCentre[]>("/api/csc-centres", { query: { district_id } }),

  // Schemes and consent
  schemes: () => request<Scheme[]>("/api/schemes"),
  consents: (client_id: string) => request<Consent[]>("/api/consents", { query: { client_id } }),
  setConsent: (body: { client_id: string; purpose: ConsentPurpose; granted: boolean; language: Lang; text_version: string }) =>
    post<Consent>("/api/consents", body),

  // Clients
  clients: (q?: string) => request<Client[]>("/api/clients", { query: { q } }),
  /** district_id is ignored for CSC operators (the backend uses the operator's own district). */
  createClient: (body: { name: string; phone?: string; language: Lang; district_id?: string }) => post<Client>("/api/clients", body),
  client: (id: string) => request<ClientDetail>(`/api/clients/${encodeURIComponent(id)}`),

  // Conversations
  conversations: (client_id: string) => request<Conversation[]>("/api/conversations", { query: { client_id } }),
  createConversation: (body: { client_id?: string; case_id?: string }) => post<Conversation>("/api/conversations", body),
  messages: (id: string, after_seq = 0) => request<ChatMessage[]>(`/api/conversations/${encodeURIComponent(id)}/messages`, { query: { after_seq } }),
  sendMessage: (
    id: string,
    body: { text: string; idempotency_key: string },
    onEvent: (name: string, data: unknown) => void,
    signal?: AbortSignal,
    onStepUp?: () => Promise<boolean>,
  ) => streamSSE(`/api/conversations/${encodeURIComponent(id)}/messages`, { json: body, onEvent, signal, onStepUp }),

  // Cases and documents
  cases: (params: { client_id?: string; status?: string }) => request<CaseListItem[]>("/api/cases", { query: params }),
  /** Not in contract section 5 (kept from the existing backend): creates a case for a client. */
  createCase: (body: { client_id: string; scheme?: string }) => post<CaseCard>("/api/cases", body),
  case: (id: string) => request<CaseCard>(`/api/cases/${encodeURIComponent(id)}`),
  /** Masked audit events: {chain_valid, events}. */
  caseTimeline: (id: string) => request<AuditLog>(`/api/cases/${encodeURIComponent(id)}/timeline`),
  uploadDocument: (caseId: string, file: File, doc_type?: string) => {
    const form = new FormData();
    form.append("file", file);
    if (doc_type) form.append("doc_type", doc_type);
    return request<DocumentUploadResult>(`/api/cases/${encodeURIComponent(caseId)}/documents`, { method: "POST", form });
  },
  proposeDraft: (caseId: string, language?: Lang) =>
    post<Proposal>(`/api/cases/${encodeURIComponent(caseId)}/draft/propose`, language ? { language } : {}),
  confirmProposal: (id: string, corrections?: Record<string, unknown>) =>
    post<ConfirmResult>(`/api/proposals/${encodeURIComponent(id)}/confirm`, { confirmed: true, ...(corrections ? { corrections } : {}) }),
  undoProposal: (id: string) => post<ProposalPublic>(`/api/proposals/${encodeURIComponent(id)}/undo`),
  proposal: (id: string) => request<ProposalPublic>(`/api/proposals/${encodeURIComponent(id)}`),
  clearHold: (caseId: string, note: string) => post<CaseCard>(`/api/cases/${encodeURIComponent(caseId)}/clear-hold`, { note }),

  // Portal links
  startPortalLink: (client_id: string, redirect_uri: string) => post<{ authorize_url: string }>("/api/portal-links/start", { client_id, redirect_uri }),
  completePortalLink: (code: string, state: string) => post<PortalLink>("/api/portal-links/complete", { code, state }),
  portalLinks: (client_id: string) => request<PortalLink[]>("/api/portal-links", { query: { client_id } }),
  removePortalLink: (id: string) => request<PortalLink>(`/api/portal-links/${encodeURIComponent(id)}`, { method: "DELETE" }),

  // Checkpoints and notifications
  hitl: (case_id?: string) => request<Hitl[]>("/api/hitl", { query: { case_id } }),
  resolveHitl: (id: string, resolution: unknown) => post<{ ok: boolean; grievance_sent?: boolean }>(`/api/hitl/${encodeURIComponent(id)}`, { resolution }),
  notifications: (unread?: boolean) => request<Notification[]>("/api/notifications", { query: { unread: unread || undefined } }),
  readNotification: (id: string) => post<Notification>(`/api/notifications/${encodeURIComponent(id)}/read`),

  // WhatsApp import
  startImport: (body: { file: File; client_id: string; date_from?: string; date_to?: string; sender?: string }) => {
    const form = new FormData();
    form.append("file", body.file);
    form.append("client_id", body.client_id);
    if (body.date_from) form.append("date_from", body.date_from);
    if (body.date_to) form.append("date_to", body.date_to);
    if (body.sender) form.append("sender", body.sender);
    form.append("consent_confirmed", "true");
    return request<{ id: string; status: string }>("/api/imports/whatsapp", { method: "POST", form });
  },
  importJob: (id: string) => request<ImportJob>(`/api/imports/${encodeURIComponent(id)}`),
  applyImport: (id: string, body: { item_ids: string[]; case_id?: string; scheme?: string }) =>
    post<ImportApplyResult>(`/api/imports/${encodeURIComponent(id)}/apply`, body),

  // Officer (district_officer scoped to their district; platform_admin everything). Contract sections 5 and 7.
  overview: () => request<Overview>("/api/officer/overview"),
  analytics: (group_by: GroupBy, from?: string, to?: string) => request<AnalyticsRow[]>("/api/officer/analytics", { query: { group_by, from, to } }),
  users: (params: { role?: string; q?: string; status?: string }) => request<StaffUser[]>("/api/officer/users", { query: params }),
  createOperator: (body: { email: string; name?: string; csc_id: string }) => post<StaffUser>("/api/officer/users", { role: "csc_operator", ...body }),
  blockUser: (id: string, reason: string) => post<StaffUser>(`/api/officer/users/${encodeURIComponent(id)}/block`, { reason }),
  unblockUser: (id: string, reason: string) => post<StaffUser>(`/api/officer/users/${encodeURIComponent(id)}/unblock`, { reason }),
  flags: (status: string, kind?: string) => request<Flag[]>("/api/officer/flags", { query: { status, kind } }),
  resolveFlag: (id: string, action: FlagAction, note: string) =>
    post<Flag>(`/api/officer/flags/${encodeURIComponent(id)}/resolve`, { action, note }),
  /** Full conversation behind a flag. Needs a reason (5+ characters); every access is audited. */
  flagConversation: (id: string, reason: string) =>
    request<FlagConversation>(`/api/officer/flags/${encodeURIComponent(id)}/conversation`, { query: { reason } }),
  /** Same items as GET /api/cases, scoped to the officer's district. */
  officerCases: (params: { status?: string; scheme?: string }) => request<CaseListItem[]>("/api/officer/cases", { query: params }),
  policies: () => request<Policy[]>("/api/officer/policies"),
  uploadPolicy: (body: { file: File; title: string; scheme_code?: string }) => {
    const form = new FormData();
    form.append("file", body.file);
    form.append("title", body.title);
    if (body.scheme_code) form.append("scheme_code", body.scheme_code);
    return request<{ id: string; status: string }>("/api/officer/policies", { method: "POST", form });
  },
  policy: (id: string) => request<Policy>(`/api/officer/policies/${encodeURIComponent(id)}`),
  publishPolicy: (id: string) => post<Policy>(`/api/officer/policies/${encodeURIComponent(id)}/publish`),
  schemeVersions: () => request<SchemeVersions[]>("/api/officer/schemes"),
  /** With a case: that case's full chain. Without: the latest events in scope, every chain re-verified. */
  audit: (case_id?: string, limit?: number) => request<AuditLog>("/api/officer/audit", { query: { case_id, limit } }),

  // Platform admin
  createOfficer: (body: { email: string; name?: string; district_id: string }) => post<StaffUser>("/api/admin/officers", body),
  rollbackScheme: (code: string, version: string) =>
    post<SchemeVersions>(`/api/admin/schemes/${encodeURIComponent(code)}/rollback`, { version }),
  killSwitch: () => request<KillSwitchState>("/api/admin/kill-switch"),
  setKillSwitch: (on: boolean, reason?: string) => post<KillSwitchState>("/api/admin/kill-switch", { on, reason: reason ?? "" }),
};
