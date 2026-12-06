export type AppLanguage = 'en' | 'ta' | 'hi';

export const LANGUAGES: { code: AppLanguage; native: string; english: string; locale: string }[] = [
  { code: 'ta', native: 'தமிழ்', english: 'Tamil', locale: 'ta-IN' },
  { code: 'en', native: 'English', english: 'English', locale: 'en-IN' },
  { code: 'hi', native: 'हिन्दी', english: 'Hindi', locale: 'hi-IN' },
];

export function isAppLanguage(v: unknown): v is AppLanguage {
  return v === 'en' || v === 'ta' || v === 'hi';
}

export function localeFor(lang: AppLanguage): string {
  return LANGUAGES.find((l) => l.code === lang)?.locale ?? 'en-IN';
}
