import * as Haptics from 'expo-haptics';
import { Check, ClipboardCheck, Pencil } from 'lucide-react-native';
import { createContext, useContext, useState } from 'react';
import { useTranslation } from 'react-i18next';
import { View } from 'react-native';

import { api } from '@/lib/api/endpoints';
import { ApiError } from '@/lib/api/errors';
import type { ApprovalCardData, ProposalResult } from '@/lib/api/types';
import { parseServerDate } from '@/lib/dates';
import { useIsOnline } from '@/lib/offline';
import { useSchemeName } from '@/lib/schemes';
import { colors, space } from '@/theme/tokens';

import { TextField } from '../TextField';
import { AppText, Badge, Button } from '../ui';
import { CardShell } from './CardShell';
import { LeftForYouList } from './DraftSavedCard';

/** Default undo window when the backend does not say (seconds). */
export const DEFAULT_UNDO_SECONDS = 30;

export interface UndoState {
  proposalId: string;
  until: number;
}

/** The chat screen provides this so Undo can sit in a sticky bar that never scrolls away. */
export const UndoContext = createContext<{ undo: UndoState | null; setUndo: (u: UndoState | null) => void } | null>(null);

type Phase = 'review' | 'correcting' | 'sending' | 'approved' | 'error';

/** Backend confirm answers `undo_until` (ISO, set while state is undo_window) and `undo_seconds`. */
export function undoUntilFrom(resp: unknown, now = Date.now()): number {
  const r = (resp ?? {}) as { undo_until?: string | null; undo_window_s?: number; undo_seconds?: number };
  const until = parseServerDate(r.undo_until);
  if (until) return until.getTime();
  const secs = r.undo_window_s ?? r.undo_seconds ?? DEFAULT_UNDO_SECONDS;
  return now + secs * 1000;
}

export function ApprovalCard({ data }: { data: ApprovalCardData }) {
  const { t } = useTranslation();
  const online = useIsOnline();
  const undoCtx = useContext(UndoContext);
  const scheme = useSchemeName(data.scheme);
  const [phase, setPhase] = useState<Phase>('review');
  const [values, setValues] = useState<Record<string, string>>(() =>
    Object.fromEntries((data.fields ?? []).map((f) => [f.key, String(f.value ?? '')])),
  );
  const [error, setError] = useState<string | null>(null);
  // A correction makes the backend supersede this proposal with a new one (new id, awaiting confirmation).
  const [proposalId, setProposalId] = useState(data.proposal_id);
  const [baseline, setBaseline] = useState<Record<string, string>>(values);
  const [corrected, setCorrected] = useState(false);

  const corrections = () =>
    Object.fromEntries((data.fields ?? []).filter((f) => values[f.key] !== baseline[f.key]).map((f) => [f.key, values[f.key]]));

  const approve = async () => {
    setPhase('sending');
    setError(null);
    try {
      const resp: ProposalResult = await api.confirmProposal(proposalId, corrections());
      if (resp?.state === 'awaiting_confirmation') {
        // Corrected: read the new details once more, then approve the new proposal.
        if (resp.id) setProposalId(resp.id);
        setBaseline(values);
        setCorrected(true);
        setPhase('review');
        return;
      }
      setPhase('approved');
      Haptics.notificationAsync(Haptics.NotificationFeedbackType.Success).catch(() => {});
      if (resp?.state !== 'committed') undoCtx?.setUndo({ proposalId: resp?.id ?? proposalId, until: undoUntilFrom(resp) });
    } catch (e) {
      setPhase('error');
      setError(
        !online
          ? t('errors.network')
          : e instanceof ApiError && e.status === 409
            ? t('cards.approval.blocked')
            : t('cards.approval.failed'),
      );
    }
  };

  const correcting = phase === 'correcting';

  return (
    <CardShell
      icon={<ClipboardCheck color={colors.primary} size={24} />}
      title={t('cards.approval.title', { scheme })}
      testID="card-approval"
    >
      <AppText>{t('cards.approval.body')}</AppText>

      <View style={{ gap: space[3] }} accessibilityRole="list">
        {(data.fields ?? []).map((f) =>
          correcting ? (
            <TextField
              key={f.key}
              label={f.label}
              value={values[f.key]}
              onChangeText={(v) => setValues((p) => ({ ...p, [f.key]: v }))}
            />
          ) : (
            <View key={f.key} style={{ gap: 2 }} accessible accessibilityLabel={`${f.label}: ${values[f.key] || t('common.empty')}`}>
              <AppText variant="label" color={colors.muted}>
                {f.label}
              </AppText>
              <AppText variant="bodyStrong" selectable>
                {values[f.key] || '—'}
              </AppText>
            </View>
          ),
        )}
      </View>

      <LeftForYouList items={data.left_for_citizen ?? []} />

      {phase === 'approved' ? (
        <View style={{ gap: space[2] }} accessibilityLiveRegion="polite">
          <Badge tone="success" label={t('cards.approval.approved')} icon={<Check color={colors.success} size={16} />} />
          <AppText color={colors.muted}>{t('cards.approval.approvedBody')}</AppText>
          {!undoCtx ? (
            <Button
              kind="secondary"
              label={t('common.undo')}
              onPress={() => api.undoProposal(proposalId).then(() => setPhase('review')).catch(() => {})}
            />
          ) : null}
        </View>
      ) : (
        <>
          {corrected && phase === 'review' ? (
            <AppText color={colors.muted} accessibilityLiveRegion="polite">
              {t('cards.approval.corrected')}
            </AppText>
          ) : null}
          {error ? (
            <AppText color={colors.danger} accessibilityLiveRegion="polite">
              {error}
            </AppText>
          ) : null}
          <Button
            label={correcting ? t('cards.approval.approveCorrected') : t('cards.approval.approve')}
            icon={<Check color={colors.onPrimary} size={20} />}
            onPress={approve}
            loading={phase === 'sending'}
            hint={t('cards.approval.approveHint')}
          />
          <Button
            kind="secondary"
            label={correcting ? t('cards.approval.doneCorrecting') : t('cards.approval.correct')}
            icon={<Pencil color={colors.primary} size={20} />}
            onPress={() => setPhase(correcting ? 'review' : 'correcting')}
            disabled={phase === 'sending'}
          />
        </>
      )}
    </CardShell>
  );
}
