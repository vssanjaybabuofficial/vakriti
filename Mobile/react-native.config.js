// Demo builds without Firebase (VAKRITI_DISABLE_FIREBASE=1) leave the native Firebase modules out entirely.
// The app only imports them lazily when Firebase is configured, so nothing else changes.
const FIREBASE = [
  '@react-native-firebase/app',
  '@react-native-firebase/app-check',
  '@react-native-firebase/auth',
  '@react-native-firebase/messaging',
];

module.exports = {
  dependencies:
    process.env.VAKRITI_DISABLE_FIREBASE === '1'
      ? Object.fromEntries(FIREBASE.map((name) => [name, { platforms: { android: null, ios: null } }]))
      : {},
};
