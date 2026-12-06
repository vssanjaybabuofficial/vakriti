import { router } from 'expo-router';
import { Info, ShieldCheck } from 'lucide-react-native';
import { useTranslation } from 'react-i18next';

import { colors } from '@/theme/tokens';

import { AppText, Button } from '../ui';
import { CardShell } from './CardShell';

export function InfoCard({ data }: { data: { text?: string; action?: string } }) {
  const { t } = useTranslation();
  return (
    <CardShell icon={<Info color={colors.infoInk} size={24} />} title={t('cards.info.title')} tint={colors.infoTint} testID="card-info">
      <AppText>{data.text ?? ''}</AppText>
      {data.action === 'consent' && (
        // the assistant needs a consent first (e.g. portal drafts): open the consent screen, then come back here
        <Button
          label={t('cards.info.consentAction')}
          icon={<ShieldCheck color={colors.onPrimary} size={20} />}
          onPress={() => router.push('/consent?from=chat')}
          testID="card-info-consent"
        />
      )}
    </CardShell>
  );
}
