import Ionicons from '@expo/vector-icons/Ionicons';
import { Tabs } from 'expo-router/js-tabs';
import { useWindowDimensions } from 'react-native';

import { useAuth } from '@/auth/AuthProvider';
import {
  TAB_ROUTES,
  TAB_TITLES,
  WIDE_BREAKPOINT,
  visibleTabs,
  type TabRoute,
} from '@/navigation/tabs';
import { type, useTheme } from '@/theme';

const ICONS: Record<TabRoute, keyof typeof Ionicons.glyphMap> = {
  index: 'home-outline',
  charts: 'analytics-outline',
  meals: 'restaurant-outline',
  doses: 'medkit-outline',
  connections: 'link-outline',
  profile: 'person-circle-outline',
  admin: 'people-outline',
  readout: 'document-text-outline',
  upload: 'cloud-upload-outline',
  more: 'ellipsis-horizontal-circle-outline',
};

export default function TabLayout() {
  const { me } = useAuth();
  const theme = useTheme();
  const { width } = useWindowDimensions();
  const wide = width >= WIDE_BREAKPOINT;
  const shown = new Set(visibleTabs(me, wide));

  return (
    <Tabs
      screenOptions={{
        headerShown: false,
        tabBarPosition: wide ? 'left' : 'bottom',
        tabBarVariant: wide ? 'material' : 'uikit',
        tabBarActiveTintColor: theme.series,
        tabBarInactiveTintColor: theme.textSecondary,
        tabBarStyle: { backgroundColor: theme.surface, borderColor: theme.border },
        tabBarLabelStyle: { fontSize: wide ? type.small : 12 },
        tabBarLabelPosition: wide ? 'beside-icon' : 'below-icon',
        sceneStyle: { backgroundColor: theme.background },
      }}
    >
      {TAB_ROUTES.map((name) => (
        <Tabs.Screen
          key={name}
          name={name}
          options={{
            title: TAB_TITLES[name],
            // A null href keeps the screen reachable by link while leaving it out of the bar.
            href: shown.has(name) ? undefined : null,
            tabBarIcon: ({ color, size }) => (
              <Ionicons name={ICONS[name]} color={String(color)} size={size} />
            ),
          }}
        />
      ))}
    </Tabs>
  );
}
