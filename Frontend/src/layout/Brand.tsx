import { useTranslation } from "react-i18next";

export function Brand({ area }: { area?: string }) {
  const { t } = useTranslation();
  return (
    <span className="brand">
      <svg className="brand-mark" viewBox="0 0 32 32" width="32" height="32" aria-hidden focusable="false">
        <rect width="32" height="32" rx="8" fill="var(--color-primary)" />
        <path d="M9 10.5 L16 22 L23 10.5" fill="none" stroke="#fff" strokeWidth="3" strokeLinecap="round" strokeLinejoin="round" />
        <circle cx="23" cy="10.5" r="2.4" fill="var(--color-accent)" />
      </svg>
      <span className="brand-text">
        <span className="brand-name">{t("app.name")}</span>
        {area && <span className="brand-area">{area}</span>}
      </span>
    </span>
  );
}
