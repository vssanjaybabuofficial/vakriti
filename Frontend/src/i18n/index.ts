import i18n from "i18next";
import { initReactI18next } from "react-i18next";
import en from "./locales/en.json";
import ta from "./locales/ta.json";
import hi from "./locales/hi.json";

export const LANGUAGES = [
  { code: "ta", native: "தமிழ்" },
  { code: "en", native: "English" },
  { code: "hi", native: "हिन्दी" },
] as const;
export type LangCode = (typeof LANGUAGES)[number]["code"];

const STORAGE_KEY = "vakriti.lang";

function initialLanguage(): LangCode {
  try {
    const saved = localStorage.getItem(STORAGE_KEY);
    if (saved === "en" || saved === "ta" || saved === "hi") return saved;
  } catch {
    /* storage blocked */
  }
  const nav = typeof navigator !== "undefined" ? navigator.language.slice(0, 2) : "en";
  return nav === "ta" || nav === "hi" ? nav : "en";
}

void i18n.use(initReactI18next).init({
  resources: { en: { translation: en }, ta: { translation: ta }, hi: { translation: hi } },
  lng: initialLanguage(),
  fallbackLng: "en",
  interpolation: { escapeValue: false },
  returnNull: false,
});

function applyDocumentLang(lng: string) {
  if (typeof document !== "undefined") document.documentElement.lang = lng;
}
applyDocumentLang(i18n.language);
i18n.on("languageChanged", (lng) => {
  applyDocumentLang(lng);
  try {
    localStorage.setItem(STORAGE_KEY, lng);
  } catch {
    /* ignore */
  }
});

export default i18n;
