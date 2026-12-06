import { useQuery, useQueryClient } from '@tanstack/react-query';
import { router, useLocalSearchParams } from 'expo-router';
import { ExternalLink, MessageCircle, Phone } from 'lucide-react-native';
import { useState } from 'react';
import { useTranslation } from 'react-i18next';
import { View } from 'react-native';

import { displayStatus } from '@/components/ApplicationList';
import { openPortal } from '@/components/cards/DraftSavedCard';
import { DocumentUploader } from '@/components/DocumentUploader';
import { Screen } from '@/components/Screen';
import { EmptyState, ErrorState, ListSkeleton } from '@/components/states';
import { StatusBadge } from '@/components/StatusBadge';
import { AppText, Button, Card, Notice, SectionTitle } from '@/components/ui';
import { api } from '@/lib/api/endpoints';
import type { TimelineEvent } from '@/lib/api/types';
import { config } from '@/lib/config';
import { formatDate, pickLocalized, useLang } from '@/lib/i18n';
import { qk } from '@/lib/queryClient';
import { useSchemeName, useSchemes } from '@/lib/schemes';
import { citizenTimeline, eventKind } from '@/lib/timeline';
import { colors, radius, space } from '@/theme/tokens';

const PORTAL_ACTION_STATUSES = new Set(['draft_saved', 'draft', 'query_raised']);

function nextStepKey(status: string): string {
  const known = ['intake', 'eligibility', 'ineligible', 'documents', 'readback', 'on_hold_review', 'draft_saving', 'draft_saved', 'draft', 'submitted', 'under_review', 'query_raised', 'approved', 'completed', 'rejected', 'failed'];
  return known.includes(status) ? `application.next.${status}` : 'application.next.default';
}

function TimelineRow({ e, last }: { e: TimelineEvent; last: boolean }) {
  const { t } = useTranslation();
  const lang = useLang();
  const kind = eventKind(e);
  const text = e.summary ?? e.text ?? t(`timeline.${kind}`, { defaultValue: kind.replace(/[_.]/g, ' ') });
  return (
    <View style={{ flexDirection: 'row', gap: space[3] }}>
      <View style={{ alignItems: 'center', width: 12 }}>
        <View style={{ width: 10, height: 10, borderRadius: 5, backgroundColor: colors.primary, marginTop: 7 }} />
        {!last ? <View style={{ flex: 1, width: 2, backgroundColor: colors.line }} /> : null}
      </View>
      <View style={{ flex: 1, paddingBottom: space[4], gap: 2 }}>
        <AppText>{text}</AppText>
        <AppText variant="small" color={colors.muted}>
          {formatDate(e.ts ?? e.created_at, lang, true)}
        </AppText>
      </View>
    </View>
  );
}

