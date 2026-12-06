// Citizen web area: the signed-in citizen's own client record, cases, consents and the "ask the assistant" entry.
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useNavigate } from "react-router-dom";
import { api } from "../../api/endpoints";
import type { CaseListItem, Consent, ConsentPurpose, Lang } from "../../api/types";
import { useAuth } from "../../auth/AuthContext";

/** Purposes a citizen decides for themselves (WhatsApp chat import is a CSC-counter purpose). */
export const CITIZEN_PURPOSES: ConsentPurpose[] = ["assist", "portal_draft", "notify"];

/** Statuses after which a case is finished: "ask the assistant" starts a new one instead of reopening it. */
const FINISHED = new Set(["completed", "rejected", "failed", "ineligible", "approved"]);

export function isOpenCase(c: Pick<CaseListItem, "status">): boolean {
  return !FINISHED.has(String(c.status));
}

export function useSelfClientId(): string | null {
  return useAuth().me?.self_client_id ?? null;
}

export function useMyCases() {
  const clientId = useSelfClientId();
  return useQuery({
    queryKey: ["cases", "mine", clientId],
    enabled: !!clientId,
    queryFn: () => api.cases({ client_id: clientId ?? undefined }),
    refetchInterval: 60_000,
  });
}

/** Latest consent record per purpose (the backend keeps the history). */
export function latestConsents(list: Consent[] | undefined): Partial<Record<ConsentPurpose, Consent>> {
  const out: Partial<Record<ConsentPurpose, Consent>> = {};
  for (const c of list ?? []) {
    const prev = out[c.purpose];
    if (!prev || (c.created_at ?? "") >= (prev.created_at ?? "")) out[c.purpose] = c;
  }
  return out;
}

export function useMyConsents() {
  const clientId = useSelfClientId();
  const q = useQuery({
    queryKey: ["consents", clientId],
    enabled: !!clientId,
    queryFn: () => api.consents(clientId ?? ""),
  });
  const latest = latestConsents(q.data);
  const granted = (p: ConsentPurpose) => !!latest[p]?.granted && !latest[p]?.withdrawn_at;
  return { ...q, clientId, latest, granted };
}

export function useSaveConsents() {
  const clientId = useSelfClientId();
  const qc = useQueryClient();
  return useMutation({
    mutationFn: async (v: { changes: { purpose: ConsentPurpose; granted: boolean }[]; language: Lang }) => {
      for (const c of v.changes) {
        await api.setConsent({ client_id: clientId ?? "", purpose: c.purpose, granted: c.granted, language: v.language, text_version: "v1" });
      }
    },
    onSettled: () => void qc.invalidateQueries({ queryKey: ["consents", clientId] }),
  });
}

/** Opens the assistant: the newest open application, or a new one if there is none (or `fresh` is asked for). */
export function useOpenAssistant() {
  const clientId = useSelfClientId();
  const navigate = useNavigate();
  const qc = useQueryClient();
  return useMutation({
    mutationFn: async (opts?: { fresh?: boolean; scheme?: string }) => {
      if (!opts?.fresh) {
        const cases = await qc.fetchQuery({
          queryKey: ["cases", "mine", clientId],
          queryFn: () => api.cases({ client_id: clientId ?? undefined }),
          staleTime: 5_000,
        });
        const open = cases.find(isOpenCase);
        if (open) return open.id;
      }
      const created = await api.createCase({ client_id: clientId ?? "", scheme: opts?.scheme || undefined });
      void qc.invalidateQueries({ queryKey: ["cases"] });
      return created.id;
    },
    onSuccess: (id) => navigate(`/my/cases/${encodeURIComponent(id)}`),
  });
}
