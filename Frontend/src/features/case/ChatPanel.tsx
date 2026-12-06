import { useCallback, useEffect, useRef, useState, type DragEvent, type FormEvent, type KeyboardEvent } from "react";
import { useTranslation } from "react-i18next";
import { useQueryClient } from "@tanstack/react-query";
import { AlertTriangle, FileText, Loader2, Mic, Paperclip, RefreshCw, SendHorizontal, ShieldCheck, Sparkles, Upload, X } from "lucide-react";
import { api } from "../../api/endpoints";
import type { ChatMessage, DocumentUploadResult } from "../../api/types";
import { Badge, Button, ButtonLink, EmptyState, QueryView, Skeleton } from "../../components/ui";
import { errorMessage, formatDateTime } from "../../lib/format";
import { useSchemeLabels } from "../../lib/schemes";
import { useOnline } from "../../lib/useOnline";
import { useAuth } from "../../auth/AuthContext";
import { ChatCardView, ToolChips } from "./ChatCards";
import { useCaseCtx } from "./caseContext";
import type { useChat } from "./useChat";

type Chat = ReturnType<typeof useChat>;

const ACCEPT = "image/jpeg,image/png,application/pdf";
const MAX_BYTES = 20 * 1024 * 1024; // the backend's limit; files are compressed to the portal's size afterwards

interface Attachment {
  key: string;
  name: string;
  state: "uploading" | "done" | "error";
  result?: DocumentUploadResult;
  error?: string;
}

/** Files attached in the chat: uploaded to the case one by one (type detected automatically), then the assistant is
 * told what arrived so it can check them and say what is still missing. */
function useChatAttachments(chat: Chat) {
  const { t } = useTranslation();
  const { caseId, scheme } = useCaseCtx();
  const { docLabel } = useSchemeLabels();
  const qc = useQueryClient();
  const [items, setItems] = useState<Attachment[]>([]);
  const seq = useRef(0);
  const patch = (key: string, p: Partial<Attachment>) => setItems((list) => list.map((a) => (a.key === key ? { ...a, ...p } : a)));

  const add = useCallback(async (files: File[], canTellAssistant: () => boolean) => {
    const uploaded: string[] = [];
    for (const file of files) {
      const key = `att-${++seq.current}`;
      setItems((list) => [...list, { key, name: file.name, state: "uploading" }]);
      if (!ACCEPT.split(",").includes(file.type)) {
        patch(key, { state: "error", error: t("chat.wrongType") });
        continue;
      }
      if (file.size > MAX_BYTES) {
        patch(key, { state: "error", error: t("chat.tooLarge") });
        continue;
      }
      try {
        const result = await api.uploadDocument(caseId, file);
        patch(key, { state: "done", result });
        // A clean, verified file needs no more attention: its chip clears itself. Problems stay until dismissed.
        if (result.status === "verified" && result.issues.length === 0) {
          window.setTimeout(() => setItems((list) => list.filter((a) => a.key !== key)), 6000);
        }
        uploaded.push(docLabel(scheme, result.doc_type));
      } catch (e) {
        patch(key, { state: "error", error: errorMessage(e, t("docs.failed")) });
      }
    }
    if (uploaded.length) {
      void qc.invalidateQueries({ queryKey: ["case", caseId] });
      if (canTellAssistant()) void chat.send(t("chat.attachedMessage", { docs: uploaded.join(", ") }));
    }
  }, [caseId, scheme, docLabel, qc, chat, t]);

  const remove = (key: string) => setItems((list) => list.filter((a) => a.key !== key));
  return { items, add, remove, uploading: items.some((a) => a.state === "uploading") };
}

