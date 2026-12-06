import { router } from 'expo-router';
import { useTranslation } from 'react-i18next';

import { Screen } from '@/components/Screen';
import { EmptyState } from '@/components/states';
import { Button } from '@/components/ui';

export default function NotFound() {
  const { t } = useTranslation();
  return (
    <Screen>
      <EmptyState
        title={t('errors.notFound')}
        action={<Button kind="secondary" label={t('tabs.home')} onPress={() => router.replace('/')} />}
      />
    </Screen>
  );
}
