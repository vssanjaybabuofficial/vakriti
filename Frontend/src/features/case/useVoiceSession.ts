// Live voice at the counter: WS /ws/voice/{case_id} with the auth frame first,
// 16 kHz PCM16 up (audio.ts + pcm-worklet.js, reused as is), 24 kHz PCM16 down.
import { useCallback, useEffect, useRef, useState } from "react";
import { openAuthSocket, WS_AUTH_FAILED, type AuthSocket } from "../../api/ws";
import { Player, startMic, type MicHandle } from "../../audio";

export type VoiceState = "off" | "connecting" | "live" | "reconnecting" | "error" | "unauthorized" | "no_mic";

export function useVoiceSession(caseId: string, opts: { onTranscript?: (speaker: "citizen" | "vakriti", text: string) => void; bargeIn?: number }) {
  const [state, setState] = useState<VoiceState>("off");
  const [level, setLevel] = useState({ rms: 0, floor: 0 });
  const [firstAudioMs, setFirstAudioMs] = useState<number | null>(null);
  const sock = useRef<AuthSocket | null>(null);
  const mic = useRef<MicHandle | null>(null);
  const player = useRef<Player | null>(null);
  const onTranscript = useRef(opts.onTranscript);
  useEffect(() => {
    onTranscript.current = opts.onTranscript;
  }, [opts.onTranscript]);

  const stop = useCallback(() => {
    mic.current?.stop();
    mic.current = null;
    sock.current?.close();
    sock.current = null;
    player.current?.flush();
    setState("off");
  }, []);

  // Barge-in announced on the events socket: stop talking immediately.
  useEffect(() => {
    if (opts.bargeIn) player.current?.flush();
  }, [opts.bargeIn]);

  useEffect(() => stop, [stop, caseId]);

  const start = useCallback(() => {
    if (sock.current) return;
    setState("connecting");
    try {
      player.current ??= new Player();
    } catch {
      /* audio output unavailable; transcript still works */
    }
    sock.current = openAuthSocket(`/ws/voice/${encodeURIComponent(caseId)}`, {
      onOpen: (ws) => {
        setState("live");
        startMic(
          (pcm) => {
            if (ws.readyState === 1) ws.send(pcm);
          },
          (speech) => {
            if (ws.readyState === 1) ws.send(JSON.stringify({ type: "vad", speech }));
          },
          (rms, floor) => setLevel({ rms, floor }),
        )
          .then((h) => {
            mic.current = h;
          })
          .catch(() => setState("no_mic"));
      },
      onMessage: (e) => {
        if (e.data instanceof ArrayBuffer) {
          player.current?.play(e.data);
          return;
        }
        try {
          const msg = JSON.parse(String(e.data)) as { type?: string; data?: Record<string, unknown>; first_audio_ms?: number; state?: string; speaker?: string; text?: string };
          const d = (msg.data ?? msg) as Record<string, unknown>;
          if (msg.type === "interrupted") player.current?.flush();
          if (msg.type === "latency") setFirstAudioMs(Number(d.first_audio_ms) || null);
          if (msg.type === "voice_status" && (d.state === "live" || d.state === "reconnecting")) setState(d.state);
          if (msg.type === "transcript" && d.text) onTranscript.current?.(d.speaker === "citizen" ? "citizen" : "vakriti", String(d.text));
        } catch {
          /* ignore non-JSON control frames */
        }
      },
      onClose: (ev) => {
        mic.current?.stop();
        mic.current = null;
        sock.current = null;
        setState((s) => (ev.code === WS_AUTH_FAILED ? "unauthorized" : s === "no_mic" ? "no_mic" : s === "connecting" ? "error" : "off"));
      },
      onError: () => setState("error"),
    }, true);
  }, [caseId]);

  /** Typed fallback while live: the voice agent hears it. Returns false when no live session. */
  const sendText = useCallback((text: string) => sock.current?.send(JSON.stringify({ type: "text", text })) ?? false, []);

  return { state, level, firstAudioMs, start, stop, sendText };
}
