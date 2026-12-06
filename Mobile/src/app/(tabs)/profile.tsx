import { useQueryClient } from '@tanstack/react-query';
import Constants from 'expo-constants';
import { router } from 'expo-router';
import { CircleHelp, Link2, LogOut, Trash2, Unlink } from 'lucide-react-native';
import { useState } from 'react';
import { useTranslation } from 'react-i18next';
import { Alert, Switch, View } from 'react-native';

import { LanguageSwitcher } from '@/components/LanguageSwitcher';
import { Screen } from '@/components/Screen';
import { ErrorState, ListSkeleton } from '@/components/states';
import { AppText, Button, Card, Notice, SectionTitle } from '@/components/ui';
import { api } from '@/lib/api/endpoints';
import { useAuth } from '@/lib/auth/AuthProvider';
import { CITIZEN_PURPOSES, useConsents, useSetConsent } from '@/lib/consents';
import { formatDate, useLang } from '@/lib/i18n';
import { usePortalLinks } from '@/lib/hooks';
import { colors, space } from '@/theme/tokens';

function ConsentsSection() {
  const { t } = useTranslation();
  const consents = useConsents();
  const setConsent = useSetConsent();
  if (consents.isPending) return <ListSkeleton rows={1} />;
  if (consents.isError) return <ErrorState error={consents.error} onRetry={() => consents.refetch()} />;

  const toggle = (purpose: (typeof CITIZEN_PURPOSES)[number], granted: boolean) => {
    if (!granted && purpose === 'assist') {
      Alert.alert(t('profile.withdrawAssistTitle'), t('profile.withdrawAssistBody'), [
        { text: t('common.cancel'), style: 'cancel' },
        { text: t('profile.withdraw'), style: 'destructive', onPress: () => setConsent.mutate({ purpose, granted }) },
      ]);
      return;
    }
    setConsent.mutate({ purpose, granted });
  };

  return (
    <Card>
      {CITIZEN_PURPOSES.map((p) => {
        const on = !!consents.state[p];
        return (
          <View key={p} style={{ flexDirection: 'row', alignItems: 'center', gap: space[3], minHeight: 48 }}>
            <View style={{ flex: 1 }}>
              <AppText>{t(`consent.purposes.${p}.title`)}</AppText>
              <AppText variant="small" color={colors.muted}>
                {on ? t('consent.yes') : t('consent.no')}
              </AppText>
            </View>
            <Switch
              value={on}
              onValueChange={(v) => toggle(p, v)}
              disabled={setConsent.isPending}
              accessibilityLabel={t(`consent.purposes.${p}.title`)}
              accessibilityRole="switch"
              accessibilityState={{ checked: on, disabled: setConsent.isPending }}
              trackColor={{ true: colors.primary, false: colors.lineStrong }}
              thumbColor={colors.surface}
            />
          </View>
        );
      })}
      {setConsent.isError ? <AppText color={colors.danger}>{t('consent.saveFailed')}</AppText> : null}
    </Card>
  );
}

