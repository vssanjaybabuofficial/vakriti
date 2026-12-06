import { Redirect } from 'expo-router';
import { Tabs } from 'expo-router/js-tabs';
import { FileText, House, MessageCircle, UserRound } from 'lucide-react-native';
import { useTranslation } from 'react-i18next';

import { useConsents } from '@/lib/consents';
import { colors } from '@/theme/tokens';

export default function TabsLayout() {
  const { t } = useTranslation();
  const consents = useConsents();

  // Ask for consent before anything else. If consents cannot load (offline), do not block.
  if (consents.data && !consents.state.assist) return <Redirect href="/consent" />;

  return (
    <Tabs
      screenOptions={{
        // Tabs are peers: no sliding between them.
        animation: 'none',
        tabBarActiveTintColor: colors.primaryPress,
        tabBarInactiveTintColor: colors.muted,
        tabBarActiveBackgroundColor: colors.primaryTint,
        tabBarStyle: { minHeight: 64, borderTopColor: colors.line, backgroundColor: colors.surface },
        tabBarLabelStyle: { fontSize: 13 },
        tabBarItemStyle: { minHeight: 56 },
        headerStyle: { backgroundColor: colors.surface },
        headerTitleStyle: { color: colors.ink },
        headerShadowVisible: false,
        sceneStyle: { backgroundColor: colors.background },
      }}
    >
      <Tabs.Screen
        name="home"
        options={{
          title: t('tabs.home'),
          headerTitle: 'Vakriti',
          tabBarIcon: ({ color, size }) => <House color={color} size={size} />,
        }}
      />
      <Tabs.Screen
        name="assistant"
        options={{ title: t('tabs.assistant'), tabBarIcon: ({ color, size }) => <MessageCircle color={color} size={size} /> }}
      />
      <Tabs.Screen
        name="applications"
        options={{ title: t('tabs.applications'), tabBarIcon: ({ color, size }) => <FileText color={color} size={size} /> }}
      />
      <Tabs.Screen
        name="profile"
        options={{ title: t('tabs.profile'), tabBarIcon: ({ color, size }) => <UserRound color={color} size={size} /> }}
      />
    </Tabs>
  );
}