export function ChatPanel({ chat }: { chat: Chat }) {
  const { t } = useTranslation();
  const online = useOnline();
  const citizen = useAuth().me?.role === "citizen";
  const [text, setText] = useState("");
  const [announce, setAnnounce] = useState("");
  const logRef = useRef<HTMLDivElement>(null);
  const { turn } = chat;
  const busy = !!turn && !turn.done && !turn.error;
  const attachments = useChatAttachments(chat);
  const fileInput = useRef<HTMLInputElement>(null);
  const [dragging, setDragging] = useState(false);
  const busyRef = useRef(busy);
  busyRef.current = busy;
  const attach = (files: FileList | null | undefined) => {
    const list = files ? Array.from(files) : [];
    if (list.length && chat.ready) void attachments.add(list, () => !busyRef.current && online);
  };
  const onDragOver = (e: DragEvent) => {
    if (!chat.ready || !Array.from(e.dataTransfer.types).includes("Files")) return;
    e.preventDefault();
    setDragging(true);
  };
  const onDrop = (e: DragEvent) => {
    e.preventDefault();
    setDragging(false);
    attach(e.dataTransfer.files);
  };

  // Keep the newest message in view while streaming.
  const msgCount = chat.messages.data?.length ?? 0;
  useEffect(() => {
    const el = logRef.current;
    if (el) el.scrollTop = el.scrollHeight;
  }, [msgCount, turn?.text, turn?.cards.length, turn?.tools.length]);

  // Announce the full reply once, when it is complete (not per streamed token).
  const lastAssistant = chat.messages.data?.filter((m) => m.role === "assistant").at(-1);
  const lastSeq = useRef<number | null>(null);
  useEffect(() => {
    if (!lastAssistant) return;
    if (lastSeq.current !== null && lastSeq.current !== lastAssistant.seq) setAnnounce(lastAssistant.text);
    lastSeq.current = lastAssistant.seq;
  }, [lastAssistant]);

  function submit(e?: FormEvent) {
    e?.preventDefault();
    const v = text.trim();
    if (!v || busy || !chat.ready) return;
    setText("");
    void chat.send(v);
  }
  function onKey(e: KeyboardEvent<HTMLTextAreaElement>) {
    if (e.key === "Enter" && !e.shiftKey && !e.nativeEvent.isComposing) {
      e.preventDefault();
      submit();
    }
  }

  const suggestions = citizen
    ? [t("citizen.chat.suggestEligibility"), t("citizen.chat.suggestDocs"), t("citizen.chat.suggestDraft")]
    : [t("chat.suggestEligibility"), t("chat.suggestDocs"), t("chat.suggestDraft")];

  return (
    <div className={`chat${dragging ? " chat-dragging" : ""}`} onDragOver={onDragOver} onDragLeave={(e) => { if (e.currentTarget === e.target) setDragging(false); }} onDrop={onDrop}>
      {dragging && (
        <div className="chat-drop" aria-hidden>
          <Upload size={28} />
          <span>{t("chat.dropHere")}</span>
        </div>
      )}
      <div ref={logRef} className="chat-log" role="log" aria-live="off" aria-label={t("chat.logLabel")} tabIndex={0}>
        {chat.conversation.isError ? (
          <QueryView query={chat.conversation}>{() => null}</QueryView>
        ) : (
          <QueryView
            query={chat.messages.isPending && !chat.conversation.data ? { ...chat.messages, fetchStatus: chat.conversation.fetchStatus } : chat.messages}
            skeleton={<Skeleton lines={3} variant="cards" />}
            isEmpty={(d) => d.length === 0 && !turn}
            empty={
              <EmptyState icon={Sparkles} title={t("chat.emptyTitle")}>
                {citizen ? t("citizen.chat.emptyBody") : t("chat.emptyBody")}
              </EmptyState>
            }
          >
            {(list) => (
              <ol className="msgs">
                {list.map((m) => <Message key={m.seq} m={m} />)}
                {turn && (
                  <>
                    {!list.some((m) => m.role === "user" && m.text === turn.userText && turn.done) && (
                      <li className="msg msg-user msg-turn"><div className="bubble">{turn.userText}</div></li>
                    )}
                    <li className="msg msg-assistant msg-turn" aria-busy={busy}>
                      <ToolChips tools={turn.tools} />
                      {turn.text ? <div className="bubble">{turn.text}{busy && <span className="caret" aria-hidden />}</div> : busy && <div className="bubble bubble-typing"><span className="dot-pulse" aria-hidden /><span>{t("chat.thinking")}</span></div>}
                      {turn.cards.map((c, i) => <ChatCardView key={i} card={c} />)}
                      {turn.error && (
                        <div className="chat-error" role="alert">
                          <AlertTriangle aria-hidden size={18} />
                          <span>{turn.error.code === "network" ? t("chat.errorNetwork") : turn.error.code === "consent_required" ? (citizen ? t("citizen.consent.chatRequired") : t("chat.consentRequired")) : turn.error.message || t("chat.errorGeneric")}</span>
                          {turn.error.code === "consent_required" && chat.clientId && (
                            <ButtonLink size="sm" variant="primary" icon={ShieldCheck} to={citizen ? "/my/profile#consent" : `/csc/clients/${chat.clientId}#consent`}>{citizen ? t("citizen.consent.give") : t("chat.recordConsent")}</ButtonLink>
                          )}
                          <Button size="sm" icon={RefreshCw} onClick={chat.retry}>{t("action.retry")}</Button>
                          <Button size="sm" variant="ghost" icon={X} onClick={chat.dismiss}>{t("action.dismiss")}</Button>
                        </div>
                      )}
                    </li>
                  </>
                )}
              </ol>
            )}
          </QueryView>
        )}
      </div>
      <p className="sr-only" aria-live="polite">{announce}</p>
      {(chat.messages.data?.length ?? 0) === 0 && !turn && chat.ready && (
        <div className="suggestions" aria-label={t("chat.suggestions")}>
          {suggestions.map((s) => (
            <button key={s} type="button" className="suggestion" onClick={() => void chat.send(s)}>{s}</button>
          ))}
        </div>
      )}
      {attachments.items.length > 0 && (
        <ul className="attach-list" aria-label={t("chat.attachments")} aria-live="polite">
          {attachments.items.map((a) => (
            <li key={a.key} className={`attach-item attach-${a.state}${a.error || a.result?.issues.length ? " attach-wide" : ""}`}>
              {a.state === "uploading" ? <Loader2 aria-hidden size={18} className="spin" /> : <FileText aria-hidden size={18} />}
              <span className="attach-main">
                <span className="attach-name" title={a.name}>{a.name}</span>
                {a.state === "uploading" && <span className="attach-note">{t("chat.uploading")}</span>}
                {a.state === "error" && <span className="attach-note attach-err">{a.error}</span>}
                {a.state === "done" && a.result && a.result.issues.length > 0 && <span className="attach-note">{a.result.issues.join("; ")}</span>}
              </span>
              {a.state === "done" && a.result && (
                <Badge tone={a.result.status === "verified" ? "success" : "warning"}>
                  {t(`status.doc.${a.result.status}`, { defaultValue: a.result.status })}
                </Badge>
              )}
              {a.state !== "uploading" && (
                <button type="button" className="icon-btn attach-x" onClick={() => attachments.remove(a.key)} aria-label={`${t("chat.removeAttachment")}: ${a.name}`}>
                  <X aria-hidden size={16} />
                </button>
              )}
            </li>
          ))}
        </ul>
      )}
      <form className="composer" onSubmit={submit}>
        <input ref={fileInput} type="file" accept={ACCEPT} multiple className="sr-only" tabIndex={-1} aria-hidden
          onChange={(e) => { attach(e.target.files); e.target.value = ""; }} />
        <Button variant="ghost" icon={attachments.uploading ? undefined : Paperclip} loading={attachments.uploading} className="composer-attach"
          onClick={() => fileInput.current?.click()} disabled={!chat.ready || !online} aria-label={t("chat.attach")} title={t("chat.attach")} />
        <label htmlFor="chat-input" className="sr-only">{t("chat.inputLabel")}</label>
        <textarea
          id="chat-input"
          className="input composer-input"
          rows={1}
          placeholder={online ? t("chat.placeholder") : t("state.offlineTitle")}
          value={text}
          onChange={(e) => setText(e.target.value)}
          onKeyDown={onKey}
          disabled={!chat.ready || !online}
        />
        <Button type="submit" variant="primary" icon={SendHorizontal} aria-label={t("chat.send")} disabled={!text.trim() || busy || !chat.ready || !online} loading={busy}>
          {t("chat.send")}
        </Button>
      </form>
      <p className="composer-hint">{t("chat.hint")}</p>
    </div>
  );
}

function Message({ m }: { m: ChatMessage }) {
  const { t, i18n } = useTranslation();
  if (m.role === "system") return <li className="msg msg-system"><span>{m.text}</span></li>;
  const mine = m.role === "user";
  return (
    <li className={`msg ${mine ? "msg-user" : "msg-assistant"}`}>
      <p className="msg-meta">
        <span>{mine ? t("chat.you") : t("chat.assistant")}</span>
        {m.modality !== "text" && <span className="msg-mod"><Mic aria-hidden size={12} /> {t(`chat.modality.${m.modality}`)}</span>}
        <time dateTime={m.created_at}>{formatDateTime(m.created_at, i18n.language)}</time>
      </p>
      {m.text && <div className="bubble">{m.text}</div>}
      {m.cards?.map((c, i) => <ChatCardView key={i} card={c} />)}
    </li>
  );
}
