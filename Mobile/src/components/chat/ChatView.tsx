import { router } from 'expo-router';
import { Phone, RefreshCw, Send } from 'lucide-react-native';
import { useCallback, useContext, useMemo, useRef, useState } from 'react';
import { useTranslation } from 'react-i18next';
import { FlatList, KeyboardAvoidingView, Platform, StyleSheet, TextInput, View } from 'react-native';
import { useSafeAreaInsets } from 'react-native-safe-area-context';

import { config } from '@/lib/config';
import { useLang } from '@/lib/i18n';
import { useIsOnline } from '@/lib/offline';
import type { ChatCard } from '@/lib/api/types';
import { type ToolState, useChat } from '@/lib/useChat';
import { colors, radius, space, TOUCH } from '@/theme/tokens';
import { textStyleFor } from '@/theme/typography';

import { UndoContext, type UndoState } from '../cards/ApprovalCard';
import { EmptyState, ErrorState, ListSkeleton, OfflineBanner } from '../states';
import { AppText, Button, FontsLoadedContext } from '../ui';
import { UndoBar } from '../UndoBar';
import { AssistantBubble, UserBubble } from './Message';
import { VoiceButton } from './VoiceButton';

type Item =
  | { key: string; kind: 'user'; text: string; voice?: boolean; pending?: 'queued' | 'transcribing' }
  | { key: string; kind: 'assistant'; text: string; cards: ChatCard[]; streaming?: boolean; tools?: ToolState[] }
  | { key: string; kind: 'error'; message: string; code?: string | null; canRetry: boolean };

