import { ShieldAlert } from 'lucide-react-native';
import { useTranslation } from 'react-i18next';
import { View } from 'react-native';

import { LanguageSwitcher } from '@/components/LanguageSwitcher';
import { Screen } from '@/components/Screen';
import { AppText, Card, Notice, SectionTitle } from '@/components/ui';
import { colors, space } from '@/theme/tokens';

const FAQ = ['what', 'submit', 'documents', 'voice', 'offline', 'hold', 'privacy'] as const;

export default function Help() {
  const { t } = useTranslation();
  return (
    <Screen>
      <LanguageSwitcher syncToServer={false} />
      <Notice tone="warning" icon={<ShieldAlert color={colors.warning} size={24} />} title={t('help.disclaimerTitle')}>
        {t('help.disclaimer')}
      </Notice>
      <SectionTitle>{t('help.faqTitle')}</SectionTitle>
      <View style={{ gap: space[3] }}>
        {FAQ.map((k) => (
          <Card key={k}>
            <AppText variant="bodyStrong" accessibilityRole="header">
              {t(`help.faq.${k}.q`)}
            </AppText>
            <AppText>{t(`help.faq.${k}.a`)}</AppText>
          </Card>
        ))}
      </View>
      <SectionTitle>{t('help.securityTitle')}</SectionTitle>
      <Card>
        <AppText>{t('help.securityBody')}</AppText>
      </Card>
      <SectionTitle>{t('help.contactTitle')}</SectionTitle>
      <Card>
        <AppText>{t('help.contactBody')}</AppText>
      </Card>
    </Screen>
  );
}
