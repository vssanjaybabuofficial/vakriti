import { useAudioRecorder } from '@siteed/audio-studio';
import { useLocalSearchParams } from 'expo-router';
import { PhoneOff, PhoneCall, FlaskConical } from 'lucide-react-native';
import { useEffect, useRef, useState } from 'react';
import { useTranslation } from 'react-i18next';
import { FlatList, StyleSheet, View } from 'react-native';
import Animated, { useReducedMotion } from 'react-native-reanimated';
import { AudioContext, type AudioBufferQueueSourceNode } from 'react-native-audio-api';
import { requestRecordingPermissionsAsync } from 'expo-audio';

import { Screen } from '@/components/Screen';
import { EmptyState } from '@/components/states';
import { AppText, Badge, Button, Notice } from '@/components/ui';
import { getToken } from '@/lib/auth/session';
import { config } from '@/lib/config';
import { base64ToBytes, pcm16ToFloat32 } from '@/lib/voice/pcm';
import { colors, radius, space } from '@/theme/tokens';

/**
 * EXPERIMENTAL (plan M14/P4 spike), behind EXPO_PUBLIC_ENABLE_LIVE_VOICE=true.
 * Mic: @siteed/audio-studio, PCM16 mono 16 kHz, voiceRecognition source (Android's
 * VOICE_COMMUNICATION echo-cancelling source is not exposed by the library).
 * Speaker: react-native-audio-api, PCM16 24 kHz queued buffers.
 * Transport: WS /ws/voice/{case_id}; first frame {"type":"auth","token"}; binary audio both ways,
 * JSON control frames (transcripts, interruptions). While live voice is paused the backend sends
 * {"type":"error","code":"live_paused"} and closes with 4503. Not verified on a device.
 */
type Line = { id: number; who: 'you' | 'vakriti'; text: string };
type CallState = 'idle' | 'connecting' | 'live' | 'ended' | 'error';

