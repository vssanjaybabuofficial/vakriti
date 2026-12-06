import { Check } from 'lucide-react-native';
import { useTranslation } from 'react-i18next';
import { Pressable, StyleSheet, Text, View } from 'react-native';
import { SafeAreaView } from 'react-native-safe-area-context';

import { AppText, Button } from '@/components/ui';
import { useAppState } from '@/lib/appState';
import { setAppLanguage, useLang } from '@/lib/i18n';
import { LANGUAGES } from '@/lib/i18n/languages';
import { colors, radius, space } from '@/theme/tokens';

/** First launch: choose Tamil, English or Hindi. Labels are in each language's own script. */
export default function LanguageScreen() {
  const { t } = useTranslation();
  const lang = useLang();
  const { markLanguageChosen } = useAppState();

  const next = async () => {
    await setAppLanguage(lang);
    // The root layout's Stack.Protected guard then shows the login screen.
    markLanguageChosen();
  };

  return (
    <SafeAreaView style={s.root}>
      <View style={s.body}>
        <AppText variant="title" accessibilityRole="header">
          {t('language.title')}
        </AppText>
        <AppText color={colors.muted}>{t('language.subtitle')}</AppText>
        <View style={{ gap: space[3], marginTop: space[4] }} accessibilityRole="radiogroup">
          {LANGUAGES.map((l) => {
            const selected = l.code === lang;
            return (
              <Pressable
                key={l.code}
                onPress={() => setAppLanguage(l.code)}
                accessibilityRole="radio"
                accessibilityState={{ selected, checked: selected }}
                accessibilityLabel={`${l.native}, ${l.english}`}
                style={({ pressed }) => [s.option, selected && s.optionOn, pressed && { backgroundColor: colors.surface2 }]}
              >
                <View style={{ flex: 1 }}>
                  <Text maxFontSizeMultiplier={1.8} style={[s.native, selected && { color: colors.primaryPress }]}>
                    {l.native}
                  </Text>
                  {l.native !== l.english ? (
                    <Text maxFontSizeMultiplier={1.8} style={s.english}>
                      {l.english}
                    </Text>
                  ) : null}
                </View>
                {selected ? <Check color={colors.primary} size={28} accessibilityElementsHidden /> : null}
              </Pressable>
            );
          })}
        </View>
        <AppText variant="small" color={colors.muted}>
          {t('language.changeLater')}
        </AppText>
      </View>
      <View style={s.footer}>
        <Button big label={t('common.continue')} onPress={next} />
      </View>
    </SafeAreaView>
  );
}

const s = StyleSheet.create({
  root: { flex: 1, backgroundColor: colors.background },
  body: { flex: 1, padding: space[4], paddingTop: space[8], gap: space[2] },
  option: {
    minHeight: 72,
    flexDirection: 'row',
    alignItems: 'center',
    paddingHorizontal: space[4],
    paddingVertical: space[3],
    borderRadius: radius.md,
    borderWidth: 1,
    borderColor: colors.lineStrong,
    backgroundColor: colors.surface,
  },
  optionOn: { borderColor: colors.primary, borderWidth: 2, backgroundColor: colors.primaryTint },
  native: { fontSize: 24, lineHeight: 36, color: colors.ink, fontWeight: '600' },
  english: { fontSize: 16, lineHeight: 24, color: colors.muted },
  footer: { padding: space[4] },
});
