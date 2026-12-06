import { createContext, type ReactNode, useContext, useState } from 'react';
import {
  ActivityIndicator,
  type AccessibilityRole,
  Pressable,
  type PressableProps,
  StyleSheet,
  Text,
  type TextProps,
  type TextStyle,
  View,
  type ViewProps,
  type ViewStyle,
} from 'react-native';
import Animated, { useReducedMotion } from 'react-native-reanimated';

import { useLang } from '@/lib/i18n';
import { colors, radius, shadow1, space, TOUCH, type Tone, toneColors } from '@/theme/tokens';
import { textStyleFor, type Variant } from '@/theme/typography';

/** Set by the root layout once Noto Sans has loaded; until then the system font is used. */
export const FontsLoadedContext = createContext(false);

// ---------------------------------------------------------------------------
// Text
// ---------------------------------------------------------------------------

export interface AppTextProps extends TextProps {
  variant?: Variant;
  color?: string;
  align?: TextStyle['textAlign'];
}

export function AppText({ variant = 'body', color = colors.ink, align, style, ...rest }: AppTextProps) {
  const lang = useLang();
  const fontsLoaded = useContext(FontsLoadedContext);
  return (
    <Text
      maxFontSizeMultiplier={2}
      {...rest}
      style={[textStyleFor(variant, lang, fontsLoaded), { color, textAlign: align }, style]}
    />
  );
}

// ---------------------------------------------------------------------------
// Buttons: press feedback is a 0.97 scale in 120 ms (dropped under reduced motion).
// ---------------------------------------------------------------------------

type ButtonKind = 'primary' | 'secondary' | 'ghost' | 'danger';

export interface ButtonProps extends Omit<PressableProps, 'children' | 'style'> {
  label: string;
  kind?: ButtonKind;
  icon?: ReactNode;
  loading?: boolean;
  /** Accessible hint (what happens when activated). */
  hint?: string;
  style?: ViewStyle;
  big?: boolean;
}

const kindStyles: Record<ButtonKind, { bg: string; fg: string; border: string }> = {
  primary: { bg: colors.primary, fg: colors.onPrimary, border: colors.primary },
  secondary: { bg: colors.surface, fg: colors.primary, border: colors.lineStrong },
  ghost: { bg: 'transparent', fg: colors.primary, border: 'transparent' },
  danger: { bg: colors.danger, fg: colors.onPrimary, border: colors.danger },
};

export function Button({ label, kind = 'primary', icon, loading, disabled, hint, style, big, onPress, ...rest }: ButtonProps) {
  const reduced = useReducedMotion();
  const [pressed, setPressed] = useState(false);
  const k = kindStyles[kind];
  const isDisabled = disabled || loading;
  return (
    <Pressable
      accessibilityRole="button"
      accessibilityLabel={label}
      accessibilityHint={hint}
      accessibilityState={{ disabled: !!isDisabled, busy: !!loading }}
      disabled={isDisabled}
      onPressIn={() => setPressed(true)}
      onPressOut={() => setPressed(false)}
      onPress={onPress}
      pressRetentionOffset={{ top: 16, bottom: 16, left: 16, right: 16 }}
      style={style}
      {...rest}
    >
      <Animated.View
        style={[
          styles.button,
          big && styles.buttonBig,
          {
            backgroundColor: pressed && kind === 'primary' ? colors.primaryPress : k.bg,
            borderColor: k.border,
            opacity: isDisabled && !loading ? 0.5 : 1,
            transform: [{ scale: pressed && !reduced ? 0.97 : 1 }],
            transitionProperty: reduced ? 'none' : ['transform'],
            transitionDuration: 120,
            transitionTimingFunction: 'ease-out',
          },
        ]}
      >
        {loading ? <ActivityIndicator color={k.fg} accessibilityElementsHidden /> : icon}
        <AppText variant={big ? 'panelTitle' : 'bodyStrong'} color={k.fg} align="center" style={styles.buttonLabel}>
          {label}
        </AppText>
      </Animated.View>
    </Pressable>
  );
}