export default function ApplicationDetail() {
  const { t } = useTranslation();
  const lang = useLang();
  const { id } = useLocalSearchParams<{ id: string }>();
  const qc = useQueryClient();
  const [opening, setOpening] = useState(false);
  const caseQ = useQuery({ queryKey: qk.case(id), queryFn: () => api.case(id), enabled: !!id });
  const timelineQ = useQuery({
    queryKey: qk.timeline(id),
    queryFn: async () => citizenTimeline(await api.timeline(id)),
    enabled: !!id,
  });
  const schemes = useSchemes();
  const schemeName = useSchemeName(caseQ.data?.scheme);

  if (caseQ.isPending) {
    return (
      <Screen>
        <ListSkeleton rows={3} />
      </Screen>
    );
  }
  if (caseQ.isError || !caseQ.data) {
    return (
      <Screen>
        <ErrorState error={caseQ.error} onRetry={() => caseQ.refetch()} />
      </Screen>
    );
  }

  const c = caseQ.data;
  const status = displayStatus(c);
  const portal = c.portal_draft;
  const showPortal = !!portal?.portal_url && PORTAL_ACTION_STATUSES.has(status);
  const scheme = schemes.data?.find((s) => s.code === c.scheme);
  const uploaded = new Map((c.documents ?? []).map((d) => [d.doc_type ?? '', d.status]));
  const docs = scheme?.documents ?? [];

  const askAbout = async () => {
    setOpening(true);
    try {
      const conv = await api.createConversation({ case_id: c.id, client_id: c.client_id ?? undefined });
      router.push({ pathname: '/chat/[id]', params: { id: conv.id, caseId: c.id } });
    } catch {
      // ErrorState is not needed here; the button simply stays available.
    } finally {
      setOpening(false);
    }
  };

  return (
    <Screen
      refreshing={caseQ.isRefetching}
      onRefresh={() => {
        qc.invalidateQueries({ queryKey: qk.case(id) });
        qc.invalidateQueries({ queryKey: qk.timeline(id) });
      }}
      footer={
        showPortal ? (
          <Button
            label={t('common.openPortal')}
            icon={<ExternalLink color={colors.onPrimary} size={20} />}
            hint={t('common.openPortalHint')}
            onPress={() => openPortal(portal!.portal_url!)}
          />
        ) : (
          <Button
            label={t('application.ask')}
            icon={<MessageCircle color={colors.onPrimary} size={20} />}
            onPress={askAbout}
            loading={opening}
          />
        )
      }
    >
      <Card>
        <AppText variant="title" accessibilityRole="header">
          {schemeName || t('application.untitled')}
        </AppText>
        <StatusBadge status={status} />
        {portal?.arn ? (
          <View style={{ gap: 2 }}>
            <AppText variant="label" color={colors.muted}>
              {t('application.arn')}
            </AppText>
            <AppText variant="code" selectable>
              {portal.arn}
            </AppText>
          </View>
        ) : null}
        {portal?.draft_ref ? (
          <View style={{ gap: 2 }}>
            <AppText variant="label" color={colors.muted}>
              {t('cards.draftSaved.ref')}
            </AppText>
            <AppText variant="code" selectable>
              {portal.draft_ref}
            </AppText>
          </View>
        ) : null}
        <AppText variant="small" color={colors.muted}>
          {t('application.started', { date: formatDate(c.created_at, lang) })}
        </AppText>
      </Card>

      {/* hold_reason is staff wording (risk signals); citizens get the calm generic text only. */}
      {status === 'on_hold_review' || c.hold_reason ? (
        <Notice tone="warning" title={t('cards.hold.title')}>
          {t('cards.hold.body')}
        </Notice>
      ) : null}

      <Notice tone="info" title={t('application.nextTitle')}>
        {t(nextStepKey(status))}
      </Notice>

      {showPortal ? (
        <Button kind="secondary" label={t('application.ask')} icon={<MessageCircle color={colors.primary} size={20} />} onPress={askAbout} loading={opening} />
      ) : null}
      {config.enableLiveVoice ? (
        <Button
          kind="ghost"
          label={t('liveVoice.start')}
          icon={<Phone color={colors.primary} size={20} />}
          onPress={() => router.push({ pathname: '/live-voice/[caseId]', params: { caseId: c.id } })}
        />
      ) : null}

      {docs.length > 0 && !['submitted', 'under_review', 'approved', 'completed', 'rejected'].includes(status) ? (
        <>
          <SectionTitle>{t('application.documents')}</SectionTitle>
          <Card>
            {docs.map((d, i) => (
              <View key={d.type} style={i > 0 ? { borderTopWidth: 1, borderTopColor: colors.line, paddingTop: space[3] } : null}>
                <DocumentUploader
                  caseId={c.id}
                  docType={d.type}
                  label={`${pickLocalized(d.label, lang) || d.type}${d.required ? '' : ` (${t('common.optional')})`}`}
                  initialStatus={uploaded.get(d.type)}
                />
              </View>
            ))}
          </Card>
        </>
      ) : null}

      <SectionTitle>{t('application.timeline')}</SectionTitle>
      <View style={{ backgroundColor: colors.surface, borderRadius: radius.md, padding: space[4] }}>
        {timelineQ.isPending ? (
          <ListSkeleton rows={2} />
        ) : timelineQ.isError ? (
          <ErrorState error={timelineQ.error} onRetry={() => timelineQ.refetch()} />
        ) : (timelineQ.data ?? []).length === 0 ? (
          <EmptyState title={t('application.timelineEmpty')} />
        ) : (
          (timelineQ.data ?? []).map((e, i, arr) => <TimelineRow key={e.seq != null ? `s${e.seq}` : (e.id ?? `${i}`)} e={e} last={i === arr.length - 1} />)
        )}
      </View>
    </Screen>
  );
}
