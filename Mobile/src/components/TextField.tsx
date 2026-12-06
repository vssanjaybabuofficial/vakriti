import { useContext, useState } from 'react';
import { StyleSheet, TextInput, type TextInputProps, View } from 'react-native';
import { AlertCircle } from 'lucide-react-native';

import { useLang } from '@/lib/i18n';
import { colors, radius, space, TOUCH } from '@/theme/tokens';
import { textStyleFor } from '@/theme/typography';

import { AppText, FontsLoadedContext } from './ui';

export interface TextFieldProps extends TextInputProps {
  label: string;
  hint?: string;
  error?: string | null;
  prefix?: string;
}

/** Label always visible above the input; hint and error below. */
export function TextField({ label, hint, error, prefix, style, onFocus, onBlur, ...rest }: TextFieldProps) {
  const [focused, setFocused] = useState(false);
  const lang = useLang();
  const fontsLoaded = useContext(FontsLoadedContext);
  return (
    <View style={{ gap: space[1] }}>
      <AppText variant="label">{label}</AppText>
      <View
        style={[
          s.box,
          focused && s.focused,
          error ? { borderColor: colors.danger } : null,
        ]}
      >
        {prefix ? (
          <AppText color={colors.muted} style={{ paddingLeft: space[3] }}>
            {prefix}
          </AppText>
        ) : null}
        <TextInput
          accessibilityLabel={label}
          accessibilityHint={error ?? hint}
          placeholderTextColor={colors.muted}
          selectionColor={colors.primaryTintStrong}
          cursorColor={colors.primary}
          maxFontSizeMultiplier={2}
          onFocus={(e) => {
            setFocused(true);
            onFocus?.(e);
          }}
          onBlur={(e) => {
            setFocused(false);
            onBlur?.(e);
          }}
          style={[textStyleFor('body', lang, fontsLoaded), s.input, style]}
          {...rest}
        />
      </View>
      {error ? (
        <View style={s.msg} accessibilityLiveRegion="polite">
          <AlertCircle color={colors.danger} size={16} accessibilityElementsHidden />
          <AppText variant="small" color={colors.danger} style={{ flex: 1 }}>
            {error}
          </AppText>
        </View>
      ) : hint ? (
        <AppText variant="small" color={colors.muted}>
          {hint}
        </AppText>
      ) : null}
    </View>
  );
}

const s = StyleSheet.create({
  box: {
    minHeight: TOUCH,
    flexDirection: 'row',
    alignItems: 'center',
    borderWidth: 1,
    borderColor: colors.lineStrong,
    borderRadius: radius.sm,
    backgroundColor: colors.surface,
  },
  focused: { borderColor: colors.primary, borderWidth: 2 },
  input: { flex: 1, minHeight: TOUCH, paddingHorizontal: space[3], color: colors.ink },
  msg: { flexDirection: 'row', gap: space[1], alignItems: 'flex-start' },
});
