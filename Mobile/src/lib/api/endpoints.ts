import { request } from './client';
import type {
  AppNotification,
  CaseCard,
  CaseSummary,
  ChatMessage,
  Consent,
  ConsentPurpose,
  Conversation,
  DeviceRegistration,
  DevLoginResponse,
  Me,
  PortalLink,
  PortalLinkStart,
  ProposalResult,
  Scheme,
  TimelineEvent,
  UploadFile,
  UploadResult,
} from './types';

/** Lists may come back bare or wrapped ({items:[...]}) while the backend settles. */
function list<T>(v: unknown): T[] {
  if (Array.isArray(v)) return v as T[];
  if (v && typeof v === 'object') {
    const o = v as Record<string, unknown>;
    for (const k of ['items', 'results', 'data']) if (Array.isArray(o[k])) return o[k] as T[];
  }
  return [];
}

const q = (params: Record<string, string | number | undefined | null>) => {
  const s = Object.entries(params)
    .filter(([, v]) => v !== undefined && v !== null && v !== '')
    .map(([k, v]) => `${encodeURIComponent(k)}=${encodeURIComponent(String(v))}`)
    .join('&');
  return s ? `?${s}` : '';
};

export const api = {
  // Identity
  devLogin: (phone: string, name: string) =>
    request<DevLoginResponse>('/api/dev/login', {
      method: 'POST',
      anonymous: true,
      body: { role: 'citizen', phone, name },
    }),
  me: () => request<Me>('/api/me'),
  updateMe: (patch: { name?: string; language?: string }) => request<Me>('/api/me', { method: 'PATCH', body: patch }),
  registerDevice: (push_token: string, platform: string) =>
    request<DeviceRegistration>('/api/me/devices', { method: 'POST', body: { push_token, platform } }),
  stepUp: (otp_token: string) =>
    request<{ step_up_until: string }>('/api/me/step-up', { method: 'POST', body: { otp_token }, noStepUp: true }),
  deleteMe: () => request<unknown>('/api/me', { method: 'DELETE' }),

  // Schemes and consent
  schemes: async () => list<Scheme>(await request<unknown>('/api/schemes', { anonymous: true })),
  consents: async (client_id: string) => list<Consent>(await request<unknown>(`/api/consents${q({ client_id })}`)),
  setConsent: (c: { client_id: string; purpose: ConsentPurpose; granted: boolean; language: string; text_version: string }) =>
    request<Consent>('/api/consents', { method: 'POST', body: c }),

  // Conversations
  createConversation: (body: { client_id?: string; case_id?: string }) =>
    request<Conversation>('/api/conversations', { method: 'POST', body }),
  conversation: (id: string) => request<Conversation>(`/api/conversations/${encodeURIComponent(id)}`),
  /** client_id is required by the backend. */
  conversations: async (client_id: string) =>
    list<Conversation>(await request<unknown>(`/api/conversations${q({ client_id })}`)),
  messages: async (id: string, after_seq = 0) =>
    list<ChatMessage>(await request<unknown>(`/api/conversations/${encodeURIComponent(id)}/messages${q({ after_seq })}`)),

  // Cases and documents
  /** List items (no portal_draft; ARN at top level). Open a case for the full card. */
  cases: async (client_id?: string, status?: string) =>
    list<CaseSummary>(await request<unknown>(`/api/cases${q({ client_id, status })}`)),
  case: (id: string) => request<CaseCard>(`/api/cases/${encodeURIComponent(id)}`),
  /** Backend answers {chain_valid, events}; a bare list is accepted too. */
  timeline: async (id: string) => {
    const r = await request<unknown>(`/api/cases/${encodeURIComponent(id)}/timeline`);
    if (r && typeof r === 'object' && Array.isArray((r as { events?: unknown }).events)) {
      return (r as { events: TimelineEvent[] }).events;
    }
    return list<TimelineEvent>(r);
  },
  /** Multipart `file` + optional `doc_type`. */
  uploadDocument: (caseId: string, file: UploadFile, docType?: string) => {
    const form = new FormData();
    if ('blob' in file) form.append('file', file.blob, file.name);
    // React Native FormData accepts {uri,name,type} file parts.
    else form.append('file', file as unknown as Blob);
    if (docType) form.append('doc_type', docType);
    return request<UploadResult>(`/api/cases/${encodeURIComponent(caseId)}/documents`, { method: 'POST', form });
  },
  confirmProposal: (id: string, corrections?: Record<string, string>) =>
    request<ProposalResult>(`/api/proposals/${encodeURIComponent(id)}/confirm`, {
      method: 'POST',
      body: corrections && Object.keys(corrections).length ? { confirmed: true, corrections } : { confirmed: true },
    }),
  undoProposal: (id: string) => request<ProposalResult>(`/api/proposals/${encodeURIComponent(id)}/undo`, { method: 'POST' }),

  // Portal links
  portalLinkStart: (client_id: string, redirect_uri: string) =>
    request<PortalLinkStart>('/api/portal-links/start', { method: 'POST', body: { client_id, redirect_uri } }),
  portalLinkComplete: (code: string, state: string) =>
    request<PortalLink>('/api/portal-links/complete', { method: 'POST', body: { code, state } }),
  portalLinks: async (client_id: string) =>
    list<PortalLink>(await request<unknown>(`/api/portal-links${q({ client_id })}`)),
  revokePortalLink: (id: string) => request<PortalLink>(`/api/portal-links/${encodeURIComponent(id)}`, { method: 'DELETE' }),

  // Notifications
  notifications: async (unread = false) =>
    list<AppNotification>(await request<unknown>(`/api/notifications${q({ unread: unread ? 'true' : undefined })}`)),
  markNotificationRead: (id: string) =>
    request<AppNotification>(`/api/notifications/${encodeURIComponent(id)}/read`, { method: 'POST' }),
};
