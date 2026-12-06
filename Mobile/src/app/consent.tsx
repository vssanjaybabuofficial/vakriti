import { router, useLocalSearchParams } from 'expo-router';
import { Bell, FileText, MessageCircle, ShieldCheck } from 'lucide-react-native';
import { type ReactNode, useState } from 'react';
import { useTranslation } from 'react-i18next';
import { Switch, View } from 'react-native';

import { LanguageSwitcher } from '@/components/LanguageSwitcher';
import { Screen } from '@/components/Screen';
import { ErrorState, ListSkeleton } from '@/components/states';
import { AppText, Button, Card, Notice } from '@/components/ui';
import type { ConsentPurpose } from '@/lib/api/types';
import { CITIZEN_PURPOSES, useConsents, useSetConsent } from '@/lib/consents';
import { colors, space } from '@/theme/tokens';

const ICONS: Record<string, (c: string) => ReactNode> = {
  assist: (c) => <MessageCircle color={c} size={24} />,
  portal_draft: (c) => <FileText color={c} size={24} />,
  notify: (c) => <Bell color={c} size={24} />,
};

/** Plain-language consent, one switch per purpose. Only "assist" is needed to use the app. */
export default function ConsentScreen() {
  const consents = useConsents();
  if (!consents.clientId || (consents.isPending && !consents.data)) {
    return (
      <Screen>
        <ListSkeleton rows={3} />
      </Screen>
    );
  }
  if (consents.isError) {
    return (
      <Screen>
        <ErrorState error={consents.error} onRetry={() => consents.refetch()} />
      </Screen>
    );
  }

  return <ConsentForm current={consents.state} />;
}

function ConsentForm({ current }: { current: Partial<Record<ConsentPurpose, boolean>> }) {
  const { t } = useTranslation();
  const setConsent = useSetConsent();
  // Opened from a chat that the backend refused with consent_required: go back to that chat.
  const { from } = useLocalSearchParams<{ from?: string }>();
  const [choice, setChoice] = useState<Partial<Record<ConsentPurpose, boolean>>>(current);
  const [error, setError] = useState<string | null>(null);
  const [saving, setSaving] = useState(false);

  const save = async () => {
    if (!choice.assist) {
      setError(t('consent.assistRequired'));
      return;
    }
    setSaving(true);
    setError(null);
    try {
      for (const p of CITIZEN_PURPOSES) {
        const want = !!choice[p];
        if (current[p] !== want) await setConsent.mutateAsync({ purpose: p, granted: want });
      }
      if (from === 'chat' && router.canGoBack()) router.back();
      else router.replace('/home');
    } catch {
      setError(t('consent.saveFailed'));
    } finally {
      setSaving(false);
    }
  };

  return (
    <Screen footer={<Button label={t('consent.save')} onPress={save} loading={saving} />}>
      <LanguageSwitcher />
      <View style={{ flexDirection: 'row', gap: space[2], alignItems: 'center' }}>
        <ShieldCheck color={colors.primary} size={24} accessibilityElementsHidden />
        <AppText variant="title" accessibilityRole="header" style={{ flex: 1 }}>
          {t('consent.heading')}
        </AppText>
      </View>
      <AppText>{t('consent.intro')}</AppText>

      {CITIZEN_PURPOSES.map((p) => {
        const on = !!choice[p];
        return (
          <Card key={p}>
            <View style={{ flexDirection: 'row', gap: space[3], alignItems: 'flex-start' }}>
              <View accessibilityElementsHidden>{ICONS[p](colors.primary)}</View>
              <View style={{ flex: 1, gap: space[1] }}>
                <AppText variant="bodyStrong">{t(`consent.purposes.${p}.title`)}</AppText>
                <AppText color={colors.muted}>{t(`consent.purposes.${p}.body`)}</AppText>
                {p === 'assist' ? (
                  <AppText variant="small" color={colors.muted}>
                    {t('consent.required')}
                  </AppText>
                ) : (
                  <AppText variant="small" color={colors.muted}>
                    {t('consent.optional')}
                  </AppText>
                )}
              </View>
            </View>
            <View style={{ flexDirection: 'row', alignItems: 'center', justifyContent: 'space-between', minHeight: 48 }}>
              <AppText variant="label">{on ? t('consent.yes') : t('consent.no')}</AppText>
              <Switch
                value={on}
                onValueChange={(v) => setChoice((c) => ({ ...c, [p]: v }))}
                accessibilityLabel={t(`consent.purposes.${p}.title`)}
                accessibilityRole="switch"
                accessibilityState={{ checked: on }}
                trackColor={{ true: colors.primary, false: colors.lineStrong }}
                thumbColor={colors.surface}
              />
            </View>
          </Card>
        );
      })}

      <AppText variant="small" color={colors.muted}>
        {t('consent.withdraw')}
      </AppText>
      {error ? <Notice tone="danger">{error}</Notice> : null}
    </Screen>
  );
}
