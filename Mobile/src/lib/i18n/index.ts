import { getLocales } from 'expo-localization';
import * as SecureStore from 'expo-secure-store';
import i18n, { changeLanguage } from 'i18next';
import { initReactI18next, useTranslation } from 'react-i18next';

import en from './locales/en.json';
import hi from './locales/hi.json';
import ta from './locales/ta.json';
import { type AppLanguage, isAppLanguage, localeFor } from './languages';
import { parseServerDate } from '@/lib/dates';

export const resources = { en: { translation: en }, ta: { translation: ta }, hi: { translation: hi } } as const;

const LANG_KEY = 'vakriti.lang';

function deviceLanguage(): AppLanguage {
  try {
    const code = getLocales()[0]?.languageCode;
    return isAppLanguage(code) ? code : 'en';
  } catch {
    return 'en';
  }
}

if (!i18n.isInitialized) {
  // eslint-disable-next-line import/no-named-as-default-member
  i18n.use(initReactI18next).init({
    resources,
    lng: deviceLanguage(),
    fallbackLng: 'en',
    interpolation: { escapeValue: false },
    returnNull: false,
  });
}

/** Returns the saved language, or null when the person has not chosen one yet. */
export async function loadSavedLanguage(): Promise<AppLanguage | null> {
  const v = await SecureStore.getItemAsync(LANG_KEY);
  if (isAppLanguage(v)) {
    if (i18n.language !== v) await changeLanguage(v);
    return v;
  }
  return null;
}

export async function setAppLanguage(lang: AppLanguage): Promise<void> {
  await SecureStore.setItemAsync(LANG_KEY, lang);
  await changeLanguage(lang);
}

export function currentLanguage(): AppLanguage {
  const l = i18n.language;
  return isAppLanguage(l) ? l : 'en';
}

export function useLang(): AppLanguage {
  const { i18n: inst } = useTranslation();
  return isAppLanguage(inst.language) ? inst.language : 'en';
}

/** Pick the right string from a {en,ta,hi} object sent by the backend. */
export function pickLocalized(v: { en?: string; ta?: string; hi?: string } | string | null | undefined, lang: AppLanguage): string {
  if (!v) return '';
  if (typeof v === 'string') return v;
  return v[lang] || v.en || v.ta || v.hi || '';
}

export function formatDate(iso: string | null | undefined, lang: AppLanguage, withTime = false): string {
  if (!iso) return '';
  const d = parseServerDate(iso);
  if (!d) return iso;
  try {
    return d.toLocaleString(localeFor(lang), {
      day: 'numeric',
      month: 'short',
      year: 'numeric',
      ...(withTime ? { hour: 'numeric', minute: '2-digit' } : {}),
    });
  } catch {
    return d.toISOString().slice(0, withTime ? 16 : 10).replace('T', ' ');
  }
}

/** Indian grouping: 120000 -> ₹1,20,000 */
export function formatRupees(n: number): string {
  const neg = n < 0;
  const s = Math.round(Math.abs(n)).toString();
  const last3 = s.slice(-3);
  const rest = s.slice(0, -3).replace(/\B(?=(\d{2})+(?!\d))/g, ',');
  return `${neg ? '-' : ''}₹${rest ? `${rest},` : ''}${last3}`;
}

export default i18n;
