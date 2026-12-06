import { useQuery } from '@tanstack/react-query';

import { api } from '@/lib/api/endpoints';
import { pickLocalized, useLang } from '@/lib/i18n';
import { qk } from '@/lib/queryClient';

export function useSchemes() {
  return useQuery({ queryKey: qk.schemes, queryFn: api.schemes, staleTime: 60 * 60_000 });
}

/** Display name for a scheme code in the current language; falls back to the code. */
export function useSchemeName(code: string | null | undefined): string {
  const lang = useLang();
  const { data } = useSchemes();
  if (!code) return '';
  const s = data?.find((x) => x.code === code);
  return s ? pickLocalized(s.display_name, lang) || code : code;
}

export type RuleRef = { id: string; text?: string };

export function normalizeRule(r: string | { id: string; text?: string; reason?: string }): RuleRef {
  if (typeof r === 'string') return { id: r };
  return { id: r.id, text: r.text ?? r.reason };
}

export function normalizeDoc(d: string | { type: string; label?: string }): { type: string; label: string } {
  if (typeof d === 'string') return { type: d, label: d.replace(/^doc_/, '').replace(/_/g, ' ') };
  return { type: d.type, label: d.label ?? d.type.replace(/^doc_/, '').replace(/_/g, ' ') };
}
