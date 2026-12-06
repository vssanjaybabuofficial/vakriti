import NetInfo from '@react-native-community/netinfo';
import { onlineManager, QueryClient } from '@tanstack/react-query';

import { ApiError } from '@/lib/api/errors';

/**
 * Server state lives in memory only. We deliberately do not use a persister:
 * no case, message or profile data is written to disk (the outbox is the exception).
 */
export const queryClient = new QueryClient({
  defaultOptions: {
    queries: {
      staleTime: 30_000,
      gcTime: 10 * 60_000,
      retry: (count, err) => !(err instanceof ApiError && err.isPermanent) && count < 2,
      networkMode: 'online',
    },
    mutations: { networkMode: 'online', retry: false },
  },
});

onlineManager.setEventListener((setOnline) =>
  NetInfo.addEventListener((state) => {
    setOnline(state.isConnected !== false && state.isInternetReachable !== false);
  }),
);

export const qk = {
  me: ['me'] as const,
  consents: (clientId: string) => ['consents', clientId] as const,
  cases: (clientId: string) => ['cases', clientId] as const,
  case: (id: string) => ['case', id] as const,
  timeline: (id: string) => ['timeline', id] as const,
  conversations: (clientId: string) => ['conversations', clientId] as const,
  messages: (id: string) => ['messages', id] as const,
  notifications: ['notifications'] as const,
  portalLinks: (clientId: string) => ['portalLinks', clientId] as const,
  schemes: ['schemes'] as const,
};
