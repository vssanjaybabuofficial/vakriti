import { AlertCircle, CloudOff, Inbox, RefreshCw } from 'lucide-react-native';
import type { ReactNode } from 'react';
import { useTranslation } from 'react-i18next';
import { StyleSheet, View, type ViewStyle } from 'react-native';
import Animated, { useReducedMotion } from 'react-native-reanimated';

import { ApiError, isNetworkError } from '@/lib/api/errors';
import { useIsOnline } from '@/lib/offline';
import { colors, radius, space } from '@/theme/tokens';

import { AppText, Button } from './ui';

const pulse = {
  from: { opacity: 1 },
  to: { opacity: 0.55 },
};

/** Content-shaped placeholder. Slow pulse; static under reduced motion. */
export function Skeleton({ height = 16, width = '100%', style }: { height?: number; width?: ViewStyle['width']; style?: ViewStyle }) {
  const reduced = useReducedMotion();
  return (
    <Animated.View
      accessibilityElementsHidden
      importantForAccessibility="no-hide-descendants"
      style={[
        { height, width, backgroundColor: colors.surface2, borderRadius: radius.sm },
        reduced
          ? null
          : {
              animationName: pulse,
              animationDuration: 900,
              animationIterationCount: 'infinite',
              animationDirection: 'alternate',
              animationTimingFunction: 'ease-in-out',
            },
        style,
      ]}
    />
  );
}

export function ListSkeleton({ rows = 3 }: { rows?: number }) {
  const { t } = useTranslation();
  return (
    <View accessible accessibilityLabel={t('common.loading')} accessibilityRole="progressbar" style={{ gap: space[3] }}>
      {Array.from({ length: rows }).map((_, i) => (
        <View key={i} style={s.skelCard}>
          <Skeleton height={18} width="60%" />
          <Skeleton height={14} width="90%" />
          <Skeleton height={24} width={96} style={{ borderRadius: radius.pill }} />
        </View>
      ))}
    </View>
  );
}

export function EmptyState({ title, body, action }: { title: string; body?: string; action?: ReactNode }) {
  return (
    <View style={s.center} accessibilityRole="summary">
      <Inbox color={colors.muted} size={32} accessibilityElementsHidden />
      <AppText variant="bodyStrong" align="center">
        {title}
      </AppText>
      {body ? (
        <AppText color={colors.muted} align="center">
          {body}
        </AppText>
      ) : null}
      {action}
    </View>
  );
}

/** Plain-words error with Retry. Shows the server message only when it reads like a sentence. */
export function ErrorState({ error, onRetry }: { error: unknown; onRetry?: () => void }) {
  const { t } = useTranslation();
  const online = useIsOnline();
  let body = t('errors.generic');
  if (!online || isNetworkError(error)) body = t('errors.network');
  else if (error instanceof ApiError) {
    if (error.status === 403) body = t('errors.forbidden');
    else if (error.status === 404) body = t('errors.notFound');
    else if (error.status === 429) body = t('errors.tooMany');
    else if (error.message && /\s/.test(error.message) && error.message.length < 160) body = error.message;
  }
  return (
    <View style={s.center} accessibilityRole="alert">
      {online ? (
        <AlertCircle color={colors.danger} size={32} accessibilityElementsHidden />
      ) : (
        <CloudOff color={colors.muted} size={32} accessibilityElementsHidden />
      )}
      <AppText variant="bodyStrong" align="center">
        {online ? t('errors.title') : t('offline.title')}
      </AppText>
      <AppText color={colors.muted} align="center">
        {body}
      </AppText>
      {onRetry ? (
        <Button kind="secondary" label={t('common.retry')} icon={<RefreshCw color={colors.primary} size={20} />} onPress={onRetry} />
      ) : null}
    </View>
  );
}

/** Persistent banner across the top while offline. */
export function OfflineBanner() {
  const { t } = useTranslation();
  const online = useIsOnline();
  if (online) return null;
  return (
    <View style={s.banner} accessibilityRole="alert" accessibilityLiveRegion="polite">
      <CloudOff color={colors.ink} size={20} accessibilityElementsHidden />
      <AppText variant="small" style={{ flex: 1 }}>
        {t('offline.banner')}
      </AppText>
    </View>
  );
}

const s = StyleSheet.create({
  center: { alignItems: 'center', justifyContent: 'center', gap: space[3], paddingVertical: space[8], paddingHorizontal: space[4] },
  skelCard: { backgroundColor: colors.surface, borderRadius: radius.md, padding: space[4], gap: space[3] },
  banner: {
    flexDirection: 'row',
    alignItems: 'center',
    gap: space[2],
    backgroundColor: colors.warningTint,
    paddingHorizontal: space[4],
    paddingVertical: space[2],
    borderBottomWidth: 1,
    borderBottomColor: colors.warning,
  },
});
