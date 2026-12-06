import { router, useNavigation } from 'expo-router';
import { Bell, MessageCircle, Mic } from 'lucide-react-native';
import { useLayoutEffect } from 'react';
import { useTranslation } from 'react-i18next';
import { Pressable, StyleSheet, View } from 'react-native';
import { useQueryClient } from '@tanstack/react-query';

import { ApplicationList } from '@/components/ApplicationList';
import { NewLoginNotices } from '@/components/NewLoginNotice';
import { Screen } from '@/components/Screen';
import { AppText, SectionTitle } from '@/components/ui';
import { useAuth } from '@/lib/auth/AuthProvider';
import { useMyCases, useUnreadCount } from '@/lib/hooks';
import { colors, radius, space, TOUCH } from '@/theme/tokens';

function BellButton() {
  const { t } = useTranslation();
  const unread = useUnreadCount();
  const label = unread > 0 ? t('notifications.unreadLabel', { count: unread }) : t('notifications.title');
  return (
    <Pressable
      onPress={() => router.push('/notifications')}
      accessibilityRole="button"
      accessibilityLabel={label}
      style={s.bell}
    >
      <Bell color={colors.primary} size={22} accessibilityElementsHidden />
      <AppText variant="label" color={colors.primary}>
        {unread > 0 ? String(unread > 99 ? '99+' : unread) : t('notifications.short')}
      </AppText>
    </Pressable>
  );
}

export default function Home() {
  const { t } = useTranslation();
  const nav = useNavigation();
  const { me } = useAuth();
  const qc = useQueryClient();
  const cases = useMyCases();

  useLayoutEffect(() => {
    nav.setOptions({ headerRight: () => <BellButton /> });
  }, [nav]);

  return (
    <Screen
      edges={[]}
      refreshing={cases.isRefetching}
      onRefresh={() => {
        qc.invalidateQueries({ queryKey: ['cases'] });
        qc.invalidateQueries({ queryKey: ['notifications'] });
      }}
    >
      <AppText variant="title" accessibilityRole="header">
        {me?.name ? t('home.greetingName', { name: me.name }) : t('home.greeting')}
      </AppText>

      <NewLoginNotices />

      <Pressable
        onPress={() => router.push('/assistant')}
        accessibilityRole="button"
        accessibilityLabel={t('home.askAnything')}
        accessibilityHint={t('home.askHint')}
        style={({ pressed }) => [s.ask, pressed && { backgroundColor: colors.primaryPress }]}
      >
        <View style={s.askIcon}>
          <MessageCircle color={colors.onPrimary} size={28} accessibilityElementsHidden />
        </View>
        <View style={{ flex: 1, gap: space[1] }}>
          <AppText variant="panelTitle" color={colors.onPrimary}>
            {t('home.askAnything')}
          </AppText>
          <AppText color={colors.onPrimary}>{t('home.askBody')}</AppText>
          <View style={{ flexDirection: 'row', alignItems: 'center', gap: space[1] }}>
            <Mic color={colors.onPrimary} size={16} accessibilityElementsHidden />
            <AppText variant="small" color={colors.onPrimary}>
              {t('home.voiceTip')}
            </AppText>
          </View>
        </View>
      </Pressable>

      <SectionTitle>{t('home.myApplications')}</SectionTitle>
      <ApplicationList limit={5} />
    </Screen>
  );
}

const s = StyleSheet.create({
  bell: {
    minHeight: TOUCH,
    minWidth: TOUCH,
    flexDirection: 'row',
    alignItems: 'center',
    gap: space[1],
    paddingHorizontal: space[3],
  },
  ask: {
    backgroundColor: colors.primary,
    borderRadius: radius.md,
    padding: space[4],
    flexDirection: 'row',
    gap: space[3],
    alignItems: 'flex-start',
    minHeight: 96,
  },
  askIcon: { paddingTop: 2 },
});
