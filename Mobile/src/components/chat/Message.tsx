import { AlertCircle, CheckCircle2, Clock, Loader, Mic, UserRound } from 'lucide-react-native';
import { useTranslation } from 'react-i18next';
import { StyleSheet, View } from 'react-native';

import type { ChatCard } from '@/lib/api/types';
import type { ToolState } from '@/lib/useChat';
import { colors, radius, space } from '@/theme/tokens';

import { CardRenderer } from '../cards/CardRenderer';
import { AppText } from '../ui';

export function UserBubble({ text, voice, pending }: { text: string; voice?: boolean; pending?: 'queued' | 'transcribing' }) {
  const { t } = useTranslation();
  return (
    <View style={[s.row, { justifyContent: 'flex-end' }]}>
      <View
        style={[s.bubble, s.user]}
        accessible
        accessibilityLabel={`${t('chat.you')}: ${text}${pending ? `. ${t(`chat.${pending}`)}` : ''}`}
      >
        {voice ? (
          <View style={s.meta}>
            <Mic color={colors.primary} size={14} accessibilityElementsHidden />
            <AppText variant="small" color={colors.primary}>
              {t('chat.voiceNote')}
            </AppText>
          </View>
        ) : null}
        <AppText selectable>{text}</AppText>
        {pending ? (
          <View style={s.meta}>
            <Clock color={colors.muted} size={14} accessibilityElementsHidden />
            <AppText variant="small" color={colors.muted}>
              {t(`chat.${pending}`)}
            </AppText>
          </View>
        ) : null}
      </View>
    </View>
  );
}

export function AssistantBubble({
  text,
  cards,
  tools,
  caseId,
  streaming,
}: {
  text: string;
  cards?: ChatCard[];
  tools?: ToolState[];
  caseId?: string | null;
  streaming?: boolean;
}) {
  const { t } = useTranslation();
  return (
    <View style={{ gap: space[2] }}>
      {text || streaming ? (
        <View style={s.row}>
          <View style={[s.bubble, s.assistant]}>
            <AppText variant="label" color={colors.primary}>
              {t('chat.vakriti')}
            </AppText>
            {/* Announce once complete, not per token. */}
            <AppText selectable accessibilityLiveRegion={streaming ? 'none' : 'polite'}>
              {text || (streaming ? t('chat.thinking') : '')}
            </AppText>
          </View>
        </View>
      ) : null}
      {tools && tools.length > 0 ? <ToolChips tools={tools} /> : null}
      {(cards ?? []).map((c, i) => (
        <CardRenderer key={`${c.type}-${i}`} card={c} caseId={caseId} />
      ))}
    </View>
  );
}

function ToolIcon({ status }: { status: ToolState['status'] }) {
  const p = { size: 16, accessibilityElementsHidden: true } as const;
  if (status === 'done') return <CheckCircle2 color={colors.success} {...p} />;
  if (status === 'failed') return <AlertCircle color={colors.danger} {...p} />;
  if (status === 'human') return <UserRound color={colors.warningInk} {...p} />;
  return <Loader color={colors.primary} {...p} />;
}

export function ToolChips({ tools }: { tools: ToolState[] }) {
  const { t } = useTranslation();
  return (
    <View style={s.tools}>
      {tools.map((tool) => {
        const name = t(`tools.${tool.name}`, { defaultValue: tool.summary || tool.name.replace(/_/g, ' ') });
        const state = t(`toolStatus.${tool.status}`);
        return (
          <View key={tool.name} style={s.chip} accessible accessibilityLabel={`${name}: ${state}`}>
            <ToolIcon status={tool.status} />
            <AppText variant="small" style={{ flexShrink: 1 }}>
              {name} · {state}
            </AppText>
          </View>
        );
      })}
    </View>
  );
}

const s = StyleSheet.create({
  row: { flexDirection: 'row' },
  bubble: { maxWidth: '88%', borderRadius: radius.md, paddingHorizontal: space[3], paddingVertical: space[2], gap: space[1] },
  user: { backgroundColor: colors.primaryTint },
  assistant: { backgroundColor: colors.surface, borderWidth: 1, borderColor: colors.line },
  meta: { flexDirection: 'row', alignItems: 'center', gap: space[1] },
  tools: { flexDirection: 'row', flexWrap: 'wrap', gap: space[2] },
  chip: {
    maxWidth: '100%',
    flexDirection: 'row',
    alignItems: 'center',
    gap: space[1],
    backgroundColor: colors.surface2,
    borderRadius: radius.pill,
    paddingHorizontal: 10,
    paddingVertical: 4,
  },
});
