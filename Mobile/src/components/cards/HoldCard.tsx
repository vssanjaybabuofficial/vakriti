import { PauseCircle } from 'lucide-react-native';
import { useTranslation } from 'react-i18next';

import { colors } from '@/theme/tokens';

import { AppText } from '../ui';
import { Bullet, CardShell } from './CardShell';

/** A hold is not an accusation: plain, calm wording and what happens next. */
export function HoldCard({ data }: { data: { reason?: string } }) {
  const { t } = useTranslation();
  return (
    <CardShell
      icon={<PauseCircle color={colors.warning} size={24} />}
      title={t('cards.hold.title')}
      tint={colors.warningTint}
      testID="card-hold"
    >
      <AppText>{t('cards.hold.body')}</AppText>
      {data.reason ? (
        <AppText color={colors.muted}>
          {t('cards.hold.reasonLabel')} {data.reason}
        </AppText>
      ) : null}
      <Bullet>{t('cards.hold.next1')}</Bullet>
      <Bullet>{t('cards.hold.next2')}</Bullet>
    </CardShell>
  );
}
