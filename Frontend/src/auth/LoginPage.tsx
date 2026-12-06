import { useRef, useState, type FormEvent } from "react";
import { Navigate, useNavigate, useSearchParams } from "react-router-dom";
import { useTranslation } from "react-i18next";
import { Building2, KeyRound, LogIn, MessageSquareText, ShieldCheck, Smartphone, Store, UserRound } from "lucide-react";
import type { ConfirmationResult, MultiFactorResolver } from "firebase/auth";
import { isAccountBlocked } from "../api/http";
import type { DevLoginBody, Role } from "../api/types";
import { Button, Field, Notice } from "../components/ui";
import { LanguageSwitcher } from "../layout/LanguageSwitcher";
import { Brand } from "../layout/Brand";
import { FIREBASE_ENABLED, MOCK_API } from "../config";
import { describedBy, errorMessage, normalizeIndianMobile } from "../lib/format";
import { useAuth } from "./AuthContext";
import { homePath, safeNext } from "./guards";

const DEMO_ACCOUNTS: { role: Role; icon: typeof Store; body: DevLoginBody }[] = [
  { role: "csc_operator", icon: Store, body: { role: "csc_operator", email: "op1@demo.local", csc_id: "CSC-N-001", district_id: "D-NORTH" } },
  { role: "district_officer", icon: Building2, body: { role: "district_officer", email: "officer.north@demo.local", district_id: "D-NORTH" } },
  { role: "platform_admin", icon: ShieldCheck, body: { role: "platform_admin", email: "admin@demo.local" } },
];

type Who = "citizen" | "staff";
const WHO_KEY = "vakriti.loginAs";

function initialWho(param: string | null): Who {
  if (param === "staff" || param === "citizen") return param;
  try {
    return localStorage.getItem(WHO_KEY) === "staff" ? "staff" : "citizen";
  } catch {
    return "citizen";
  }
}

export default function LoginPage() {
  const { status, me, signedOutReason } = useAuth();
  const { t } = useTranslation();
  const [params] = useSearchParams();
  const [who, setWhoState] = useState<Who>(() => initialWho(params.get("as")));
  const setWho = (w: Who) => {
    setWhoState(w);
    try {
      localStorage.setItem(WHO_KEY, w);
    } catch {
      /* ignore */
    }
  };
  if (status === "signed_in" && me) return <Navigate to={homePath(me.role)} replace />;
  return (
    <div className="auth-page">
      <div className="auth-top">
        <Brand />
        <LanguageSwitcher compact />
      </div>
      <main id="main" className="auth-card">
        <h1 className="page-title">{t("login.title")}</h1>
        <div className="who-switch" role="group" aria-label={t("login.whoLabel")}>
          <button type="button" className={`who-opt${who === "citizen" ? " on" : ""}`} aria-pressed={who === "citizen"} onClick={() => setWho("citizen")}>
            <UserRound aria-hidden size={20} />
            <span>{t("login.whoCitizen")}</span>
          </button>
          <button type="button" className={`who-opt${who === "staff" ? " on" : ""}`} aria-pressed={who === "staff"} onClick={() => setWho("staff")}>
            <Building2 aria-hidden size={20} />
            <span>{t("login.whoStaff")}</span>
          </button>
        </div>
        <p className="muted">{who === "citizen" ? t("login.citizenSubtitle") : t("login.subtitle")}</p>
        {signedOutReason === "blocked" && <Notice tone="danger">{who === "citizen" ? t("login.citizenDisabled") : t("login.disabled")}</Notice>}
        {signedOutReason === "expired" && <Notice tone="info">{t("login.expired")}</Notice>}
        {who === "citizen"
          ? (FIREBASE_ENABLED ? <CitizenPhoneLogin key="cit-fb" /> : <CitizenDemoLogin key="cit-demo" />)
          : (FIREBASE_ENABLED ? <FirebaseLogin key="staff-fb" /> : <DemoLogin key="staff-demo" />)}
      </main>
      <p className="auth-foot">{t("login.footer")}</p>
    </div>
  );
}

const DEMO_CITIZENS = [
  { name: "Murugesan K", phone: "+919000000001" },
  { name: "Lakshmi R", phone: "+919000000002" },
  { name: "Ravi Kumar", phone: "+919000000003" },
];

