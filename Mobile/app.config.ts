/// <reference types="node" />
import fs from 'node:fs';
import path from 'node:path';

import type { ConfigContext, ExpoConfig } from 'expo/config';

/**
 * Vakriti citizen app config (development build, not Expo Go).
 *
 * Firebase is optional. Native Firebase plugins are added only when a
 * google-services.json is present (path from GOOGLE_SERVICES_JSON, which is
 * how an EAS "file" environment variable arrives, or ./google-services.json).
 * Without it the app still prebuilds, bundles and runs in "Demo login" mode.
 * Set VAKRITI_DISABLE_FIREBASE=1 to force Firebase off even if the file exists.
 */
const APP_VARIANT = process.env.APP_VARIANT ?? 'development';
const IS_PROD = APP_VARIANT === 'production';

const googleServicesPath = process.env.GOOGLE_SERVICES_JSON ?? './google-services.json';
const googleServicesExists = fs.existsSync(path.resolve(__dirname, googleServicesPath));
const firebaseNative = googleServicesExists && process.env.VAKRITI_DISABLE_FIREBASE !== '1';

const firebasePlugins: ExpoConfig['plugins'] = firebaseNative
  ? [
      '@react-native-firebase/app',
      '@react-native-firebase/auth',
      '@react-native-firebase/app-check',
      '@react-native-firebase/messaging',
    ]
  : [];

export default ({ config }: ConfigContext): ExpoConfig => ({
  ...config,
  name: IS_PROD ? 'Vakriti' : `Vakriti (${APP_VARIANT})`,
  slug: 'vakriti',
  version: '2.0.0',
  orientation: 'portrait',
  icon: './assets/images/icon.png',
  scheme: 'vakriti',
  userInterfaceStyle: 'light',
  platforms: ['android'],
  android: {
    package: 'in.demo.vakriti',
    versionCode: 1,
    adaptiveIcon: {
      backgroundColor: '#0F5F5C',
      foregroundImage: './assets/images/android-icon-foreground.png',
      backgroundImage: './assets/images/android-icon-background.png',
      monochromeImage: './assets/images/android-icon-monochrome.png',
    },
    ...(firebaseNative ? { googleServicesFile: googleServicesPath } : {}),
    permissions: [
      'android.permission.RECORD_AUDIO',
      'android.permission.CAMERA',
      'android.permission.POST_NOTIFICATIONS',
      'android.permission.INTERNET',
    ],
    blockedPermissions: ['android.permission.READ_PHONE_STATE'],
    predictiveBackGestureEnabled: false,
  },
  plugins: [
    'expo-router',
    [
      'expo-splash-screen',
      {
        backgroundColor: '#0F5F5C',
        image: './assets/images/splash-icon.png',
        imageWidth: 96,
      },
    ],
    'expo-secure-store',
    [
      'expo-audio',
      {
        microphonePermission: 'Vakriti uses the microphone only while you hold the talk button or are in a call.',
      },
    ],
    [
      'expo-image-picker',
      {
        cameraPermission: 'Vakriti uses the camera to photograph documents you choose to share.',
        photosPermission: 'Vakriti opens your photos only to pick a document you choose to share.',
      },
    ],
    'expo-document-picker',
    'expo-sqlite',
    'expo-localization',
    'expo-web-browser',
    [
      'expo-notifications',
      {
        color: '#0F5F5C',
      },
    ],
    [
      'react-native-document-scanner-plugin',
      {
        cameraPermission: 'Vakriti uses the camera to scan documents you choose to share.',
      },
    ],
    '@siteed/audio-studio',
    'react-native-audio-api',
    ...firebasePlugins,
    [
      'expo-build-properties',
      {
        android: {
          // Local backend runs on http://10.0.2.2 during development.
          usesCleartextTraffic: !IS_PROD,
        },
        ios: { useFrameworks: 'static' },
      },
    ],
  ],
  experiments: {
    typedRoutes: true,
    reactCompiler: true,
  },
  extra: {
    appVariant: APP_VARIANT,
    firebaseNative,
    router: {},
    eas: process.env.EXPO_PUBLIC_EAS_PROJECT_ID
      ? { projectId: process.env.EXPO_PUBLIC_EAS_PROJECT_ID }
      : undefined,
  },
});
