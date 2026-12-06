import { useTranslation } from "react-i18next";
import { Languages } from "lucide-react";
import { LANGUAGES } from "../i18n";

/** Language names are shown in their own script so anyone can find their language. */
export function LanguageSwitcher({ compact, menu, onChange }: { compact?: boolean; menu?: boolean; onChange?: (lang: string) => void }) {
  const { t, i18n } = useTranslation();
  const current = i18n.resolvedLanguage ?? "en";
  if (menu) {
    // Narrow bars (citizen top bar on phones): one native select, so Tamil and Hindi names never overflow.
    return (
      <label className="lang-menu">
        <Languages aria-hidden size={18} className="lang-icon" />
        <span className="sr-only">{t("settings.language")}</span>
        <select className="lang-select" value={current} onChange={(e) => { void i18n.changeLanguage(e.target.value); onChange?.(e.target.value); }}>
          {LANGUAGES.map((l) => <option key={l.code} value={l.code} lang={l.code}>{l.native}</option>)}
        </select>
      </label>
    );
  }
  return (
    <div className={`lang-switch${compact ? " lang-compact" : ""}`} role="group" aria-label={t("settings.language")}>
      <Languages aria-hidden size={18} className="lang-icon" />
      {LANGUAGES.map((l) => (
        <button
          key={l.code}
          type="button"
          lang={l.code}
          className={`lang-btn${current === l.code ? " on" : ""}`}
          aria-pressed={current === l.code}
          onClick={() => {
            void i18n.changeLanguage(l.code);
            onChange?.(l.code);
          }}
        >
          {l.native}
        </button>
      ))}
    </div>
  );
}
