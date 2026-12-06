import * as Notifications from 'expo-notifications';
import { AndroidImportance } from 'expo-notifications';
import { Platform } from 'react-native';

import { api } from '@/lib/api/endpoints';
import type { AppNotification } from '@/lib/api/types';
import { useFirebaseAuth } from '@/lib/config';
import { qk, queryClient } from '@/lib/queryClient';

Notifications.setNotificationHandler({
  handleNotification: async () => ({
    shouldShowBanner: true,
    shouldShowList: true,
    shouldPlaySound: false,
    shouldSetBadge: false,
  }),
});

let registered = false;

/**
 * Ask for notification permission (Android 13+) and register the FCM token with
 * POST /api/me/devices. Needs Firebase (google-services.json); in Demo login builds there
 * is no FCM, so we skip registration and rely on polling GET /api/notifications.
 */
export async function registerForPush(): Promise<() => void> {
  if (registered) return () => {};
  registered = true;
  const cleanups: (() => void)[] = [];
  try {
    if (Platform.OS === 'android') {
      await Notifications.setNotificationChannelAsync('default', {
        name: 'Application updates',
        importance: AndroidImportance.DEFAULT,
      });
    }
    const perm = await Notifications.requestPermissionsAsync();
    if (!perm.granted || !useFirebaseAuth) return () => {};

    const { getMessaging, getToken, onMessage, onTokenRefresh } = await import('@react-native-firebase/messaging');
    const m = getMessaging();
    const token = await getToken(m);
    await api.registerDevice(token, Platform.OS);
    cleanups.push(onTokenRefresh(m, (t) => api.registerDevice(t, Platform.OS).catch(() => {})));
    cleanups.push(
      onMessage(m, async (msg) => {
        queryClient.invalidateQueries({ queryKey: qk.notifications });
        if (msg.data?.case_id) queryClient.invalidateQueries({ queryKey: qk.case(String(msg.data.case_id)) });
        const title = msg.notification?.title;
        const body = msg.notification?.body;
        if (title || body) {
          await Notifications.scheduleNotificationAsync({ content: { title: title ?? '', body: body ?? '' }, trigger: null });
        }
      }),
    );
  } catch {
    registered = false;
  }
  return () => cleanups.forEach((c) => c());
}

/** "New login on your account" notices (plan M18, SIM-swap protection). */
export function isNewLoginNotice(n: AppNotification): boolean {
  if (n.kind === 'new_device_login') return true; // the live backend's kind
  const k = `${n.kind ?? ''} ${n.type ?? ''}`.toLowerCase();
  return /new[_\s.-]?(login|device)/.test(k);
}

export function notificationText(n: AppNotification): { title: string; body: string } {
  return { title: n.title ?? '', body: n.body ?? n.text ?? '' };
}

export function isUnread(n: AppNotification): boolean {
  return !(n.read || n.read_at);
}