function PhoneInput({ id, value, onChange, error, autoFocus }: { id: string; value: string; onChange: (v: string) => void; error: string | null; autoFocus?: boolean }) {
  const { t } = useTranslation();
  return (
    <Field htmlFor={id} label={t("login.mobile")} hint={t("login.mobileHint")} error={error}>
      <div className="input-prefix">
        <span className="input-prefix-text" aria-hidden>+91</span>
        <input id={id} className="input" type="tel" inputMode="tel" autoComplete="tel-national" placeholder="90000 00001" autoFocus={autoFocus}
          value={value} onChange={(e) => onChange(e.target.value.replace(/[^\d +]/g, "").slice(0, 16))}
          aria-invalid={!!error} aria-describedby={describedBy(id, true, error)} />
      </div>
    </Field>
  );
}

function CitizenDemoLogin() {
  const { t } = useTranslation();
  const { devLogin } = useAuth();
  const after = useAfterLogin();
  const [phone, setPhone] = useState(DEMO_CITIZENS[0].phone.slice(3));
  const [name, setName] = useState(DEMO_CITIZENS[0].name);
  const [phoneErr, setPhoneErr] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  async function submit(e: FormEvent) {
    e.preventDefault();
    const e164 = normalizeIndianMobile(phone);
    if (!e164) {
      setPhoneErr(t("login.mobileInvalid"));
      return;
    }
    setPhoneErr(null);
    setBusy(true);
    setError(null);
    try {
      const user = await devLogin({ role: "citizen", phone: e164, name: name.trim() || undefined });
      after(user.role);
    } catch (err) {
      setError(isAccountBlocked(err) ? t("login.citizenDisabled") : errorMessage(err, t("login.demoFailed")));
      setBusy(false);
    }
  }

  return (
    <form onSubmit={submit} className="stack-4" noValidate>
      <Notice tone="info" title={t("login.demoTitle")}>{t("login.citizenDemoNote")}</Notice>
      <div className="demo-people" role="group" aria-label={t("login.demoPeople")}>
        {DEMO_CITIZENS.map((p) => (
          <button key={p.phone} type="button" className={`chip-btn${phone.replace(/\D/g, "").endsWith(p.phone.slice(3)) ? " on" : ""}`}
            onClick={() => { setPhone(p.phone.slice(3)); setName(p.name); setPhoneErr(null); }}>
            {p.name}
          </button>
        ))}
      </div>
      <PhoneInput id="cit-phone" value={phone} onChange={setPhone} error={phoneErr} />
      <Field htmlFor="cit-name" label={t("login.yourName")} optional>
        <input id="cit-name" className="input" autoComplete="name" value={name} onChange={(e) => setName(e.target.value)} />
      </Field>
      {error && <Notice tone="danger">{error}</Notice>}
      <Button type="submit" variant="primary" icon={LogIn} loading={busy} className="btn-block">{t("login.continue")}</Button>
    </form>
  );
}

