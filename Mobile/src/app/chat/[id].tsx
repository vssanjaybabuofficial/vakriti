import { useLocalSearchParams } from 'expo-router';

import { ChatView } from '@/components/chat/ChatView';

export default function ChatScreen() {
  const { id, caseId } = useLocalSearchParams<{ id: string; caseId?: string }>();
  return <ChatView conversationId={id} caseId={caseId ?? null} />;
}
