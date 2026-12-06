import { router } from 'expo-router';
import { CircleHelp, ShieldOff } from 'lucide-react-native';
import { useTranslation } from 'react-i18next';
import { View } from 'react-native';

import { LanguageSwitcher } from '@/components/LanguageSwitcher';
import { Screen } from '@/components/Screen';
import { AppText, Button, Card, Notice, SectionTitle } from '@/components/ui';
import { useAuth } from '@/lib/auth/AuthProvider';
import { colors, space } from '@/theme/tokens';

const STEPS = ['appeal1', 'appeal2', 'appeal3'] as const;

/**
 * Shown when the backend answers 403 `account_blocked` (an officer blocked this account).
 * Explains, calmly, how to ask for a review. The session is already cleared.
 */
export default function BlockedScreen() {
  const { t } = useTranslation();
  const { blockedMessage, signOut } = useAuth();
  return (
    <Screen
      edges={['top', 'bottom']}
      footer={<Button kind="secondary" label={t('blocked.otherNumber')} onPress={() => signOut()} />}
    >
      <LanguageSwitcher syncToServer={false} />
      <View style={{ flexDirection: 'row', gap: space[2], alignItems: 'center', marginTop: space[4] }}>
        <ShieldOff color={colors.warning} size={28} accessibilityElementsHidden />
        <AppText variant="title" accessibilityRole="header" style={{ flex: 1 }}>
          {t('blocked.title')}
        </AppText>
      </View>
      <Notice tone="warning">{t('blocked.body')}</Notice>

      <SectionTitle>{t('blocked.appealTitle')}</SectionTitle>
      <Card>
        {STEPS.map((k, i) => (
          <View key={k} style={{ flexDirection: 'row', gap: space[3] }} accessible accessibilityLabel={`${i + 1}. ${t(`blocked.${k}`)}`}>
            <AppText variant="bodyStrong" color={colors.primary}>
              {`${i + 1}.`}
            </AppText>
            <AppText style={{ flex: 1 }}>{t(`blocked.${k}`)}</AppText>
          </View>
        ))}
      </Card>

      {blockedMessage ? (
        <View style={{ gap: space[1] }}>
          <AppText variant="label" color={colors.muted}>
            {t('blocked.reasonLabel')}
          </AppText>
          <AppText color={colors.muted}>{blockedMessage}</AppText>
        </View>
      ) : null}

      <Button
        kind="ghost"
        label={t('blocked.help')}
        icon={<CircleHelp color={colors.primary} size={20} />}
        onPress={() => router.push('/help')}
      />
    </Screen>
  );
}