function PortalSection() {
  const { t } = useTranslation();
  const lang = useLang();
  const links = usePortalLinks();
  const qc = useQueryClient();
  const [busy, setBusy] = useState<string | null>(null);

  if (links.isPending) return <ListSkeleton rows={1} />;
  if (links.isError) return <ErrorState error={links.error} onRetry={() => links.refetch()} />;
  const active = (links.data ?? []).filter((l) => !l.status || l.status === 'active' || l.status === 'paused');

  const revoke = (id: string) =>
    Alert.alert(t('profile.revokeTitle'), t('profile.revokeBody'), [
      { text: t('common.cancel'), style: 'cancel' },
      {
        text: t('profile.revoke'),
        style: 'destructive',
        onPress: async () => {
          setBusy(id);
          try {
            await api.revokePortalLink(id);
            await qc.invalidateQueries({ queryKey: ['portalLinks'] });
          } catch {
            Alert.alert(t('errors.title'), t('errors.generic'));
          } finally {
            setBusy(null);
          }
        },
      },
    ]);

  if (active.length === 0) {
    return (
      <Card>
        <AppText>{t('profile.portalNone')}</AppText>
        <Button
          kind="secondary"
          label={t('cards.linkPortal.action')}
          icon={<Link2 color={colors.primary} size={20} />}
          onPress={() => router.push('/link-portal')}
        />
      </Card>
    );
  }
  return (
    <Card>
      {active.map((l) => (
        <View key={l.id} style={{ gap: space[2] }}>
          <AppText variant="bodyStrong">{t('profile.portalConnected')}</AppText>
          {l.portal_user_ref ? (
            <AppText variant="code" color={colors.muted}>
              {l.portal_user_ref}
            </AppText>
          ) : null}
          {l.created_at ? (
            <AppText variant="small" color={colors.muted}>
              {t('profile.linkedOn', { date: formatDate(l.created_at, lang) })}
            </AppText>
          ) : null}
          {l.status === 'paused' ? <AppText color={colors.warningInk}>{t('security.newLoginPaused')}</AppText> : null}
          <Button
            kind="secondary"
            label={t('profile.revoke')}
            icon={<Unlink color={colors.primary} size={20} />}
            onPress={() => revoke(l.id)}
            loading={busy === l.id}
          />
        </View>
      ))}
    </Card>
  );
}

export default function Profile() {
  const { t } = useTranslation();
  const { me, signOut } = useAuth();
  const [deleting, setDeleting] = useState(false);

  const deleteData = () =>
    Alert.alert(t('profile.deleteTitle'), t('profile.deleteBody'), [
      { text: t('common.cancel'), style: 'cancel' },
      {
        text: t('profile.deleteConfirm'),
        style: 'destructive',
        onPress: async () => {
          setDeleting(true);
          try {
            // Needs a fresh OTP: the client opens the step-up sheet automatically.
            await api.deleteMe();
            await signOut();
          } catch {
            Alert.alert(t('errors.title'), t('profile.deleteFailed'));
          } finally {
            setDeleting(false);
          }
        },
      },
    ]);

  return (
    <Screen edges={[]}>
      <Card>
        <AppText variant="panelTitle" accessibilityRole="header">
          {me?.name || t('profile.noName')}
        </AppText>
        {me?.phone ? <AppText color={colors.muted}>{me.phone}</AppText> : null}
      </Card>

      <SectionTitle>{t('profile.language')}</SectionTitle>
      <LanguageSwitcher />

      <SectionTitle>{t('profile.consents')}</SectionTitle>
      <ConsentsSection />

      <SectionTitle>{t('profile.portal')}</SectionTitle>
      <PortalSection />

      <SectionTitle>{t('profile.more')}</SectionTitle>
      <Button kind="secondary" label={t('help.title')} icon={<CircleHelp color={colors.primary} size={20} />} onPress={() => router.push('/help')} />
      <Button
        kind="secondary"
        label={t('profile.logout')}
        icon={<LogOut color={colors.primary} size={20} />}
        onPress={() =>
          Alert.alert(t('profile.logoutTitle'), t('profile.logoutBody'), [
            { text: t('common.cancel'), style: 'cancel' },
            { text: t('profile.logout'), onPress: () => signOut() },
          ])
        }
      />

      <SectionTitle>{t('profile.deleteSection')}</SectionTitle>
      <Notice tone="danger">{t('profile.deleteExplain')}</Notice>
      <Button
        kind="danger"
        label={t('profile.deleteButton')}
        icon={<Trash2 color={colors.onPrimary} size={20} />}
        onPress={deleteData}
        loading={deleting}
      />

      <AppText variant="small" color={colors.muted} align="center">
        {t('help.disclaimer')} · v{Constants.expoConfig?.version ?? ''}
      </AppText>
    </Screen>
  );
}
