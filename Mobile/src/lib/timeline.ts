import type { TimelineEvent } from '@/lib/api/types';

/**
 * Audit event kinds a citizen sees on Application detail, each with a `timeline.<kind>` string.
 * The backend timeline is the full masked audit log (harness steps, risk checks, typed fields...);
 * internal kinds are left out so the list stays short and calm.
 */
export const CITIZEN_TIMELINE_KINDS = new Set([
  'case_created',
  'scheme_selected',
  'facts_updated',
  'facts_extracted',
  'eligibility_decided',
  'eligibility_checked',
  'document_checked',
  'document_uploaded',
  'document_verified',
  'document_deleted',
  'readback_proposed',
  'readback_corrected',
  'readback_confirmed',
  'readback_rejected',
  'proposal_confirmed',
  'proposal_undone',
  'write_undone',
  'write_committed',
  'draft_saved',
  'draft_failed',
  'application_submitted',
  'submitted',
  'portal_status',
  'status_changed',
  'case_held',
  'hold',
  'hold_cleared',
]);

export function eventKind(e: TimelineEvent): string {
  return e.kind ?? e.action ?? e.type ?? '';
}

/** Known citizen-facing events, newest last, with repeats in a row (e.g. many facts_updated) merged. */
export function citizenTimeline(events: TimelineEvent[]): TimelineEvent[] {
  const out: TimelineEvent[] = [];
  for (const e of events) {
    const kind = eventKind(e);
    // Events with their own text (older/mock shapes) are always shown.
    if (!e.summary && !e.text && !CITIZEN_TIMELINE_KINDS.has(kind)) continue;
    const prev = out[out.length - 1];
    if (prev && !e.summary && !e.text && eventKind(prev) === kind) {
      out[out.length - 1] = e; // keep the latest time
      continue;
    }
    out.push(e);
  }
  return out;
}
