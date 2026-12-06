import { useCallback, useLayoutEffect, useMemo, useRef, useState, type RefObject } from "react";
import { Link, useParams } from "react-router-dom";
import { useQuery } from "@tanstack/react-query";
import { useTranslation } from "react-i18next";
import { ArrowLeft, Mic, MessagesSquare } from "lucide-react";
import { api } from "../../api/endpoints";
import { useAuth } from "../../auth/AuthContext";
import { casePath } from "../../auth/guards";
import type { CaseCard } from "../../api/types";
import { Mono, PageHeader, QueryView, Skeleton } from "../../components/ui";
import { formatDate } from "../../lib/format";
import { useSchemeLabels } from "../../lib/schemes";
import { RiskBadge, StatusBadge } from "../common/badges";
import { useStartPortalLink } from "../csc/portalLink";
import { CaseContext, type CaseCtx } from "./caseContext";
import { ChatPanel } from "./ChatPanel";
import { CaseSummary, DocumentsPanel, HitlPanel, HoldPanel, ReadbackPanel, TimelinePanel, UndoBar } from "./SidePanels";
import { useCaseEvents, type TranscriptLine } from "./useCaseEvents";
import { useChat } from "./useChat";
import { useVoiceSession } from "./useVoiceSession";
import { VoicePanel } from "./VoicePanel";

export default function CaseWorkspacePage() {
  const { caseId = "" } = useParams();
  const kase = useQuery({ queryKey: ["case", caseId], queryFn: () => api.case(caseId), refetchInterval: 20_000 });
  return (
    <div className="page page-wide">
      <QueryView query={kase} skeleton={<><Skeleton lines={1} variant="block" /><div className="ws-grid"><Skeleton lines={4} variant="cards" /><Skeleton lines={3} variant="cards" /></div></>}>
        {(c) => <Workspace c={c} />}
      </QueryView>
    </div>
  );
}

function Workspace({ c }: { c: CaseCard }) {
  const { t, i18n } = useTranslation();
  const { schemeName } = useSchemeLabels();
  const [tab, setTab] = useState<"chat" | "voice">("chat");
  const { state: events, dispatch } = useCaseEvents(c.id);
  const chat = useChat(c.id, c.client_id);
  const onTranscript = useCallback((speaker: "citizen" | "vakriti", text: string) => dispatch({ type: "line", line: { speaker, text } }), [dispatch]);
  const voice = useVoiceSession(c.id, { onTranscript, bargeIn: events.bargeIn });
  const { me } = useAuth();
  const citizen = me?.role === "citizen";
  const link = useStartPortalLink(c.client_id, casePath(me?.role, c.id));

  const startUndo = useCallback((proposalId: string, seconds: number) => dispatch({ type: "startUndo", proposalId, seconds }), [dispatch]);
  const endUndo = useCallback(() => dispatch({ type: "clearUndo" }), [dispatch]);
  const ctx = useMemo<CaseCtx>(() => ({
    caseId: c.id, clientId: c.client_id, scheme: c.scheme, startUndo, linkPortal: () => link.mutate(), linking: link.isPending,
  }), [c.id, c.client_id, c.scheme, startUndo, link]);

  const voiceLive = voice.state === "live" || voice.state === "reconnecting";
  const convoRef = useRef<HTMLElement>(null);
  useFitToViewport(convoRef, citizen);

  return (
    <CaseContext.Provider value={ctx}>
      <PageHeader
        back={
          citizen ? (
            <Link to="/my/applications" className="back-link">
              <ArrowLeft aria-hidden size={18} />
              <span>{t("citizen.apps.back")}</span>
            </Link>
          ) : (
            <Link to={`/csc/clients/${c.client_id}`} className="back-link">
              <ArrowLeft aria-hidden size={18} />
              <span>{c.client_name ? t("case.backTo", { name: c.client_name }) : t("case.backToClient")}</span>
            </Link>
          )
        }
        title={c.scheme ? schemeName(c.scheme) : t(citizen ? "citizen.case.newTitle" : "case.newCase")}
        description={
          <span className="head-meta">
            <StatusBadge status={c.status} />
            {c.risk && c.risk.score >= 50 && <RiskBadge score={c.risk.score} reasons={c.risk.reasons} />}
            <span>{t("case.started", { date: formatDate(c.created_at, i18n.language) })}</span>
            {!citizen && <span className="muted small">{t("case.id")} <Mono>{c.id}</Mono></span>}
          </span>
        }
      />
      {link.isError && <p className="field-error" role="alert">{t("portalLink.startFailed")}</p>}
      <UndoBar undo={events.undo} onEnd={endUndo} />
      <div className="ws-grid">
        <section ref={convoRef} className="card ws-convo" aria-label={t("case.conversation")}>
          <div className="tabs" role="tablist" aria-label={t("case.conversation")} onKeyDown={(e) => {
            if (e.key !== "ArrowRight" && e.key !== "ArrowLeft") return;
            const next = tab === "chat" ? "voice" : "chat";
            setTab(next);
            document.getElementById(`tab-${next}`)?.focus();
          }}>
            <button type="button" role="tab" id="tab-chat" aria-selected={tab === "chat"} tabIndex={tab === "chat" ? 0 : -1} aria-controls="panel-chat" className="tab" onClick={() => setTab("chat")}>
              <MessagesSquare aria-hidden size={18} /><span>{t("case.tabChat")}</span>
            </button>
            <button type="button" role="tab" id="tab-voice" aria-selected={tab === "voice"} tabIndex={tab === "voice" ? 0 : -1} aria-controls="panel-voice" className="tab" onClick={() => setTab("voice")}>
              <Mic aria-hidden size={18} /><span>{t(citizen ? "citizen.case.tabVoice" : "case.tabVoice")}</span>
              {voiceLive && <span className="live-dot" aria-label={t("voice.state.live")} />}
            </button>
          </div>
          <div id="panel-chat" role="tabpanel" aria-labelledby="tab-chat" hidden={tab !== "chat"} className="tabpanel">
            <ChatPanel chat={chat} />
          </div>
          <div id="panel-voice" role="tabpanel" aria-labelledby="tab-voice" hidden={tab !== "voice"} className="tabpanel">
            <VoicePanel voice={voice} events={events} onTyped={(line: TranscriptLine) => dispatch({ type: "line", line })} />
          </div>
        </section>
        <div className="ws-side">
          <HoldPanel c={c} />
          <ReadbackPanel proposal={events.proposal} />
          <CaseSummary c={c} />
          <HitlPanel caseId={c.id} />
          <DocumentsPanel c={c} />
          <TimelinePanel caseId={c.id} events={events} />
        </div>
      </div>
    </CaseContext.Provider>
  );
}

/** Citizens on phones: size the conversation card to the space between its top and the bottom tab bar, so the
 * message box is on screen without scrolling (the header above it varies with the title and language). */
function useFitToViewport(ref: RefObject<HTMLElement | null>, on: boolean) {
  useLayoutEffect(() => {
    const el = ref.current;
    if (!on || !el) return;
    const fit = () => {
      const top = el.getBoundingClientRect().top + window.scrollY;
      const bar = (document.querySelector(".tabbar") as HTMLElement | null)?.offsetHeight ?? 0;
      el.style.setProperty("--convo-fit", `${Math.round(window.innerHeight - top - bar - 12)}px`);
    };
    fit();
    window.addEventListener("resize", fit);
    return () => window.removeEventListener("resize", fit);
  }, [ref, on]);
}
