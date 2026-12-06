import { forwardRef, useEffect, useId, useRef, type ButtonHTMLAttributes, type ReactNode } from "react";
import { Link, type LinkProps } from "react-router-dom";
import { useTranslation } from "react-i18next";
import { errorMessage } from "../lib/format";
import { AlertTriangle, CheckCircle2, CircleDashed, Info, Loader2, RefreshCw, WifiOff, X, XCircle, type LucideIcon } from "lucide-react";

type Variant = "primary" | "secondary" | "ghost" | "danger";
type Size = "md" | "sm";

export interface ButtonProps extends ButtonHTMLAttributes<HTMLButtonElement> {
  variant?: Variant;
  size?: Size;
  icon?: LucideIcon;
  loading?: boolean;
}

export const Button = forwardRef<HTMLButtonElement, ButtonProps>(function Button(
  { variant = "secondary", size = "md", icon: Icon, loading, children, className, disabled, type = "button", ...rest },
  ref,
) {
  return (
    <button
      ref={ref}
      type={type}
      className={`btn btn-${variant} btn-${size}${className ? ` ${className}` : ""}`}
      disabled={disabled || loading}
      aria-busy={loading || undefined}
      {...rest}
    >
      {loading ? <Loader2 className="spin" aria-hidden size={18} /> : Icon ? <Icon aria-hidden size={18} /> : null}
      {children != null && <span>{children}</span>}
    </button>
  );
});

export function ButtonLink({
  variant = "secondary", size = "md", icon: Icon, children, className, ...rest
}: LinkProps & { variant?: Variant; size?: Size; icon?: LucideIcon }) {
  return (
    <Link className={`btn btn-${variant} btn-${size}${className ? ` ${className}` : ""}`} {...rest}>
      {Icon && <Icon aria-hidden size={18} />}
      <span>{children}</span>
    </Link>
  );
}

import type { Tone } from "../lib/tone";
export type { Tone };

const TONE_ICON: Partial<Record<Tone, LucideIcon>> = {
  success: CheckCircle2, warning: AlertTriangle, danger: XCircle, info: Info, neutral: CircleDashed,
};

export function Badge({ tone = "neutral", children, icon, title }: { tone?: Tone; children: ReactNode; icon?: LucideIcon | null; title?: string }) {
  const Icon = icon === null ? null : (icon ?? TONE_ICON[tone]);
  return (
    <span className={`badge badge-${tone}`} title={title}>
      {Icon && <Icon aria-hidden size={14} />}
      <span>{children}</span>
    </span>
  );
}

/** `icon` is accepted for compatibility but not drawn: panel headings read as text, like a ledger, not icon + label. */
export function Card({ title, actions, children, className, as: Tag = "section", headingLevel = 2, id }: {
  title?: ReactNode; icon?: LucideIcon; actions?: ReactNode; children: ReactNode; className?: string;
  as?: "section" | "div" | "article"; headingLevel?: 2 | 3; id?: string;
}) {
  const H = headingLevel === 2 ? "h2" : "h3";
  const hid = useId();
  return (
    <Tag className={`card${className ? ` ${className}` : ""}`} aria-labelledby={title ? hid : undefined} id={id}>
      {(title || actions) && (
        <header className="card-head">
          {title && (
            <H className="card-title" id={hid}>
              <span>{title}</span>
            </H>
          )}
          {actions && <div className="card-actions">{actions}</div>}
        </header>
      )}
      {children}
    </Tag>
  );
}

export function PageHeader({ title, description, actions, back }: { title: ReactNode; description?: ReactNode; actions?: ReactNode; back?: ReactNode }) {
  return (
    <header className="page-head">
      {back}
      <div className="page-head-row">
        <div className="page-head-text">
          <h1 className="page-title">{title}</h1>
          {description && <p className="page-desc">{description}</p>}
        </div>
        {actions && <div className="page-actions">{actions}</div>}
      </div>
    </header>
  );
}

export function Skeleton({ lines = 3, variant = "rows" }: { lines?: number; variant?: "rows" | "cards" | "block" }) {
  const { t } = useTranslation();
  return (
    <div className={`skeleton skeleton-${variant}`} role="status" aria-live="polite">
      <span className="sr-only">{t("state.loading")}</span>
      {Array.from({ length: lines }, (_, i) => (
        <div key={i} className="skeleton-item" aria-hidden />
      ))}
    </div>
  );
}

export function EmptyState({ icon: Icon = CircleDashed, title, children, action }: { icon?: LucideIcon; title: ReactNode; children?: ReactNode; action?: ReactNode }) {
  return (
    <div className="empty">
      <Icon aria-hidden size={28} className="empty-icon" />
      <p className="empty-title">{title}</p>
      {children && <p className="empty-body">{children}</p>}
      {action && <div className="empty-action">{action}</div>}
    </div>
  );
}

