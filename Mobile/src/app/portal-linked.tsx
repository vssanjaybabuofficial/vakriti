import { useQueryClient } from '@tanstack/react-query';
import { router, useLocalSearchParams } from 'expo-router';
import { useEffect, useState } from 'react';
import { useTranslation } from 'react-i18next';

import { Screen } from '@/components/Screen';
import { ListSkeleton } from '@/components/states';
import { AppText, Button, Notice } from '@/components/ui';
import { completePortalLink } from '@/lib/portalLink';

/** Deep link target for vakriti://portal-linked?code=...&state=... (CONTRACT section 4). */
export default function PortalLinked() {
  const { t } = useTranslation();
  const qc = useQueryClient();
  const { code, state, error } = useLocalSearchParams<{ code?: string; state?: string; error?: string }>();
  const invalid = !!error || !code || !state;
  const [status, setResult] = useState<'pending' | 'ok' | 'fail'>('pending');
  const result = invalid ? 'fail' : status;

  useEffect(() => {
    if (!code || !state || error) return;
    completePortalLink(code, state)
      .then(() => qc.invalidateQueries({ queryKey: ['portalLinks'] }))
      .then(() => setResult('ok'))
      .catch(() => setResult('fail'));
  }, [code, state, error, qc]);

  return (
    <Screen footer={<Button label={t('common.done')} onPress={() => router.replace('/profile')} />}>
      {result === 'pending' ? (
        <>
          <AppText>{t('linkPortal.finishing')}</AppText>
          <ListSkeleton rows={1} />
        </>
      ) : result === 'ok' ? (
        <Notice tone="success">{t('linkPortal.success')}</Notice>
      ) : (
        <Notice tone="danger">{error ? t('linkPortal.denied') : t('linkPortal.failed')}</Notice>
      )}
    </Screen>
  );
}
