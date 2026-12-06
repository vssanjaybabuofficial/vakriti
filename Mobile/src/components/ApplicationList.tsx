import { router } from 'expo-router';
import { ChevronRight } from 'lucide-react-native';
import { useTranslation } from 'react-i18next';
import { View } from 'react-native';

import type { CaseSummary } from '@/lib/api/types';
import { formatDate, useLang } from '@/lib/i18n';
import { useMyCases } from '@/lib/hooks';
import { useSchemeName } from '@/lib/schemes';
import { colors, radius, space } from '@/theme/tokens';

import { EmptyState, ErrorState, ListSkeleton } from './states';
import { StatusBadge } from './StatusBadge';
import { AppText, Button, PressableRow } from './ui';

/** Shows the portal status once a draft exists (submitted, approved...), otherwise the case status. */
export function displayStatus(c: CaseSummary): string {
  return c.portal_draft?.status && c.portal_draft.status !== 'draft' ? c.portal_draft.status : c.status;
}

function Row({ c }: { c: CaseSummary }) {
  const { t } = useTranslation();
  const lang = useLang();
  const scheme = useSchemeName(c.scheme) || t('application.untitled');
  const status = displayStatus(c);
  // List items carry the ARN at top level; the full card nests it in portal_draft.
  const ref = c.arn ?? c.portal_draft?.arn ?? c.portal_draft?.draft_ref;
  return (
    <PressableRow
      onPress={() => router.push({ pathname: '/application/[id]', params: { id: c.id } })}
      label={`${scheme}. ${t(`status.${status}`, { defaultValue: status })}${ref ? `. ${ref}` : ''}`}
      hint={t('application.openHint')}
      style={{ borderRadius: radius.md }}
    >
      <View style={{ flex: 1, gap: space[1] }}>
        <AppText variant="bodyStrong">{scheme}</AppText>
        <StatusBadge status={status} />
        {ref ? (
          <AppText variant="code" color={colors.muted}>
            {ref}
          </AppText>
        ) : null}
        <AppText variant="small" color={colors.muted}>
          {t('application.updated', { date: formatDate(c.updated_at ?? c.created_at, lang) })}
        </AppText>
      </View>
      <ChevronRight color={colors.muted} size={20} accessibilityElementsHidden />
    </PressableRow>
  );
}

export function ApplicationList({ limit }: { limit?: number }) {
  const { t } = useTranslation();
  const q = useMyCases();
  if (q.isPending) return <ListSkeleton rows={2} />;
  if (q.isError && !q.data) return <ErrorState error={q.error} onRetry={() => q.refetch()} />;
  const list = q.data ?? [];
  if (list.length === 0) {
    return (
      <EmptyState
        title={t('applications.emptyTitle')}
        body={t('applications.emptyBody')}
        action={<Button kind="secondary" label={t('home.askAnything')} onPress={() => router.push('/assistant')} />}
      />
    );
  }
  const shown = limit ? list.slice(0, limit) : list;
  return (
    <View style={{ gap: space[2] }}>
      {shown.map((c) => (
        <Row key={c.id} c={c} />
      ))}
      {limit && list.length > limit ? (
        <Button kind="ghost" label={t('applications.seeAll', { count: list.length })} onPress={() => router.push('/applications')} />
      ) : null}
    </View>
  );
}
