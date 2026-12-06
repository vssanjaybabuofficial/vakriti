import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';

import { api } from '@/lib/api/endpoints';
import type { Consent, ConsentPurpose } from '@/lib/api/types';
import { useSelfClientId } from '@/lib/auth/AuthProvider';
import { config } from '@/lib/config';
import { serverTime } from '@/lib/dates';
import { currentLanguage } from '@/lib/i18n';
import { qk } from '@/lib/queryClient';

/** Purposes a citizen is asked about in the app (wa_import is CSC-only). */
export const CITIZEN_PURPOSES: ConsentPurpose[] = ['assist', 'portal_draft', 'notify'];

/** Latest decision per purpose (the API may return history). */
export function latestConsents(list: Consent[]): Partial<Record<ConsentPurpose, boolean>> {
  const out: Partial<Record<ConsentPurpose, { granted: boolean; ts: number; i: number }>> = {};
  list.forEach((c, i) => {
    const ts = serverTime(c.created_at);
    const prev = out[c.purpose];
    // A grant later marked withdrawn never counts (backend: granted && withdrawn_at is null).
    const granted = c.granted && !c.withdrawn_at;
    if (!prev || ts > prev.ts || (ts === prev.ts && i > prev.i)) out[c.purpose] = { granted, ts, i };
  });
  return Object.fromEntries(Object.entries(out).map(([k, v]) => [k, v!.granted])) as Partial<Record<ConsentPurpose, boolean>>;
}

export function useConsents() {
  const clientId = useSelfClientId();
  const q = useQuery({
    queryKey: qk.consents(clientId ?? ''),
    queryFn: () => api.consents(clientId!),
    enabled: !!clientId,
  });
  return { ...q, clientId, state: latestConsents(q.data ?? []) };
}

export function useSetConsent() {
  const qc = useQueryClient();
  const clientId = useSelfClientId();
  return useMutation({
    mutationFn: async ({ purpose, granted }: { purpose: ConsentPurpose; granted: boolean }) => {
      if (!clientId) throw new Error('no_client');
      return api.setConsent({
        client_id: clientId,
        purpose,
        granted,
        language: currentLanguage(),
        text_version: config.consentTextVersion,
      });
    },
    onSettled: () => qc.invalidateQueries({ queryKey: qk.consents(clientId ?? '') }),
  });
}
