import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';

import { api } from '@/lib/api/endpoints';
import type { CaseSummary } from '@/lib/api/types';
import { serverTime } from '@/lib/dates';
import { useSelfClientId } from '@/lib/auth/AuthProvider';
import { isUnread } from '@/lib/push';
import { qk } from '@/lib/queryClient';

export function useMyCases() {
  const clientId = useSelfClientId();
  return useQuery({
    queryKey: qk.cases(clientId ?? ''),
    queryFn: () => api.cases(clientId!),
    enabled: !!clientId,
    select: (list: CaseSummary[]) =>
      [...list].sort((a, b) => serverTime(b.updated_at ?? b.created_at) - serverTime(a.updated_at ?? a.created_at)),
  });
}

export function useNotifications() {
  return useQuery({
    queryKey: qk.notifications,
    queryFn: () => api.notifications(),
    // Push (FCM) refreshes this instantly; polling covers Demo builds without FCM.
    refetchInterval: 60_000,
  });
}

export function useUnreadCount(): number {
  const { data } = useNotifications();
  return (data ?? []).filter(isUnread).length;
}

export function useMarkRead() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (id: string) => api.markNotificationRead(id),
    onSettled: () => qc.invalidateQueries({ queryKey: qk.notifications }),
  });
}

export function usePortalLinks() {
  const clientId = useSelfClientId();
  return useQuery({
    queryKey: qk.portalLinks(clientId ?? ''),
    queryFn: () => api.portalLinks(clientId!),
    enabled: !!clientId,
  });
}
