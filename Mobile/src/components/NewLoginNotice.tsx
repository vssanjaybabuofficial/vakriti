import { router } from 'expo-router';
import { ShieldAlert } from 'lucide-react-native';
import { useTranslation } from 'react-i18next';
import { View } from 'react-native';

import type { AppNotification } from '@/lib/api/types';
import { formatDate, useLang } from '@/lib/i18n';
import { useMarkRead, useNotifications } from '@/lib/hooks';
import { isNewLoginNotice, isUnread } from '@/lib/push';
import { colors, space } from '@/theme/tokens';

import { AppText, Button, Notice } from './ui';

/**
 * "New login on your account" (plan M18). Shown at the top of Home until the person says
 * it was them. Portal links are paused for 24 h by the backend after a new-device login.
 */
export function NewLoginNotice({ n }: { n: AppNotification }) {
  const { t } = useTranslation();
  const lang = useLang();
  const mark = useMarkRead();
  return (
    <Notice tone="warning" icon={<ShieldAlert color={colors.warning} size={24} />} title={t('security.newLoginTitle')}>
      <View style={{ gap: space[2] }}>
        <AppText>{n.body || n.text || t('security.newLoginBody')}</AppText>
        <AppText variant="small" color={colors.muted}>
          {formatDate(n.created_at, lang, true)}
        </AppText>
        <AppText variant="small">{t('security.newLoginPaused')}</AppText>
        <View style={{ flexDirection: 'row', gap: space[2], flexWrap: 'wrap' }}>
          <Button kind="secondary" label={t('security.itWasMe')} onPress={() => mark.mutate(n.id)} loading={mark.isPending} />
          <Button kind="ghost" label={t('security.notMe')} onPress={() => router.push('/help')} />
        </View>
      </View>
    </Notice>
  );
}

export function NewLoginNotices() {
  const { data } = useNotifications();
  const list = (data ?? []).filter((n) => isNewLoginNotice(n) && isUnread(n));
  if (!list.length) return null;
  return <NewLoginNotice n={list[0]} />;
}
