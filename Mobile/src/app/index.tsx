import { Redirect } from 'expo-router';

import { useAppState } from '@/lib/appState';
import { useAuth } from '@/lib/auth/AuthProvider';

export default function Index() {
  const { languageChosen } = useAppState();
  const { status } = useAuth();
  if (!languageChosen) return <Redirect href="/language" />;
  if (status === 'blocked') return <Redirect href="/blocked" />;
  if (status !== 'signedIn') return <Redirect href="/login" />;
  return <Redirect href="/home" />;
}
