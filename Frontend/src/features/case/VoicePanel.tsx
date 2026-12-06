import { useEffect, useRef, useState, type FormEvent } from "react";
import { useTranslation } from "react-i18next";
import { Keyboard, Mic, MicOff, PhoneOff, Radio } from "lucide-react";
import { Badge, Button, EmptyState, Notice } from "../../components/ui";
import { useAuth } from "../../auth/AuthContext";
import type { CaseEventsState, TranscriptLine } from "./useCaseEvents";
import type { useVoiceSession } from "./useVoiceSession";

type Voice = ReturnType<typeof useVoiceSession>;

export function VoicePanel({ voice, events, onTyped }: { voice: Voice; events: CaseEventsState; onTyped: (line: TranscriptLine) => void }) {
  const { t } = useTranslation();
  const selfIsCitizen = useAuth().me?.role === "citizen";
  const [text, setText] = useState("");
  const logRef = useRef<HTMLOListElement>(null);
  const live = voice.state === "live" || voice.state === "reconnecting";
  const noise = voice.level.floor > 0.05 ? "high" : voice.level.floor > 0.02 ? "medium" : "low";
  const firstAudio = voice.firstAudioMs ?? events.firstAudioMs;

  useEffect(() => {
    const el = logRef.current;
    if (el) el.scrollTop = el.scrollHeight;
  }, [events.lines.length]);

  function sendTyped(e: FormEvent) {
    e.preventDefault();
    const v = text.trim();
    if (!v) return;
    if (voice.sendText(v)) {
      onTyped({ speaker: "citizen", text: v, typed: true });
      setText("");
    }
  }

  return (
    <div className="voice">
      <div className="voice-bar">
        {live ? (
          <Button variant="danger" icon={PhoneOff} onClick={voice.stop}>{t("voice.stop")}</Button>
        ) : (
          <Button variant="primary" icon={Mic} loading={voice.state === "connecting"} onClick={voice.start}>{t("voice.start")}</Button>
        )}
        <span className={`onair${live ? " on" : ""}`} role="status">
          <Radio aria-hidden size={16} />
          <span>{t(`voice.state.${voice.state}`)}</span>
        </span>
        {live && (
          <span className="meter-wrap">
            <span className="sr-only">{t("voice.noise", { level: t(`voice.noiseLevel.${noise}`) })}</span>
            <span className="meter" aria-hidden><span style={{ width: `${Math.min(100, voice.level.rms * 600)}%` }} /></span>
            <span className="muted small" aria-hidden>{t("voice.noise", { level: t(`voice.noiseLevel.${noise}`) })}</span>
          </span>
        )}
        {firstAudio != null && <Badge tone="neutral" icon={null}>{t("voice.latency", { s: (firstAudio / 1000).toFixed(2) })}</Badge>}
      </div>
      {voice.state === "no_mic" && <Notice tone="warning" title={t("voice.noMicTitle")}>{t("voice.noMicBody")}</Notice>}
      {voice.state === "error" && <Notice tone="danger" title={t("voice.errorTitle")}>{t("voice.errorBody")}</Notice>}
      {voice.state === "unauthorized" && <Notice tone="danger">{t("voice.unauthorized")}</Notice>}

      {events.lines.length === 0 ? (
        <EmptyState icon={MicOff} title={t("voice.emptyTitle")}>{t(selfIsCitizen ? "citizen.voice.emptyBody" : "voice.emptyBody")}</EmptyState>
      ) : (
        <ol ref={logRef} className="transcript" aria-label={t("voice.transcript")} tabIndex={0}>
          {events.lines.map((l, i) => (
            <li key={i} className={`msg ${l.speaker === "citizen" ? "msg-user" : "msg-assistant"}`}>
              <p className="msg-meta">
                <span>{l.speaker === "citizen" ? (selfIsCitizen ? t("chat.you") : t("voice.citizen")) : t("chat.assistant")}</span>
                {l.typed && <span className="msg-mod"><Keyboard aria-hidden size={12} /> {t("voice.typed")}</span>}
              </p>
              <div className="bubble">{l.text}</div>
            </li>
          ))}
        </ol>
      )}
      {events.corrections.length > 0 && (
        <ul className="corrections" aria-label={t("voice.corrections")}>
          {events.corrections.map((c, i) => (
            <li key={i}>{t("voice.correction")}: <s>{String(c.from ?? "—")}</s> → <b>{String(c.to ?? "—")}</b></li>
          ))}
        </ul>
      )}
      <form className="composer" onSubmit={sendTyped}>
        <label htmlFor="voice-text" className="sr-only">{t(selfIsCitizen ? "citizen.voice.typeLabel" : "voice.typeLabel")}</label>
        <input id="voice-text" className="input" placeholder={live ? t(selfIsCitizen ? "citizen.voice.typePlaceholder" : "voice.typePlaceholder") : t("voice.typeDisabled")} value={text}
          onChange={(e) => setText(e.target.value)} disabled={!live} />
        <Button type="submit" icon={Keyboard} disabled={!live || !text.trim()}>{t("voice.typeSend")}</Button>
      </form>
    </div>
  );
}
