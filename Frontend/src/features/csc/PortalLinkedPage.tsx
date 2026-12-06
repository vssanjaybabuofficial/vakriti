import { useEffect, useRef, useState } from "react";
import { useNavigate, useSearchParams } from "react-router-dom";
import { useQueryClient } from "@tanstack/react-query";
import { useTranslation } from "react-i18next";
import { ArrowLeft, CheckCircle2, Link2 } from "lucide-react";
import { api } from "../../api/endpoints";
import { useAuth } from "../../auth/AuthContext";
import { homePath } from "../../auth/guards";
import { Button, Card, ErrorState, Skeleton } from "../../components/ui";
import { takePortalLinkReturn } from "./portalLink";

/** OAuth redirect target: posts code + state to /api/portal-links/complete. */
export default function PortalLinkedPage() {
  const { t } = useTranslation();
  const { me } = useAuth();
  const [params] = useSearchParams();
  const navigate = useNavigate();
  const qc = useQueryClient();
  const [state, setState] = useState<"working" | "done" | "error" | "denied">("working");
  const [error, setError] = useState<unknown>(null);
  const [back, setBack] = useState<string>(homePath(me?.role));
  const started = useRef(false);
  const citizen = me?.role === "citizen";

  const code = params.get("code");
  const oauthState = params.get("state");
  const oauthError = params.get("error");

  const run = async () => {
    setState("working");
    try {
      await api.completePortalLink(code ?? "", oauthState ?? "");
      void qc.invalidateQueries({ queryKey: ["portal-links"] });
      void qc.invalidateQueries({ queryKey: ["client"] });
      setState("done");
    } catch (e) {
      setError(e);
      setState("error");
    }
  };

  useEffect(() => {
    if (started.current) return;
    started.current = true;
    const ret = takePortalLinkReturn();
    if (ret) setBack(ret.returnTo);
    if (oauthError || !code || !oauthState) {
      setState("denied");
      return;
    }
    void run();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  return (
    <div className="auth-page">
      <main id="main" className="auth-card">
        <Card title={t("portalLink.title")} icon={Link2}>
          {state === "working" && (
            <>
              <p>{t("portalLink.working")}</p>
              <Skeleton lines={2} />
            </>
          )}
          {state === "done" && (
            <div className="stack-4">
              <p className="ok-line"><CheckCircle2 aria-hidden size={22} /> <span>{t("portalLink.done")}</span></p>
              <p className="muted">{t(citizen ? "citizen.portal.doneBody" : "portalLink.doneBody")}</p>
              <Button variant="primary" icon={ArrowLeft} onClick={() => navigate(back, { replace: true })}>{t(citizen ? "citizen.portal.back" : "portalLink.back")}</Button>
            </div>
          )}
          {state === "denied" && (
            <div className="stack-4">
              <p>{t(citizen ? "citizen.portal.denied" : "portalLink.denied")}</p>
              <Button icon={ArrowLeft} onClick={() => navigate(back, { replace: true })}>{t(citizen ? "citizen.portal.back" : "portalLink.back")}</Button>
            </div>
          )}
          {state === "error" && <ErrorState error={error} onRetry={() => void run()} />}
        </Card>
      </main>
    </div>
  );
}
