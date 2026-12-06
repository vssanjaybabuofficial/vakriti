import * as WebBrowser from 'expo-web-browser';
import { CheckSquare, ExternalLink, FileCheck2, Square } from 'lucide-react-native';
import { useTranslation } from 'react-i18next';
import { View } from 'react-native';

import type { DraftSavedCardData } from '@/lib/api/types';
import { colors, space } from '@/theme/tokens';

import { AppText, Button } from '../ui';
import { Bullet, CardShell } from './CardShell';

export function openPortal(url: string) {
  return WebBrowser.openBrowserAsync(url, {
    toolbarColor: '#1F3A5F',
    showTitle: true,
    enableBarCollapsing: true,
  }).catch(() => {});
}

export function LeftForYouList({ items }: { items: string[] }) {
  const { t } = useTranslation();
  if (!items?.length) return null;
  return (
    <View style={{ gap: space[2] }}>
      <AppText variant="label" color={colors.muted}>
        {t('cards.leftForYou')}
      </AppText>
      {items.map((it, i) => (
        <Bullet key={i} icon={<Square color={colors.muted} size={16} accessibilityElementsHidden />}>
          {it}
        </Bullet>
      ))}
    </View>
  );
}

export function DraftSavedCard({ data }: { data: DraftSavedCardData }) {
  const { t } = useTranslation();
  return (
    <CardShell
      icon={<FileCheck2 color={colors.success} size={24} />}
      title={t('cards.draftSaved.title')}
      tint={colors.successTint}
      testID="card-draft-saved"
    >
      <AppText>{t('cards.draftSaved.body')}</AppText>
      <View style={{ flexDirection: 'row', gap: space[2], alignItems: 'center', flexWrap: 'wrap' }}>
        <AppText variant="label" color={colors.muted}>
          {t('cards.draftSaved.ref')}
        </AppText>
        <AppText variant="code" selectable>
          {data.draft_ref}
        </AppText>
      </View>
      <LeftForYouList items={data.left_for_citizen ?? []} />
      <Bullet icon={<CheckSquare color={colors.success} size={16} accessibilityElementsHidden />}>
        {t('cards.draftSaved.neverSubmits')}
      </Bullet>
      {data.portal_url ? (
        <Button
          label={t('common.openPortal')}
          icon={<ExternalLink color={colors.onPrimary} size={20} />}
          hint={t('common.openPortalHint')}
          onPress={() => openPortal(data.portal_url)}
        />
      ) : null}
    </CardShell>
  );
}
