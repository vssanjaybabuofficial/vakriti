import * as Haptics from 'expo-haptics';
import { Camera, FileUp } from 'lucide-react-native';
import { useState } from 'react';
import { useTranslation } from 'react-i18next';
import { View } from 'react-native';
import { useQueryClient } from '@tanstack/react-query';

import { ApiError } from '@/lib/api/errors';
import type { UploadResult } from '@/lib/api/types';
import { captureDocumentPhoto, pickDocumentFile, type PickedFile, uploadOrQueue } from '@/lib/documents';
import { useIsOnline } from '@/lib/offline';
import { qk } from '@/lib/queryClient';
import { colors, space } from '@/theme/tokens';

import { AppText, Badge, Button } from './ui';

type State =
  | { kind: 'idle' }
  | { kind: 'working' }
  | { kind: 'done'; result: UploadResult }
  | { kind: 'queued' }
  | { kind: 'error'; message: string };

/** Take photo / Upload PDF for one document type, with the check result shown in words. */
export function DocumentUploader({
  caseId,
  docType,
  label,
  initialStatus,
}: {
  caseId: string | null | undefined;
  docType: string;
  label: string;
  initialStatus?: string;
}) {
  const { t } = useTranslation();
  const online = useIsOnline();
  const qc = useQueryClient();
  const [state, setState] = useState<State>({ kind: 'idle' });

  const run = async (get: () => Promise<PickedFile | null>) => {
    if (!caseId) return;
    try {
      const file = await get();
      if (!file) return;
      setState({ kind: 'working' });
      const out = await uploadOrQueue(caseId, file, docType, online);
      if (out.kind === 'queued') {
        setState({ kind: 'queued' });
        return;
      }
      setState({ kind: 'done', result: out.result });
      qc.invalidateQueries({ queryKey: qk.case(caseId) });
      Haptics.notificationAsync(
        out.result.status === 'verified' ? Haptics.NotificationFeedbackType.Success : Haptics.NotificationFeedbackType.Warning,
      ).catch(() => {});
    } catch (e) {
      const msg =
        e instanceof Error && e.message === 'camera_permission'
          ? t('documents.cameraPermission')
          : e instanceof ApiError && e.status === 413
            ? t('documents.tooLarge')
            : t('documents.uploadFailed');
      setState({ kind: 'error', message: msg });
    }
  };

  const status = state.kind === 'done' ? state.result.status : initialStatus;
  const busy = state.kind === 'working';

  return (
    <View style={{ gap: space[2] }}>
      <View style={{ flexDirection: 'row', alignItems: 'center', gap: space[2], flexWrap: 'wrap' }}>
        <AppText variant="bodyStrong" style={{ flexShrink: 1 }}>
          {label}
        </AppText>
        {status === 'verified' ? <Badge tone="success" label={t('documents.status.verified')} /> : null}
        {status === 'needs_retake' ? <Badge tone="warning" label={t('documents.status.needs_retake')} /> : null}
        {status === 'unreadable' ? <Badge tone="danger" label={t('documents.status.unreadable')} /> : null}
        {state.kind === 'queued' ? <Badge tone="info" label={t('documents.status.queued')} /> : null}
      </View>

      {state.kind === 'done' && state.result.issues?.length ? (
        <View accessibilityLiveRegion="polite">
          {state.result.issues.map((issue, i) => (
            <AppText key={i} variant="small" color={colors.warningInk}>
              {issue}
            </AppText>
          ))}
        </View>
      ) : null}
      {state.kind === 'queued' ? (
        <AppText variant="small" color={colors.muted} accessibilityLiveRegion="polite">
          {t('documents.queuedBody')}
        </AppText>
      ) : null}
      {state.kind === 'error' ? (
        <AppText variant="small" color={colors.danger} accessibilityLiveRegion="polite">
          {state.message}
        </AppText>
      ) : null}
      {!caseId ? (
        <AppText variant="small" color={colors.muted}>
          {t('documents.noCase')}
        </AppText>
      ) : null}

      <View style={{ flexDirection: 'row', gap: space[2], flexWrap: 'wrap' }}>
        <Button
          kind="secondary"
          label={status === 'needs_retake' || status === 'unreadable' ? t('documents.retake') : t('documents.takePhoto')}
          icon={<Camera color={colors.primary} size={20} />}
          onPress={() => run(captureDocumentPhoto)}
          loading={busy}
          disabled={!caseId}
          hint={t('documents.takePhotoHint', { doc: label })}
          style={{ flexGrow: 1 }}
        />
        <Button
          kind="secondary"
          label={t('documents.uploadPdf')}
          icon={<FileUp color={colors.primary} size={20} />}
          onPress={() => run(pickDocumentFile)}
          disabled={!caseId || busy}
          hint={t('documents.uploadPdfHint', { doc: label })}
          style={{ flexGrow: 1 }}
        />
      </View>
    </View>
  );
}
