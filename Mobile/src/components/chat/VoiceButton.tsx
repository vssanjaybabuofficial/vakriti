import {
  RecordingPresets,
  requestRecordingPermissionsAsync,
  setAudioModeAsync,
  useAudioRecorder,
  useAudioRecorderState,
} from 'expo-audio';
import * as Haptics from 'expo-haptics';
import { Mic } from 'lucide-react-native';
import { useEffect, useRef, useState } from 'react';
import { useTranslation } from 'react-i18next';
import { AccessibilityInfo, Pressable, StyleSheet, View } from 'react-native';
import Animated, { useReducedMotion } from 'react-native-reanimated';

import { colors, radius, space, TOUCH } from '@/theme/tokens';

import { AppText } from '../ui';

const MIN_MS = 700;
const MAX_MS = 2 * 60_000;

/**
 * Hold to talk: press and hold to record, release to send. Screen-reader users get
 * tap-to-start / tap-to-stop instead, since holding is hard with TalkBack.
 */
export function VoiceButton({ onRecorded, disabled }: { onRecorded: (uri: string) => void; disabled?: boolean }) {
  const { t } = useTranslation();
  const reduced = useReducedMotion();
  const recorder = useAudioRecorder(RecordingPresets.HIGH_QUALITY);
  const state = useAudioRecorderState(recorder, 250);
  const [screenReader, setScreenReader] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const startedAt = useRef(0);
  const recordingRef = useRef(false);

  useEffect(() => {
    AccessibilityInfo.isScreenReaderEnabled().then(setScreenReader).catch(() => {});
    const sub = AccessibilityInfo.addEventListener('screenReaderChanged', setScreenReader);
    return () => sub.remove();
  }, []);

  const start = async () => {
    setError(null);
    const perm = await requestRecordingPermissionsAsync();
    if (!perm.granted) {
      setError(t('voice.permission'));
      return;
    }
    await setAudioModeAsync({ allowsRecording: true, playsInSilentMode: true });
    await recorder.prepareToRecordAsync();
    recorder.record({ forDuration: MAX_MS / 1000 });
    startedAt.current = Date.now();
    recordingRef.current = true;
    Haptics.impactAsync(Haptics.ImpactFeedbackStyle.Light).catch(() => {});
  };

  const stop = async () => {
    if (!recordingRef.current) return;
    recordingRef.current = false;
    await recorder.stop();
    await setAudioModeAsync({ allowsRecording: false }).catch(() => {});
    const dur = Date.now() - startedAt.current;
    if (dur < MIN_MS || !recorder.uri) {
      setError(t('voice.tooShort'));
      return;
    }
    onRecorded(recorder.uri);
  };

  const recording = state.isRecording;
  const secs = Math.floor((state.durationMillis ?? 0) / 1000);

  return (
    <View style={{ alignItems: 'center' }}>
      <Pressable
        disabled={disabled}
        onPressIn={screenReader ? undefined : () => start().catch(() => setError(t('voice.failed')))}
        onPressOut={screenReader ? undefined : () => stop().catch(() => setError(t('voice.failed')))}
        onPress={screenReader ? () => (recordingRef.current ? stop() : start()).catch(() => setError(t('voice.failed'))) : undefined}
        accessibilityRole="button"
        accessibilityLabel={recording ? t('voice.stopLabel') : t('voice.holdLabel')}
        accessibilityHint={screenReader ? t('voice.tapHint') : t('voice.holdHint')}
        accessibilityState={{ disabled: !!disabled, busy: recording }}
        style={[s.btn, recording && s.btnOn, disabled && { opacity: 0.5 }]}
      >
        {recording ? (
          <Animated.View
            style={[
              s.dot,
              reduced
                ? null
                : {
                    animationName: { from: { opacity: 1 }, to: { opacity: 0.35 } },
                    animationDuration: 700,
                    animationIterationCount: 'infinite',
                    animationDirection: 'alternate',
                  },
            ]}
          />
        ) : (
          <Mic color={colors.primary} size={22} accessibilityElementsHidden />
        )}
        <AppText variant="label" color={recording ? colors.ink : colors.primary}>
          {recording ? t('voice.listening', { secs }) : t('voice.hold')}
        </AppText>
      </Pressable>
      {error ? (
        <AppText variant="small" color={colors.danger} accessibilityLiveRegion="polite">
          {error}
        </AppText>
      ) : null}
    </View>
  );
}

const s = StyleSheet.create({
  btn: {
    minHeight: TOUCH,
    minWidth: TOUCH,
    paddingHorizontal: space[3],
    borderRadius: radius.pill,
    borderWidth: 1,
    borderColor: colors.lineStrong,
    backgroundColor: colors.surface,
    flexDirection: 'row',
    alignItems: 'center',
    gap: space[1],
  },
  btnOn: { backgroundColor: colors.accentTint, borderColor: colors.accent },
  dot: { width: 12, height: 12, borderRadius: 6, backgroundColor: colors.accent },
});
