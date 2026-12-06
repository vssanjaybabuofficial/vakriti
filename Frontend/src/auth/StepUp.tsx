// Step-up confirmation: when an API call answers with a step_up code, ask for a one-time code,
// POST /api/me/step-up, then retry the call once.
import { createContext, useCallback, useContext, useEffect, useRef, useState, type FormEvent, type ReactNode } from "react";
import { useTranslation } from "react-i18next";
import { ShieldCheck } from "lucide-react";
import { api } from "../api/endpoints";
import { setStepUpHandler } from "../api/http";
import { Button, Dialog, Field } from "../components/ui";
import { describedBy, errorMessage } from "../lib/format";
import { FIREBASE_ENABLED } from "../config";
import { useAuth } from "./AuthContext";
import type { ConfirmationResult } from "firebase/auth";

const StepUpContext = createContext<() => Promise<boolean>>(async () => false);

export function StepUpProvider({ children }: { children: ReactNode }) {
  const { t } = useTranslation();
  const [open, setOpen] = useState(false);
  const [code, setCode] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const pending = useRef<((ok: boolean) => void) | null>(null);
  const inflight = useRef<Promise<boolean> | null>(null);
  const { me } = useAuth();
  // Citizens signed in with Firebase confirm by re-verifying their phone (an SMS code); the backend then gets
  // a fresh ID token. Demo mode and staff send the code itself.
  const phoneFlow = FIREBASE_ENABLED && me?.role === "citizen";
  const confirmation = useRef<ConfirmationResult | null>(null);
  const [sent, setSent] = useState(false);

  useEffect(() => {
    if (!open || !phoneFlow) return;
    confirmation.current = null;
    setSent(false);
    let cancelled = false;
    void (async () => {
      try {
        const { startPhoneReverify } = await import("./firebase");
        const c = await startPhoneReverify("stepup-recaptcha");
        if (!cancelled) {
          confirmation.current = c;
          setSent(true);
        }
      } catch (err) {
        if (!cancelled) setError(errorMessage(err, t("stepUp.sendFailed")));
      }
    })();
    return () => {
      cancelled = true;
    };
  }, [open, phoneFlow, t]);

  const request = useCallback(() => {
    inflight.current ??= new Promise<boolean>((resolve) => {
      pending.current = resolve;
      setCode("");
      setError(null);
      setOpen(true);
    }).finally(() => {
      inflight.current = null;
    });
    return inflight.current;
  }, []);

  useEffect(() => {
    setStepUpHandler(request);
    return () => setStepUpHandler(null);
  }, [request]);

  const finish = (ok: boolean) => {
    setOpen(false);
    pending.current?.(ok);
    pending.current = null;
  };

  async function submit(e: FormEvent) {
    e.preventDefault();
    if (!/^\d{6}$/.test(code.trim())) {
      setError(t("stepUp.invalid"));
      return;
    }
    setBusy(true);
    setError(null);
    try {
      let token = code.trim();
      if (phoneFlow) {
        if (!confirmation.current) throw new Error(t("stepUp.notSent"));
        const { confirmPhoneCode } = await import("./firebase");
        token = await confirmPhoneCode(confirmation.current, token);
      }
      await api.stepUp(token);
      finish(true);
    } catch (err) {
      setError(errorMessage(err, t("stepUp.failed")));
    } finally {
      setBusy(false);
    }
  }

  return (
    <StepUpContext.Provider value={request}>
      {children}
      <Dialog open={open} onClose={() => finish(false)} title={t("stepUp.title")}>
        <form onSubmit={submit} className="stack-4" noValidate>
          <p>{phoneFlow ? (sent ? t("stepUp.smsSent", { phone: me?.phone ?? "" }) : t("stepUp.smsSending")) : t("stepUp.body")}</p>
          <Field htmlFor="stepup-code" label={t("stepUp.codeLabel")} hint={phoneFlow ? undefined : FIREBASE_ENABLED ? t("stepUp.hint") : t("stepUp.devHint")} error={error}>
            <input
              id="stepup-code"
              className="input input-otp"
              inputMode="numeric"
              autoComplete="one-time-code"
              maxLength={6}
              value={code}
              autoFocus
              onChange={(e) => setCode(e.target.value.replace(/\D/g, ""))}
              aria-invalid={!!error}
              aria-describedby={describedBy("stepup-code", !phoneFlow, error)}
            />
          </Field>
          <div className="row-end">
            <Button variant="ghost" onClick={() => finish(false)}>{t("action.cancel")}</Button>
            <Button type="submit" variant="primary" icon={ShieldCheck} loading={busy}>{t("stepUp.confirm")}</Button>
          </div>
          <div id="stepup-recaptcha" />
        </form>
      </Dialog>
    </StepUpContext.Provider>
  );
}

// eslint-disable-next-line react-refresh/only-export-components
export function useStepUp() {
  return useContext(StepUpContext);
}