export function ErrorState({ error, onRetry, offline }: { error?: unknown; onRetry?: () => void; offline?: boolean }) {
  const { t } = useTranslation();
  const msg = offline ? t("state.offlineBody") : errorMessage(error, t("state.errorBody"));
  return (
    <div className="empty empty-error" role="alert">
      {offline ? <WifiOff aria-hidden size={28} className="empty-icon" /> : <AlertTriangle aria-hidden size={28} className="empty-icon" />}
      <p className="empty-title">{offline ? t("state.offlineTitle") : t("state.errorTitle")}</p>
      <p className="empty-body">{msg}</p>
      {onRetry && (
        <div className="empty-action">
          <Button icon={RefreshCw} onClick={onRetry}>{t("action.retry")}</Button>
        </div>
      )}
    </div>
  );
}

interface QueryLike<T> {
  data: T | undefined;
  isPending: boolean;
  isError: boolean;
  error: unknown;
  fetchStatus: "fetching" | "paused" | "idle";
  refetch: () => unknown;
}

/** Renders loading / offline / error / empty / data for a TanStack query. */
export function QueryView<T>({ query, skeleton, isEmpty, empty, children }: {
  query: QueryLike<T>;
  skeleton?: ReactNode;
  isEmpty?: (d: T) => boolean;
  empty?: ReactNode;
  children: (data: T) => ReactNode;
}) {
  if (query.isPending) {
    if (query.fetchStatus === "paused") return <ErrorState offline onRetry={() => void query.refetch()} />;
    return <>{skeleton ?? <Skeleton />}</>;
  }
  if (query.isError || query.data === undefined) {
    const offline = typeof navigator !== "undefined" && !navigator.onLine;
    return <ErrorState error={query.error} offline={offline} onRetry={() => void query.refetch()} />;
  }
  if (isEmpty?.(query.data)) return <>{empty}</>;
  return <>{children(query.data)}</>;
}

export function Field({ label, hint, error, children, htmlFor, optional }: {
  label: ReactNode; hint?: ReactNode; error?: ReactNode; children: ReactNode; htmlFor: string; optional?: boolean;
}) {
  const { t } = useTranslation();
  return (
    <div className={`field${error ? " field-invalid" : ""}`}>
      <label htmlFor={htmlFor} className="field-label">
        {label}
        {optional && <span className="field-optional"> ({t("form.optional")})</span>}
      </label>
      {children}
      {hint && !error && <p className="field-hint" id={`${htmlFor}-hint`}>{hint}</p>}
      {error && (
        <p className="field-error" id={`${htmlFor}-error`}>
          <AlertTriangle aria-hidden size={16} />
          <span>{error}</span>
        </p>
      )}
    </div>
  );
}

/** Native <dialog> as a modal: focus trap, Escape and backdrop handled by the browser. */
export function Dialog({ open, onClose, title, children, footer, size = "md" }: {
  open: boolean; onClose: () => void; title: ReactNode; children: ReactNode; footer?: ReactNode; size?: "md" | "lg";
}) {
  const ref = useRef<HTMLDialogElement>(null);
  const { t } = useTranslation();
  const hid = useId();
  useEffect(() => {
    const d = ref.current;
    if (!d) return;
    if (open && !d.open) d.showModal();
    if (!open && d.open) d.close();
  }, [open]);
  return (
    <dialog
      ref={ref}
      className={`dialog dialog-${size}`}
      aria-labelledby={hid}
      onClose={onClose}
      onCancel={(e) => { e.preventDefault(); onClose(); }}
    >
      {open && (
        <div className="dialog-inner">
          <header className="dialog-head">
            <h2 id={hid} className="dialog-title">{title}</h2>
            <button type="button" className="icon-btn" onClick={onClose} aria-label={t("action.close")} title={t("action.close")}>
              <X aria-hidden size={20} />
            </button>
          </header>
          <div className="dialog-body">{children}</div>
          {footer && <footer className="dialog-foot">{footer}</footer>}
        </div>
      )}
    </dialog>
  );
}

export function Stepper({ steps, current }: { steps: string[]; current: number }) {
  const { t } = useTranslation();
  return (
    <nav className="stepper" aria-label={t("wizard.progress")}>
      <p className="stepper-count">{t("wizard.stepOf", { n: current + 1, total: steps.length })}</p>
      <ol>
        {steps.map((s, i) => (
          <li key={s} className={i < current ? "done" : i === current ? "current" : ""} aria-current={i === current ? "step" : undefined}>
            <span className="stepper-dot" aria-hidden>{i < current ? <CheckCircle2 size={16} /> : i + 1}</span>
            <span className="stepper-label">{s}</span>
          </li>
        ))}
      </ol>
    </nav>
  );
}

export function Notice({ tone = "info", title, children, action }: { tone?: Tone; title?: ReactNode; children?: ReactNode; action?: ReactNode }) {
  const Icon = TONE_ICON[tone] ?? Info;
  return (
    <div className={`notice notice-${tone}`} role={tone === "danger" ? "alert" : "status"}>
      <Icon aria-hidden size={20} className="notice-icon" />
      <div className="notice-text">
        {title && <p className="notice-title">{title}</p>}
        {children && <div className="notice-body">{children}</div>}
      </div>
      {action && <div className="notice-action">{action}</div>}
    </div>
  );
}

export function Mono({ children }: { children: ReactNode }) {
  return <code className="mono">{children}</code>;
}
