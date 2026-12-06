import { router } from 'expo-router';
import { Bell, ShieldAlert } from 'lucide-react-native';
import { useTranslation } from 'react-i18next';
import { View } from 'react-native';

import { NewLoginNotice } from '@/components/NewLoginNotice';
import { Screen } from '@/components/Screen';
import { EmptyState, ErrorState, ListSkeleton } from '@/components/states';
import { AppText, Badge, PressableRow } from '@/components/ui';
import type { AppNotification } from '@/lib/api/types';
import { serverTime } from '@/lib/dates';
import { formatDate, useLang } from '@/lib/i18n';
import { useMarkRead, useNotifications } from '@/lib/hooks';
import { isNewLoginNotice, isUnread, notificationText } from '@/lib/push';
import { colors, radius, space } from '@/theme/tokens';

function Row({ n }: { n: AppNotification }) {
  const { t } = useTranslation();
  const lang = useLang();
  const mark = useMarkRead();
  const unread = isUnread(n);
  const text = notificationText(n);
  const title = text.title || (text.body ? '' : t('notifications.fallback'));
  const body = text.body;
  const security = isNewLoginNotice(n);
  return (
    <PressableRow
      label={`${unread ? `${t('notifications.unread')}. ` : ''}${title} ${body}`}
      onPress={() => {
        if (unread) mark.mutate(n.id);
        if (n.case_id) router.push({ pathname: '/application/[id]', params: { id: n.case_id } });
      }}
      style={{ borderRadius: radius.md, alignItems: 'flex-start' }}
    >
      {security ? (
        <ShieldAlert color={colors.warning} size={22} accessibilityElementsHidden />
      ) : (
        <Bell color={unread ? colors.primary : colors.muted} size={22} accessibilityElementsHidden />
      )}
      <View style={{ flex: 1, gap: 2 }}>
        {unread ? <Badge tone="primary" label={t('notifications.unread')} /> : null}
        {title ? <AppText variant="bodyStrong">{title}</AppText> : null}
        {body ? <AppText>{body}</AppText> : null}
        <AppText variant="small" color={colors.muted}>
          {formatDate(n.created_at, lang, true)}
        </AppText>
      </View>
    </PressableRow>
  );
}

export default function NotificationsScreen() {
  const { t } = useTranslation();
  const q = useNotifications();
  const list = [...(q.data ?? [])].sort((a, b) => serverTime(b.created_at) - serverTime(a.created_at));
  const security = list.find((n) => isNewLoginNotice(n) && isUnread(n));

  return (
    <Screen refreshing={q.isRefetching} onRefresh={() => q.refetch()}>
      {security ? <NewLoginNotice n={security} /> : null}
      {q.isPending ? (
        <ListSkeleton rows={3} />
      ) : q.isError && !q.data ? (
        <ErrorState error={q.error} onRetry={() => q.refetch()} />
      ) : list.length === 0 ? (
        <EmptyState title={t('notifications.emptyTitle')} body={t('notifications.emptyBody')} />
      ) : (
        <View style={{ gap: space[2] }}>
          {list.map((n) => (
            <Row key={n.id} n={n} />
          ))}
        </View>
      )}
    </Screen>
  );
}
