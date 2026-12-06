import { Info } from 'lucide-react-native';
import { useTranslation } from 'react-i18next';

import { colors } from '@/theme/tokens';

import { AppText } from '../ui';
import { CardShell } from './CardShell';

export function InfoCard({ data }: { data: { text?: string } }) {
  const { t } = useTranslation();
  return (
    <CardShell icon={<Info color={colors.infoInk} size={24} />} title={t('cards.info.title')} tint={colors.infoTint} testID="card-info">
      <AppText>{data.text ?? ''}</AppText>
    </CardShell>
  );
}
