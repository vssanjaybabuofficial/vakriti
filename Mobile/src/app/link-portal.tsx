import { useQueryClient } from '@tanstack/react-query';
import { router } from 'expo-router';
import { CheckCircle2, Link2, ShieldCheck, XCircle } from 'lucide-react-native';
import { useState } from 'react';
import { useTranslation } from 'react-i18next';
import { View } from 'react-native';

import { Bullet } from '@/components/cards/CardShell';
import { Screen } from '@/components/Screen';
import { AppText, Button, Card, Notice } from '@/components/ui';
import { ApiError, isNetworkError, isStepUpError } from '@/lib/api/errors';
import { useSelfClientId } from '@/lib/auth/AuthProvider';
import { linkPortal } from '@/lib/portalLink';
import { colors, space } from '@/theme/tokens';

export default function LinkPortalScreen() {
  const { t } = useTranslation();
  const clientId = useSelfClientId();
  const qc = useQueryClient();
  const [busy, setBusy] = useState(false);
  const [msg, setMsg] = useState<{ tone: 'success' | 'danger' | 'info'; text: string } | null>(null);

  const start = async () => {
    if (!clientId) return;
    setBusy(true);
    setMsg(null);
    try {
      const out = await linkPortal(clientId);
      if (out.kind === 'linked') {
        await qc.invalidateQueries({ queryKey: ['portalLinks'] });
        setMsg({ tone: 'success', text: t('linkPortal.success') });
      } else if (out.kind === 'denied') {
        setMsg({ tone: 'info', text: t('linkPortal.denied') });
      } else {
        setMsg({ tone: 'info', text: t('linkPortal.cancelled') });
      }
    } catch (e) {
      let text = t('linkPortal.failed');
      if (isNetworkError(e)) text = t('errors.network');
      else if (isStepUpError(e)) text = t('linkPortal.needsOtp');
      else if (e instanceof ApiError && e.status === 409) text = t('linkPortal.paused');
      setMsg({ tone: 'danger', text });
    } finally {
      setBusy(false);
    }
  };

  const linked = msg?.tone === 'success';

  return (
    <Screen
      footer={
        linked ? (
          <Button label={t('common.done')} onPress={() => (router.canGoBack() ? router.back() : router.replace('/home'))} />
        ) : (
          <Button label={t('cards.linkPortal.action')} icon={<Link2 color={colors.onPrimary} size={20} />} onPress={start} loading={busy} />
        )
      }
    >
      <AppText variant="title" accessibilityRole="header">
        {t('linkPortal.heading')}
      </AppText>
      <AppText>{t('linkPortal.intro')}</AppText>
      <Card>
        <AppText variant="bodyStrong">{t('linkPortal.canTitle')}</AppText>
        <Bullet icon={<CheckCircle2 color={colors.success} size={16} />}>{t('linkPortal.can1')}</Bullet>
        <Bullet icon={<CheckCircle2 color={colors.success} size={16} />}>{t('linkPortal.can2')}</Bullet>
        <AppText variant="bodyStrong" style={{ marginTop: space[2] }}>
          {t('linkPortal.cannotTitle')}
        </AppText>
        <Bullet icon={<XCircle color={colors.danger} size={16} />}>{t('linkPortal.cannot1')}</Bullet>
        <Bullet icon={<XCircle color={colors.danger} size={16} />}>{t('linkPortal.cannot2')}</Bullet>
      </Card>
      <View style={{ flexDirection: 'row', gap: space[2], alignItems: 'flex-start' }}>
        <ShieldCheck color={colors.primary} size={20} accessibilityElementsHidden />
        <AppText variant="small" color={colors.muted} style={{ flex: 1 }}>
          {t('linkPortal.otpNote')}
        </AppText>
      </View>
      <AppText variant="small" color={colors.muted}>
        {t('linkPortal.revokeNote')}
      </AppText>
      {msg ? (
        <View accessibilityLiveRegion="polite">
          <Notice tone={msg.tone}>{msg.text}</Notice>
        </View>
      ) : null}
    </Screen>
  );
}
