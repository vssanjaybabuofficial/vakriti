import { useQueryClient } from '@tanstack/react-query';
import { useTranslation } from 'react-i18next';
import { Pressable, StyleSheet, Text, View } from 'react-native';

import { api } from '@/lib/api/endpoints';
import { setAppLanguage, useLang } from '@/lib/i18n';
import { type AppLanguage, LANGUAGES } from '@/lib/i18n/languages';
import { qk } from '@/lib/queryClient';
import { colors, radius, space, TOUCH } from '@/theme/tokens';

/**
 * Compact language switcher, each label in its own script, reachable from every screen.
 * Labels deliberately use the system font so each script renders correctly whatever the UI language.
 */
export function LanguageSwitcher({ syncToServer = true }: { syncToServer?: boolean }) {
  const { t } = useTranslation();
  const lang = useLang();
  const qc = useQueryClient();

  const choose = async (code: AppLanguage) => {
    if (code === lang) return;
    await setAppLanguage(code);
    if (syncToServer) {
      api
        .updateMe({ language: code })
        .then(() => qc.invalidateQueries({ queryKey: qk.me }))
        .catch(() => {});
    }
  };

  return (
    <View style={s.row} accessibilityRole="radiogroup" accessibilityLabel={t('language.switcherLabel')}>
      {LANGUAGES.map((l) => {
        const selected = l.code === lang;
        return (
          <Pressable
            key={l.code}
            onPress={() => choose(l.code)}
            accessibilityRole="radio"
            accessibilityState={{ selected, checked: selected }}
            accessibilityLabel={`${l.native} (${l.english})`}
            style={[s.pill, selected && s.pillOn]}
          >
            <Text maxFontSizeMultiplier={1.6} style={[s.text, selected && s.textOn]}>
              {l.native}
            </Text>
          </Pressable>
        );
      })}
    </View>
  );
}

const s = StyleSheet.create({
  row: { flexDirection: 'row', gap: space[2], flexWrap: 'wrap' },
  pill: {
    minHeight: TOUCH,
    minWidth: TOUCH,
    paddingHorizontal: space[4],
    borderRadius: radius.pill,
    borderWidth: 1,
    borderColor: colors.lineStrong,
    backgroundColor: colors.surface,
    alignItems: 'center',
    justifyContent: 'center',
  },
  pillOn: { backgroundColor: colors.primaryTintStrong, borderColor: colors.primary },
  text: { fontSize: 16, color: colors.ink },
  textOn: { color: colors.primaryPress, fontWeight: '600' },
});
