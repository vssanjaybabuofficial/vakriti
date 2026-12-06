import { NotoSans_400Regular } from '@expo-google-fonts/noto-sans/400Regular';
import { NotoSans_500Medium } from '@expo-google-fonts/noto-sans/500Medium';
import { NotoSans_600SemiBold } from '@expo-google-fonts/noto-sans/600SemiBold';
import { NotoSansDevanagari_400Regular } from '@expo-google-fonts/noto-sans-devanagari/400Regular';
import { NotoSansDevanagari_500Medium } from '@expo-google-fonts/noto-sans-devanagari/500Medium';
import { NotoSansDevanagari_600SemiBold } from '@expo-google-fonts/noto-sans-devanagari/600SemiBold';
import { NotoSansTamil_400Regular } from '@expo-google-fonts/noto-sans-tamil/400Regular';
import { NotoSansTamil_500Medium } from '@expo-google-fonts/noto-sans-tamil/500Medium';
import { NotoSansTamil_600SemiBold } from '@expo-google-fonts/noto-sans-tamil/600SemiBold';
import { Platform, type TextStyle } from 'react-native';

import type { AppLanguage } from '@/lib/i18n/languages';

/** Bundled with the app (no runtime CDN). Loaded by useFonts() in the root layout. */
export const fontAssets = {
  NotoSans_400Regular,
  NotoSans_500Medium,
  NotoSans_600SemiBold,
  NotoSansTamil_400Regular,
  NotoSansTamil_500Medium,
  NotoSansTamil_600SemiBold,
  NotoSansDevanagari_400Regular,
  NotoSansDevanagari_500Medium,
  NotoSansDevanagari_600SemiBold,
};

export type Weight = '400' | '500' | '600';

const familyByLang: Record<AppLanguage, string> = {
  en: 'NotoSans',
  ta: 'NotoSansTamil',
  hi: 'NotoSansDevanagari',
};
const weightSuffix: Record<Weight, string> = { '400': '400Regular', '500': '500Medium', '600': '600SemiBold' };

/**
 * React Native has no CSS-style font stacks. We pick the Noto family that matches the
 * UI language; glyphs from other scripts (e.g. Latin IDs inside Tamil text) fall back
 * to the Android system font, which is Roboto/Noto on stock Android.
 * If fonts failed to load we return undefined so the system font is used.
 */
export function fontFamilyFor(lang: AppLanguage, weight: Weight, fontsLoaded: boolean): string | undefined {
  if (!fontsLoaded) return undefined;
  return `${familyByLang[lang]}_${weightSuffix[weight]}`;
}

export type Variant = 'title' | 'panelTitle' | 'body' | 'bodyStrong' | 'label' | 'small' | 'number' | 'code';

interface VariantSpec {
  size: number;
  weight: Weight;
  lineHeight: number;
  mono?: boolean;
}

export const variants: Record<Variant, VariantSpec> = {
  title: { size: 20, weight: '600', lineHeight: 1.3 },
  panelTitle: { size: 18, weight: '600', lineHeight: 1.3 },
  body: { size: 16, weight: '400', lineHeight: 1.6 },
  bodyStrong: { size: 16, weight: '600', lineHeight: 1.6 },
  label: { size: 14, weight: '500', lineHeight: 1.5 },
  small: { size: 14, weight: '400', lineHeight: 1.5 },
  number: { size: 28, weight: '600', lineHeight: 1.2 },
  code: { size: 14, weight: '500', lineHeight: 1.4, mono: true },
};

/** Tamil vowel signs sit above and below the line; give them extra room. */
const lineHeightBoost: Record<AppLanguage, number> = { en: 0, ta: 0.15, hi: 0.1 };

export function textStyleFor(variant: Variant, lang: AppLanguage, fontsLoaded: boolean): TextStyle {
  const v = variants[variant];
  const lh = v.lineHeight + (v.mono ? 0 : lineHeightBoost[lang]);
  return {
    fontSize: v.size,
    lineHeight: Math.round(v.size * lh),
    fontFamily: v.mono ? Platform.select({ android: 'monospace', default: 'Menlo' }) : fontFamilyFor(lang, v.weight, fontsLoaded),
    fontWeight: fontsLoaded && !v.mono ? undefined : (v.weight as TextStyle['fontWeight']),
    letterSpacing: 0,
  };
}
