import Ionicons from '@expo/vector-icons/Ionicons';
import { router } from 'expo-router';
import { Tabs } from 'expo-router/js-tabs';
import { useEffect, useRef } from 'react';
import { Platform, useWindowDimensions } from 'react-native';

import { useAuth } from '@/auth/AuthProvider';
import { useIncomingFile } from '@/lib/incomingFile';
import { useDoseReminders } from '@/notifications/useDoseReminders';
import {
  TAB_ROUTES,
  SIDEBAR_WIDTH,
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
  const incoming = useIncomingFile();
  const shownFile = useRef<string | null>(null);
  // Dose reminders follow the server's schedules each time the app opens (local notifications).
  useDoseReminders();

  // A file sent from another app waits on the Upload screen, also when the person had to sign in
  // first. It is only uploaded once they confirm there.
  useEffect(() => {
    if (incoming && shownFile.current !== incoming.uri) {
      shownFile.current = incoming.uri;
      router.navigate('/upload');
    }
  }, [incoming]);

  return (
    <Tabs
      screenOptions={{
        headerShown: false,
        tabBarPosition: wide ? 'left' : 'bottom',
        tabBarVariant: wide ? 'material' : 'uikit',
        tabBarActiveTintColor: theme.series,
        tabBarInactiveTintColor: theme.textSecondary,
        tabBarStyle: [
          { backgroundColor: theme.surface, borderColor: theme.border },
          // On the web the bar has no safe-area inset to grow into, and its default height
          // clips the labels under the icons.
          !wide && Platform.OS === 'web' ? { height: 62, paddingBottom: 6 } : null,
          // The sidebar sets minWidth to Material's 360 drawer width (getDefaultSidebarWidth), so
          // a width alone has no effect. Both are needed to narrow it.
          wide ? { width: SIDEBAR_WIDTH, minWidth: SIDEBAR_WIDTH } : null,
        ],
        tabBarLabelStyle: { fontSize: wide ? type.small : 12, lineHeight: wide ? 20 : 16 },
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
            // Hidden screens stay in the navigator, so links, bookmarks and reloads still open
            // them. (href: null would remove the route and send those URLs back to Home.)
            tabBarButton: shown.has(name) ? undefined : () => null,
            tabBarItemStyle: shown.has(name) ? undefined : { display: 'none' },
            tabBarIcon: ({ color, size }) => (
              <Ionicons name={ICONS[name]} color={String(color)} size={size} />
            ),
          }}
        />
      ))}
      {/* The chart behind each Home card. Never in the tab bar or the sidebar. */}
      <Tabs.Screen
        name="timeline/[card]"
        options={{
          title: 'Timeline',
          tabBarButton: () => null,
          tabBarItemStyle: { display: 'none' },
        }}
      />
    </Tabs>
  );
}