/** Row that is a single tappable target (list items). */
export function PressableRow({
  children,
  onPress,
  label,
  hint,
  role = 'button',
  style,
}: {
  children: ReactNode;
  onPress: () => void;
  label: string;
  hint?: string;
  role?: AccessibilityRole;
  style?: ViewStyle;
}) {
  return (
    <Pressable
      onPress={onPress}
      accessibilityRole={role}
      accessibilityLabel={label}
      accessibilityHint={hint}
      style={({ pressed }) => [styles.row, pressed && { backgroundColor: colors.surface2 }, style]}
    >
      {children}
    </Pressable>
  );
}

// ---------------------------------------------------------------------------
// Containers
// ---------------------------------------------------------------------------

export function Card({ children, style, bordered, ...rest }: ViewProps & { bordered?: boolean }) {
  return (
    <View style={[styles.card, bordered ? styles.cardBordered : shadow1, style]} {...rest}>
      {children}
    </View>
  );
}

export function Badge({ label, tone = 'neutral', icon }: { label: string; tone?: Tone; icon?: ReactNode }) {
  const c = toneColors[tone];
  return (
    <View style={[styles.badge, { backgroundColor: c.bg }]} accessible accessibilityLabel={label}>
      {icon}
      <AppText variant="label" color={c.fg} style={{ flexShrink: 1 }}>
        {label}
      </AppText>
    </View>
  );
}

export function RuleChip({ id, failed }: { id: string; failed?: boolean }) {
  return (
    <View style={[styles.ruleChip, { backgroundColor: failed ? colors.dangerTint : colors.primaryTint }]}>
      <AppText variant="code" color={failed ? colors.danger : colors.primary}>
        {id}
      </AppText>
    </View>
  );
}

export function Notice({ tone = 'info', icon, title, children }: { tone?: Tone; icon?: ReactNode; title?: string; children?: ReactNode }) {
  const c = toneColors[tone];
  return (
    <View style={[styles.notice, { backgroundColor: c.bg, borderColor: c.border }]} accessibilityRole="summary">
      {icon ? <View style={styles.noticeIcon}>{icon}</View> : null}
      <View style={{ flex: 1, gap: space[1] }}>
        {title ? (
          <AppText variant="bodyStrong" color={c.fg}>
            {title}
          </AppText>
        ) : null}
        {typeof children === 'string' ? <AppText color={colors.ink}>{children}</AppText> : children}
      </View>
    </View>
  );
}

export function SectionTitle({ children }: { children: string }) {
  return (
    <AppText variant="panelTitle" accessibilityRole="header" style={{ marginTop: space[6], marginBottom: space[2] }}>
      {children}
    </AppText>
  );
}

export const styles = StyleSheet.create({
  button: {
    minHeight: TOUCH,
    borderRadius: radius.sm,
    borderWidth: 1,
    paddingHorizontal: 20,
    paddingVertical: space[2],
    flexDirection: 'row',
    alignItems: 'center',
    justifyContent: 'center',
    gap: space[2],
  },
  buttonBig: { minHeight: 64, borderRadius: radius.md },
  buttonLabel: { flexShrink: 1 },
  row: {
    minHeight: TOUCH,
    flexDirection: 'row',
    alignItems: 'center',
    gap: space[3],
    paddingVertical: space[3],
    paddingHorizontal: space[4],
    backgroundColor: colors.surface,
  },
  card: { backgroundColor: colors.surface, borderRadius: radius.md, padding: space[4], gap: space[3] },
  cardBordered: { borderWidth: 1, borderColor: colors.line },
  badge: {
    flexDirection: 'row',
    alignItems: 'center',
    gap: space[1],
    alignSelf: 'flex-start',
    maxWidth: '100%',
    paddingHorizontal: 10,
    paddingVertical: 2,
    borderRadius: radius.pill,
  },
  ruleChip: { paddingHorizontal: space[2], paddingVertical: 2, borderRadius: radius.sm, alignSelf: 'flex-start' },
  notice: { flexDirection: 'row', gap: space[3], padding: space[4], borderRadius: radius.md, borderWidth: 1 },
  noticeIcon: { paddingTop: 2 },
});