function CitizenPhoneLogin() {
  const { t } = useTranslation();
  const { firebaseSignedIn } = useAuth();
  const after = useAfterLogin();
  const [phone, setPhone] = useState("");
  const [sentTo, setSentTo] = useState<string | null>(null);
  const [code, setCode] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const confirmation = useRef<ConfirmationResult | null>(null);

  const fbError = (err: unknown) => {
    const c = (err as { code?: string }).code ?? "";
    if (/invalid-phone-number|missing-phone-number/.test(c)) return t("login.mobileInvalid");
    if (/too-many-requests|quota-exceeded/.test(c)) return t("login.tooMany");
    if (/invalid-verification-code|missing-verification-code/.test(c)) return t("login.badCode");
    if (/code-expired/.test(c)) return t("login.codeExpired");
    if (/user-disabled/.test(c) || isAccountBlocked(err)) return t("login.citizenDisabled");
    return errorMessage(err, t("login.failed"));
  };

  async function send(e?: FormEvent) {
    e?.preventDefault();
    const e164 = normalizeIndianMobile(phone);
    if (!e164) {
      setError(t("login.mobileInvalid"));
      return;
    }
    setBusy(true);
    setError(null);
    try {
      const { startPhoneSignIn } = await import("./firebase");
      confirmation.current = await startPhoneSignIn(e164, "citizen-recaptcha");
      setSentTo(e164);
      setCode("");
    } catch (err) {
      setError(fbError(err));
    } finally {
      setBusy(false);
    }
  }

  async function verify(e: FormEvent) {
    e.preventDefault();
    if (!confirmation.current) return;
    if (!/^\d{6}$/.test(code)) {
      setError(t("stepUp.invalid"));
      return;
    }
    setBusy(true);
    setError(null);
    try {
      const { confirmPhoneCode } = await import("./firebase");
      await confirmPhoneCode(confirmation.current, code);
      after((await firebaseSignedIn()).role);
    } catch (err) {
      setError(fbError(err));
      setBusy(false);
    }
  }

  return (
    <>
      {sentTo ? (
        <form onSubmit={verify} className="stack-4" noValidate>
          <p className="ok-line"><MessageSquareText aria-hidden size={20} /><span>{t("login.codeSent", { phone: sentTo })}</span></p>
          <Field htmlFor="cit-code" label={t("login.mfaCode")} error={error}>
            <input id="cit-code" className="input input-otp" inputMode="numeric" autoComplete="one-time-code" maxLength={6} autoFocus
              value={code} onChange={(e) => setCode(e.target.value.replace(/\D/g, ""))} aria-invalid={!!error} aria-describedby={describedBy("cit-code", false, error)} />
          </Field>
          <Button type="submit" variant="primary" icon={KeyRound} loading={busy} className="btn-block">{t("login.verify")}</Button>
          <div className="row">
            <Button variant="ghost" size="sm" onClick={() => { setSentTo(null); setError(null); }}>{t("login.changeNumber")}</Button>
            <Button variant="ghost" size="sm" disabled={busy} onClick={() => void send()}>{t("login.resend")}</Button>
          </div>
        </form>
      ) : (
        <form onSubmit={send} className="stack-4" noValidate>
          <PhoneInput id="cit-phone" value={phone} onChange={setPhone} error={error} autoFocus />
          <Button type="submit" variant="primary" icon={Smartphone} loading={busy} className="btn-block">{t("login.sendCode")}</Button>
          <p className="muted small">{t("login.citizenNote")}</p>
        </form>
      )}
      <div id="citizen-recaptcha" />
    </>
  );
}

function useAfterLogin() {
  const navigate = useNavigate();
  const [params] = useSearchParams();
  return (role: Role) => navigate(safeNext(role, params.get("next")), { replace: true });
}

function DemoLogin() {
  const { t } = useTranslation();
  const { devLogin } = useAuth();
  const after = useAfterLogin();
  const [role, setRole] = useState<Role>("csc_operator");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  async function submit(e: FormEvent) {
    e.preventDefault();
    const acct = DEMO_ACCOUNTS.find((a) => a.role === role);
    if (!acct) return;
    setBusy(true);
    setError(null);
    try {
      const user = await devLogin(acct.body);
      after(user.role);
    } catch (err) {
      setError(isAccountBlocked(err) ? t("login.disabled") : errorMessage(err, t("login.demoFailed")));
      setBusy(false);
    }
  }

  return (
    <form onSubmit={submit} className="stack-4">
      <Notice tone="info" title={t("login.demoTitle")}>
        {MOCK_API ? t("login.mockNote") : t("login.demoNote")}
      </Notice>
      <fieldset className="choice-group">
        <legend className="field-label">{t("login.chooseRole")}</legend>
        {DEMO_ACCOUNTS.map((a) => (
          <label key={a.role} className={`choice${role === a.role ? " choice-on" : ""}`}>
            <input type="radio" name="role" value={a.role} checked={role === a.role} onChange={() => setRole(a.role)} />
            <a.icon aria-hidden size={22} className="choice-icon" />
            <span className="choice-text">
              <span className="choice-title">{t(`role.${a.role}`)}</span>
              <span className="choice-sub mono-inline">{a.body.email}{a.body.csc_id ? ` · ${a.body.csc_id}` : a.body.district_id ? ` · ${a.body.district_id}` : ""}</span>
            </span>
          </label>
        ))}
      </fieldset>
      {error && <Notice tone="danger">{error}</Notice>}
      <Button type="submit" variant="primary" icon={LogIn} loading={busy} className="btn-block">
        {t("login.continue")}
      </Button>
    </form>
  );
}

