import { router } from 'expo-router';
import { Link2 } from 'lucide-react-native';
import { useTranslation } from 'react-i18next';

import { colors } from '@/theme/tokens';

import { AppText, Button } from '../ui';
import { Bullet, CardShell } from './CardShell';

export function LinkPortalCard() {
  const { t } = useTranslation();
  return (
    <CardShell icon={<Link2 color={colors.primary} size={24} />} title={t('cards.linkPortal.title')} testID="card-link-portal">
      <AppText>{t('cards.linkPortal.body')}</AppText>
      <Bullet>{t('linkPortal.can1')}</Bullet>
      <Bullet>{t('linkPortal.cannot1')}</Bullet>
      <Button
        label={t('cards.linkPortal.action')}
        icon={<Link2 color={colors.onPrimary} size={20} />}
        onPress={() => router.push('/link-portal')}
      />
    </CardShell>
  );
}