export default function LiveVoice() {
  const { t } = useTranslation();
  const reduced = useReducedMotion();
  const { caseId } = useLocalSearchParams<{ caseId: string }>();
  const recorder = useAudioRecorder();
  const [state, setState] = useState<CallState>('idle');
  const [error, setError] = useState<string | null>(null);
  const [lines, setLines] = useState<Line[]>([]);
  const ws = useRef<WebSocket | null>(null);
  const ctx = useRef<AudioContext | null>(null);
  const queue = useRef<AudioBufferQueueSourceNode | null>(null);
  const lineId = useRef(0);

  const stopAll = async () => {
    try {
      if (recorder.isRecording) await recorder.stopRecording();
    } catch {
      // ignore
    }
    ws.current?.close();
    ws.current = null;
    try {
      queue.current?.stop();
    } catch {
      // ignore
    }
    queue.current = null;
    await ctx.current?.close().catch(() => {});
    ctx.current = null;
  };

  useEffect(() => () => {
    stopAll();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  const play = (data: ArrayBuffer) => {
    const c = ctx.current;
    if (!c) return;
    const samples = pcm16ToFloat32(new Uint8Array(data));
    if (!samples.length) return;
    const buf = c.createBuffer(1, samples.length, 24000);
    buf.copyToChannel(samples, 0);
    if (!queue.current) {
      queue.current = c.createBufferQueueSource();
      queue.current.connect(c.destination);
      queue.current.enqueueBuffer(buf);
      queue.current.start();
    } else {
      queue.current.enqueueBuffer(buf);
    }
  };

  const onControl = (raw: string) => {
    let msg: { type?: string; role?: string; text?: string; code?: string };
    try {
      msg = JSON.parse(raw);
    } catch {
      return;
    }
    if ((msg.type === 'transcript' || msg.type === 'transcription') && msg.text) {
      const who = msg.role === 'user' || msg.role === 'citizen' ? 'you' : 'vakriti';
      setLines((l) => [...l.slice(-50), { id: ++lineId.current, who, text: msg.text! }]);
    } else if (msg.type === 'interrupted') {
      queue.current?.clearBuffers();
    } else if (msg.type === 'error') {
      // live_paused: the platform paused live voice (kill switch / budget); chat still works.
      setError(msg.code === 'live_paused' ? t('liveVoice.paused') : msg.text ?? t('liveVoice.failed'));
    }
  };

  const start = async () => {
    setError(null);
    setState('connecting');
    try {
      const perm = await requestRecordingPermissionsAsync();
      if (!perm.granted) throw new Error(t('voice.permission'));
      const token = await getToken();
      ctx.current = new AudioContext({ sampleRate: 24000 });
      const sock = new WebSocket(`${config.wsUrl}/ws/voice/${encodeURIComponent(caseId)}`);
      sock.binaryType = 'arraybuffer';
      ws.current = sock;
      sock.onopen = async () => {
        sock.send(JSON.stringify({ type: 'auth', token }));
        await recorder.startRecording({
          sampleRate: 16000,
          channels: 1,
          encoding: 'pcm_16bit',
          interval: 100,
          android: { audioSource: 'voiceRecognition' },
          onAudioStream: async (e) => {
            if (sock.readyState !== WebSocket.OPEN) return;
            if (typeof e.data === 'string') {
              const bytes = base64ToBytes(e.data);
              sock.send(bytes.slice().buffer as ArrayBuffer);
            }
          },
        });
        setState('live');
      };
      sock.onmessage = (ev) => {
        if (typeof ev.data === 'string') onControl(ev.data);
        else play(ev.data as ArrayBuffer);
      };
      sock.onerror = () => {
        setError(t('liveVoice.failed'));
        setState('error');
      };
      sock.onclose = (ev) => {
        if (ev.code === 4401) setError(t('liveVoice.authFailed'));
        else if (ev.code === 4503) setError(t('liveVoice.paused'));
        setState((s) => (s === 'error' ? s : 'ended'));
        stopAll();
      };
    } catch (e) {
      setError(e instanceof Error ? e.message : t('liveVoice.failed'));
      setState('error');
      stopAll();
    }
  };

  const end = async () => {
    await stopAll();
    setState('ended');
  };

  const live = state === 'live';

  return (
    <Screen
      scroll={false}
      footer={
        live || state === 'connecting' ? (
          <Button kind="danger" label={t('liveVoice.end')} icon={<PhoneOff color={colors.onPrimary} size={20} />} onPress={end} />
        ) : (
          <Button label={t('liveVoice.start')} icon={<PhoneCall color={colors.onPrimary} size={20} />} onPress={start} />
        )
      }
    >
      <View style={{ padding: space[4], gap: space[3], flex: 1 }}>
        <Badge tone="warning" label={t('liveVoice.experimental')} icon={<FlaskConical color={colors.warningInk} size={16} />} />
        <View style={s.status} accessibilityLiveRegion="polite" accessible accessibilityLabel={live ? t('liveVoice.listening') : t('liveVoice.off')}>
          <Animated.View
            style={[
              s.dot,
              { backgroundColor: live ? colors.accent : colors.lineStrong },
              live && !reduced
                ? {
                    animationName: { from: { opacity: 1 }, to: { opacity: 0.4 } },
                    animationDuration: 900,
                    animationIterationCount: 'infinite',
                    animationDirection: 'alternate',
                  }
                : null,
            ]}
          />
          <AppText variant="panelTitle">
            {state === 'connecting' ? t('liveVoice.connecting') : live ? t('liveVoice.listening') : t('liveVoice.off')}
          </AppText>
        </View>
        <AppText variant="small" color={colors.muted}>
          {t('liveVoice.note')}
        </AppText>
        {error ? <Notice tone="danger">{error}</Notice> : null}
        <FlatList
          data={lines}
          keyExtractor={(l) => String(l.id)}
          contentContainerStyle={{ gap: space[2], flexGrow: 1 }}
          ListEmptyComponent={<EmptyState title={t('liveVoice.emptyTranscript')} />}
          renderItem={({ item }) => (
            <View style={[s.line, item.who === 'you' ? { backgroundColor: colors.primaryTint } : { backgroundColor: colors.surface }]}>
              <AppText variant="label" color={colors.primary}>
                {item.who === 'you' ? t('chat.you') : t('chat.vakriti')}
              </AppText>
              <AppText>{item.text}</AppText>
            </View>
          )}
        />
      </View>
    </Screen>
  );
}

const s = StyleSheet.create({
  status: { flexDirection: 'row', alignItems: 'center', gap: space[2] },
  dot: { width: 14, height: 14, borderRadius: 7 },
  line: { borderRadius: radius.md, padding: space[3], gap: 2, borderWidth: 1, borderColor: colors.line },
});
