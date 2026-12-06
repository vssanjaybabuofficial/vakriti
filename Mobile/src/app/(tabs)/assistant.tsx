import { useQuery } from '@tanstack/react-query';

import { ChatView } from '@/components/chat/ChatView';
import { Screen } from '@/components/Screen';
import { ErrorState, ListSkeleton } from '@/components/states';
import { api } from '@/lib/api/endpoints';
import { useSelfClientId } from '@/lib/auth/AuthProvider';
import { serverTime } from '@/lib/dates';
import { useMyCases } from '@/lib/hooks';
import { qk } from '@/lib/queryClient';

/**
 * The general assistant conversation: reuse the latest conversation for my "self" client,
 * or start one. Conversations tied to one application open from Application detail.
 */
export default function AssistantTab() {
  const clientId = useSelfClientId();
  const cases = useMyCases();
  const conv = useQuery({
    queryKey: [...qk.conversations(clientId ?? ''), 'current'],
    enabled: !!clientId,
    staleTime: Infinity,
    queryFn: async () => {
      const list = await api.conversations(clientId!);
      const latest = [...list].sort((a, b) => serverTime(b.created_at) - serverTime(a.created_at))[0];
      return latest ?? (await api.createConversation({ client_id: clientId! }));
    },
  });

  if (!clientId || conv.isPending) {
    return (
      <Screen edges={[]}>
        <ListSkeleton rows={2} />
      </Screen>
    );
  }
  if (conv.isError || !conv.data) {
    return (
      <Screen edges={[]}>
        <ErrorState error={conv.error} onRetry={() => conv.refetch()} />
      </Screen>
    );
  }
  // If the conversation is not tied to a case yet, documents go to my most recent open case.
  const caseId = conv.data.case_id ?? cases.data?.[0]?.id ?? null;
  return <ChatView conversationId={conv.data.id} caseId={caseId} />;
}
