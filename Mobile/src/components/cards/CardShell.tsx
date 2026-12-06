import type { ReactNode } from 'react';
import { StyleSheet, View } from 'react-native';
import Animated, { FadeIn, useReducedMotion } from 'react-native-reanimated';

import { colors, radius, space } from '@/theme/tokens';

import { AppText } from '../ui';

/**
 * Assistant cards in chat: full width, 1px border (no shadow), a title row with icon + text,
 * at most one primary action. They fade in (150 ms, ease-out) when they arrive mid-stream so the
 * new block does not pop; no movement, and no fade at all under reduced motion.
 */
export function CardShell({
  icon,
  title,
  children,
  tint,
  testID,
}: {
  icon: ReactNode;
  title: string;
  children: ReactNode;
  tint?: string;
  testID?: string;
}) {
  const reduced = useReducedMotion();
  return (
    <Animated.View
      entering={reduced ? undefined : FadeIn.duration(150)}
      style={[s.card, tint ? { backgroundColor: tint } : null]}
      testID={testID}
    >
      <View style={s.titleRow}>
        <View accessibilityElementsHidden importantForAccessibility="no-hide-descendants">
          {icon}
        </View>
        <AppText variant="panelTitle" accessibilityRole="header" style={{ flex: 1 }}>
          {title}
        </AppText>
      </View>
      {children}
    </Animated.View>
  );
}

export function Bullet({ children, icon }: { children: ReactNode; icon?: ReactNode }) {
  return (
    <View style={s.bullet}>
      <View style={{ paddingTop: 4 }}>{icon ?? <View style={s.dot} />}</View>
      <View style={{ flex: 1 }}>{typeof children === 'string' ? <AppText>{children}</AppText> : children}</View>
    </View>
  );
}

const s = StyleSheet.create({
  card: {
    backgroundColor: colors.surface,
    borderWidth: 1,
    borderColor: colors.line,
    borderRadius: radius.md,
    padding: space[4],
    gap: space[3],
  },
  titleRow: { flexDirection: 'row', alignItems: 'center', gap: space[2] },
  bullet: { flexDirection: 'row', gap: space[2], alignItems: 'flex-start' },
  dot: { width: 6, height: 6, borderRadius: 3, backgroundColor: colors.muted, marginTop: 6 },
});