export function ChatView({ conversationId, caseId, initialText }: { conversationId: string; caseId?: string | null; initialText?: string }) {
  const { t } = useTranslation();
  const lang = useLang();
  const fontsLoaded = useContext(FontsLoadedContext);
  const insets = useSafeAreaInsets();
  const online = useIsOnline();
  const chat = useChat(conversationId);
  const [draft, setDraft] = useState(initialText ?? '');
  const [undo, setUndo] = useState<UndoState | null>(null);
  const listRef = useRef<FlatList<Item>>(null);

  const items = useMemo<Item[]>(() => {
    const out: Item[] = [];
    for (const m of chat.messages) {
      if (m.role === 'user') out.push({ key: `m${m.seq}`, kind: 'user', text: m.text, voice: m.modality === 'voice_note' });
      else if (m.role === 'assistant') out.push({ key: `m${m.seq}`, kind: 'assistant', text: m.text, cards: m.cards ?? [] });
    }
    for (const q of chat.queued) out.push({ key: `q${q.id}`, kind: 'user', text: q.text, pending: 'queued' });
    const live = chat.live;
    if (live) {
      if (live.userText || live.transcribing) {
        out.push({
          key: 'live-user',
          kind: 'user',
          text: live.userText ?? '…',
          voice: live.modality === 'voice_note',
          pending: live.transcribing ? 'transcribing' : undefined,
        });
      }
      if (!live.error || live.text || live.cards.length) {
        out.push({ key: 'live-assistant', kind: 'assistant', text: live.text, cards: live.cards, tools: live.tools, streaming: !live.done && !live.error });
      }
      if (live.error) {
        out.push({ key: 'live-error', kind: 'error', message: live.error, code: live.errorCode, canRetry: !!live.retry && live.errorCode !== 'consent_required' });
      }
    }
    return out;
  }, [chat.messages, chat.queued, chat.live]);

  const send = useCallback(() => {
    const text = draft.trim();
    if (!text) return;
    setDraft('');
    chat.sendText(text);
  }, [draft, chat]);

  const errorText = (code?: string | null) => {
    switch (code) {
      case 'consent_required':
        return t('chat.consentRequired');
      case 'in_progress':
        return t('chat.busy');
      case 'transcription_failed':
      case 'transcription_unavailable':
        return t('chat.voiceFailed');
      case 'rate_limited':
      case 'quota_exceeded':
        return t('errors.tooMany');
      default:
        return t('chat.sendFailed');
    }
  };

  const renderItem = ({ item }: { item: Item }) => {
    if (item.kind === 'user') return <UserBubble text={item.text} voice={item.voice} pending={item.pending} />;
    if (item.kind === 'assistant')
      return <AssistantBubble text={item.text} cards={item.cards} tools={item.tools} caseId={caseId} streaming={item.streaming} />;
    return (
      <View style={s.errorBox} accessibilityRole="alert">
        <AppText color={colors.danger}>{errorText(item.code)}</AppText>
        <View style={{ flexDirection: 'row', gap: space[2], flexWrap: 'wrap' }}>
          {item.code === 'consent_required' ? (
            <Button
              kind="secondary"
              label={t('chat.openConsent')}
              onPress={() => router.push({ pathname: '/consent', params: { from: 'chat' } })}
            />
          ) : null}
          {item.canRetry ? (
            <Button kind="secondary" label={t('common.retry')} icon={<RefreshCw color={colors.primary} size={20} />} onPress={chat.retry} />
          ) : null}
          <Button kind="ghost" label={t('common.dismiss')} onPress={chat.dismissError} />
        </View>
      </View>
    );
  };

  return (
    <UndoContext.Provider value={{ undo, setUndo }}>
      <View style={{ flex: 1, backgroundColor: colors.background }}>
        <OfflineBanner />
        <KeyboardAvoidingView style={{ flex: 1 }} behavior={Platform.OS === 'ios' ? 'padding' : 'height'}>
          {chat.messagesQ.isPending && chat.messages.length === 0 ? (
            <View style={{ padding: space[4] }}>
              <ListSkeleton rows={2} />
            </View>
          ) : chat.messagesQ.isError && chat.messages.length === 0 ? (
            <ErrorState error={chat.messagesQ.error} onRetry={() => chat.messagesQ.refetch()} />
          ) : (
            <FlatList
              ref={listRef}
              data={items}
              keyExtractor={(i) => i.key}
              renderItem={renderItem}
              contentContainerStyle={s.list}
              onContentSizeChange={() => listRef.current?.scrollToEnd({ animated: false })}
              keyboardShouldPersistTaps="handled"
              ListEmptyComponent={<EmptyState title={t('chat.emptyTitle')} body={t('chat.emptyBody')} />}
            />
          )}

          {undo ? <UndoBar undo={undo} onClose={() => setUndo(null)} /> : null}

          <View style={[s.composer, { paddingBottom: space[2] + insets.bottom }]}>
            {!online ? (
              <AppText variant="small" color={colors.muted}>
                {t('chat.offlineHint')}
              </AppText>
            ) : null}
            <View style={s.inputRow}>
              <TextInput
                value={draft}
                onChangeText={setDraft}
                placeholder={t('chat.placeholder')}
                placeholderTextColor={colors.muted}
                accessibilityLabel={t('chat.inputLabel')}
                multiline
                maxLength={2000}
                maxFontSizeMultiplier={2}
                selectionColor={colors.primaryTintStrong}
                cursorColor={colors.primary}
                style={[textStyleFor('body', lang, fontsLoaded), s.input]}
              />
              <Button
                label={t('chat.send')}
                icon={<Send color={colors.onPrimary} size={20} />}
                onPress={send}
                disabled={!draft.trim() || chat.busy}
              />
            </View>
            <View style={s.actions}>
              <VoiceButton onRecorded={(uri) => chat.sendVoice(uri)} disabled={!online || chat.busy} />
              {config.enableLiveVoice && caseId ? (
                <Button
                  kind="ghost"
                  label={t('liveVoice.start')}
                  icon={<Phone color={colors.primary} size={20} />}
                  onPress={() => router.push({ pathname: '/live-voice/[caseId]', params: { caseId } })}
                />
              ) : null}
            </View>
          </View>
        </KeyboardAvoidingView>
      </View>
    </UndoContext.Provider>
  );
}

const s = StyleSheet.create({
  list: { padding: space[4], gap: space[3] },
  composer: {
    backgroundColor: colors.surface,
    borderTopWidth: 1,
    borderTopColor: colors.line,
    paddingHorizontal: space[4],
    paddingTop: space[2],
    gap: space[2],
  },
  inputRow: { flexDirection: 'row', alignItems: 'flex-end', gap: space[2] },
  input: {
    flex: 1,
    minHeight: TOUCH,
    maxHeight: 140,
    borderWidth: 1,
    borderColor: colors.lineStrong,
    borderRadius: radius.sm,
    paddingHorizontal: space[3],
    paddingVertical: space[2],
    color: colors.ink,
  },
  actions: { flexDirection: 'row', alignItems: 'center', gap: space[2], flexWrap: 'wrap' },
  errorBox: { backgroundColor: colors.dangerTint, borderRadius: radius.md, padding: space[3], gap: space[2] },
});