function FirebaseLogin() {
  const { t } = useTranslation();
  const { firebaseSignedIn } = useAuth();
  const after = useAfterLogin();
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [mfa, setMfa] = useState<{ resolver: MultiFactorResolver; hints: { uid: string; factorId: string; displayName?: string | null; phoneNumber?: string }[] } | null>(null);
  const [hintUid, setHintUid] = useState("");
  const [code, setCode] = useState("");
  const [verificationId, setVerificationId] = useState<string | undefined>();

  const fbError = (err: unknown) => {
    const c = (err as { code?: string }).code ?? "";
    if (/wrong-password|invalid-credential|user-not-found|invalid-email/.test(c)) return t("login.badCredentials");
    if (/too-many-requests/.test(c)) return t("login.tooMany");
    if (/user-disabled/.test(c)) return t("login.disabled");
    if (/invalid-verification-code|invalid-mfa/.test(c)) return t("login.badCode");
    if (isAccountBlocked(err)) return t("login.disabled");
    return errorMessage(err, t("login.failed"));
  };

  async function signIn(e: FormEvent) {
    e.preventDefault();
    setBusy(true);
    setError(null);
    try {
      const { signInWithPassword } = await import("./firebase");
      const r = await signInWithPassword(email.trim(), password);
      if (r.kind === "mfa") {
        setMfa(r);
        const first = r.hints[0];
        setHintUid(first?.uid ?? "");
        if (first && first.factorId !== "totp") await sendSms(r.resolver, first.uid);
        setBusy(false);
        return;
      }
      after((await firebaseSignedIn()).role);
    } catch (err) {
      setError(fbError(err));
      setBusy(false);
    }
  }

  async function sendSms(resolver: MultiFactorResolver, uid: string) {
    const { sendSmsCode } = await import("./firebase");
    setVerificationId(await sendSmsCode(resolver, uid, "recaptcha-container"));
  }

  async function verify(e: FormEvent) {
    e.preventDefault();
    if (!mfa) return;
    setBusy(true);
    setError(null);
    try {
      const { completeMfa } = await import("./firebase");
      await completeMfa(mfa.resolver, hintUid, code.trim(), verificationId);
      after((await firebaseSignedIn()).role);
    } catch (err) {
      setError(fbError(err));
      setBusy(false);
    }
  }

  if (mfa) {
    const hint = mfa.hints.find((h) => h.uid === hintUid);
    return (
      <form onSubmit={verify} className="stack-4" noValidate>
        <p>{hint?.factorId === "totp" ? t("login.mfaTotp") : t("login.mfaSms", { phone: hint?.phoneNumber ?? "" })}</p>
        {mfa.hints.length > 1 && (
          <Field htmlFor="mfa-factor" label={t("login.mfaFactor")}>
            <select id="mfa-factor" className="input" value={hintUid} onChange={(e) => {
              setHintUid(e.target.value);
              const h = mfa.hints.find((x) => x.uid === e.target.value);
              if (h && h.factorId !== "totp") void sendSms(mfa.resolver, h.uid).catch((err) => setError(fbError(err)));
            }}>
              {mfa.hints.map((h) => <option key={h.uid} value={h.uid}>{h.displayName ?? h.phoneNumber ?? h.factorId}</option>)}
            </select>
          </Field>
        )}
        <Field htmlFor="mfa-code" label={t("login.mfaCode")} error={error}>
          <input id="mfa-code" className="input input-otp" inputMode="numeric" autoComplete="one-time-code" maxLength={6} autoFocus
            value={code} onChange={(e) => setCode(e.target.value.replace(/\D/g, ""))} aria-invalid={!!error} aria-describedby={describedBy("mfa-code", false, error)} />
        </Field>
        <Button type="submit" variant="primary" icon={KeyRound} loading={busy} className="btn-block">{t("login.verify")}</Button>
        <div id="recaptcha-container" />
      </form>
    );
  }

  return (
    <form onSubmit={signIn} className="stack-4" noValidate>
      <Field htmlFor="login-email" label={t("login.email")}>
        <input id="login-email" className="input" type="email" autoComplete="username" required value={email} onChange={(e) => setEmail(e.target.value)} />
      </Field>
      <Field htmlFor="login-password" label={t("login.password")}>
        <input id="login-password" className="input" type="password" autoComplete="current-password" required value={password} onChange={(e) => setPassword(e.target.value)} />
      </Field>
      {error && <Notice tone="danger">{error}</Notice>}
      <Button type="submit" variant="primary" icon={LogIn} loading={busy} className="btn-block">{t("login.signIn")}</Button>
      <p className="muted small">{t("login.staffOnly")}</p>
      <div id="recaptcha-container" />
    </form>
  );
}
