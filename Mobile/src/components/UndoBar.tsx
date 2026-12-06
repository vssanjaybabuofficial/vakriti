import { Undo2 } from 'lucide-react-native';
import { useEffect, useState } from 'react';
import { useTranslation } from 'react-i18next';
import { StyleSheet, View } from 'react-native';
import Animated, { useReducedMotion } from 'react-native-reanimated';

import { api } from '@/lib/api/endpoints';
import { colors, space } from '@/theme/tokens';

import type { UndoState } from './cards/ApprovalCard';
import { AppText, Button } from './ui';

/**
 * Sticky undo bar shown for the whole undo window: a shrinking amber bar plus the seconds
 * left in text. The bar is an absolutely positioned childless view, so animating its width
 * does not re-layout anything else. Under reduced motion only the text counts down.
 */
export function UndoBar({ undo, onClose }: { undo: UndoState; onClose: (undone: boolean) => void }) {
  const { t } = useTranslation();
  const reduced = useReducedMotion();
  const [now, setNow] = useState(() => Date.now());
  const [busy, setBusy] = useState(false);
  const [failed, setFailed] = useState(false);
  const [totalMs] = useState(() => Math.max(1, undo.until - Date.now()));
  const secondsLeft = Math.max(0, Math.ceil((undo.until - now) / 1000));

  useEffect(() => {
    const id = setInterval(() => setNow(Date.now()), 1000);
    return () => clearInterval(id);
  }, []);

  useEffect(() => {
    if (secondsLeft <= 0) onClose(false);
  }, [secondsLeft, onClose]);

  const doUndo = async () => {
    setBusy(true);
    try {
      await api.undoProposal(undo.proposalId);
      onClose(true);
    } catch {
      setFailed(true);
    } finally {
      setBusy(false);
    }
  };

  return (
    <View style={s.wrap} accessibilityLiveRegion="polite">
      <View style={s.track}>
        <Animated.View
          style={[
            s.fill,
            reduced
              ? { width: `${(secondsLeft * 1000 * 100) / totalMs}%` }
              : {
                  animationName: { from: { width: '100%' }, to: { width: '0%' } },
                  animationDuration: totalMs,
                  animationTimingFunction: 'linear',
                  animationFillMode: 'forwards',
                },
          ]}
        />
      </View>
      <View style={s.row}>
        <AppText style={{ flex: 1 }}>
          {failed ? t('undo.failed') : t('undo.secondsLeft', { count: secondsLeft })}
        </AppText>
        <Button
          kind="secondary"
          label={t('common.undo')}
          icon={<Undo2 color={colors.primary} size={20} />}
          onPress={doUndo}
          loading={busy}
          hint={t('undo.hint')}
        />
      </View>
    </View>
  );
}

const s = StyleSheet.create({
  wrap: { backgroundColor: colors.accentTint, borderTopWidth: 1, borderTopColor: colors.line },
  track: { height: 4, backgroundColor: colors.line, overflow: 'hidden' },
  fill: { position: 'absolute', left: 0, top: 0, bottom: 0, backgroundColor: colors.accent },
  row: { flexDirection: 'row', alignItems: 'center', gap: space[3], paddingHorizontal: space[4], paddingVertical: space[2] },
});
