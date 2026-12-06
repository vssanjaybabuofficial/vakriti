import { useFonts } from 'expo-font';
import { Stack } from 'expo-router';
import * as SplashScreen from 'expo-splash-screen';
import { StatusBar } from 'expo-status-bar';
import { QueryClientProvider } from '@tanstack/react-query';
import { useEffect } from 'react';
import { useTranslation } from 'react-i18next';
import { GestureHandlerRootView } from 'react-native-gesture-handler';
import { useReducedMotion } from 'react-native-reanimated';
import { SafeAreaProvider } from 'react-native-safe-area-context';

import '@/lib/i18n';
import { FontsLoadedContext } from '@/components/ui';
import { AppStateProvider, useAppState } from '@/lib/appState';
import { AuthProvider, useAuth } from '@/lib/auth/AuthProvider';
import { StepUpProvider } from '@/lib/auth/StepUpProvider';
import { startOutboxSync } from '@/lib/offline';
import { registerForPush } from '@/lib/push';
import { queryClient } from '@/lib/queryClient';
import { colors } from '@/theme/tokens';
import { fontAssets } from '@/theme/typography';

SplashScreen.preventAutoHideAsync().catch(() => {});

export const unstable_settings = { anchor: '(tabs)' };

function RootStack() {
  const { t } = useTranslation();
  const { ready, languageChosen } = useAppState();
  const { status } = useAuth();
  const reduced = useReducedMotion();
  const signedIn = status === 'signedIn';
  const blocked = status === 'blocked';

  useEffect(() => {
    if (ready && status !== 'loading') SplashScreen.hideAsync().catch(() => {});
  }, [ready, status]);

  useEffect(() => {
    if (!signedIn) return;
    const stopSync = startOutboxSync();
    let stopPush: (() => void) | undefined;
    registerForPush().then((c) => (stopPush = c));
    return () => {
      stopSync();
      stopPush?.();
    };
  }, [signedIn]);

  if (!ready || status === 'loading') return null;

  return (
    <Stack
      screenOptions={{
        headerStyle: { backgroundColor: colors.surface },
        headerTintColor: colors.primary,
        headerTitleStyle: { color: colors.ink },
        headerShadowVisible: false,
        contentStyle: { backgroundColor: colors.background },
        // Platform push by default; a plain fade when the person asked for reduced motion.
        animation: reduced ? 'fade' : 'default',
        headerBackButtonDisplayMode: 'minimal',
      }}
    >
      <Stack.Protected guard={!languageChosen}>
        <Stack.Screen name="language" options={{ headerShown: false }} />
      </Stack.Protected>
      <Stack.Protected guard={languageChosen && !signedIn && !blocked}>
        <Stack.Screen name="login" options={{ headerShown: false }} />
      </Stack.Protected>
      <Stack.Protected guard={languageChosen && blocked}>
        <Stack.Screen name="blocked" options={{ headerShown: false, gestureEnabled: false }} />
      </Stack.Protected>
      <Stack.Protected guard={languageChosen && signedIn}>
        <Stack.Screen name="(tabs)" options={{ headerShown: false }} />
        <Stack.Screen name="consent" options={{ title: t('consent.title'), headerBackVisible: false, gestureEnabled: false }} />
        <Stack.Screen name="chat/[id]" options={{ title: t('chat.title') }} />
        <Stack.Screen name="application/[id]" options={{ title: t('application.title') }} />
        <Stack.Screen name="notifications" options={{ title: t('notifications.title') }} />
        <Stack.Screen name="link-portal" options={{ title: t('linkPortal.title') }} />
        <Stack.Screen name="portal-linked" options={{ title: t('linkPortal.title') }} />
        <Stack.Screen name="live-voice/[caseId]" options={{ title: t('liveVoice.title') }} />
      </Stack.Protected>
      <Stack.Screen name="help" options={{ title: t('help.title') }} />
      <Stack.Screen name="index" options={{ headerShown: false }} />
    </Stack>
  );
}

export default function RootLayout() {
  const [fontsLoaded, fontError] = useFonts(fontAssets);
  // Fall back to the system font if bundled fonts fail; never block the app on fonts.
  const fontsReady = fontsLoaded && !fontError;
  return (
    <GestureHandlerRootView style={{ flex: 1 }}>
      <SafeAreaProvider>
        <QueryClientProvider client={queryClient}>
          <FontsLoadedContext.Provider value={fontsReady}>
            <AppStateProvider>
              <AuthProvider>
                <StepUpProvider>
                  <StatusBar style="dark" />
                  <RootStack />
                </StepUpProvider>
              </AuthProvider>
            </AppStateProvider>
          </FontsLoadedContext.Provider>
        </QueryClientProvider>
      </SafeAreaProvider>
    </GestureHandlerRootView>
  );
}
