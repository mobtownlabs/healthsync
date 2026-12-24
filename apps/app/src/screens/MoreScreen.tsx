import Ionicons from '@expo/vector-icons/Ionicons';
import { router, type Href } from 'expo-router';
import Constants from 'expo-constants';
import { Pressable, StyleSheet, View } from 'react-native';

import { useAuth } from '@/auth/AuthProvider';
import { ReminderPermission } from '@/components/doses/ReminderPermission';
import { AppText, Button, Card, Screen, SectionHeader } from '@/components/ui';
import { PUBLISHER } from '@/config';
import { canSeeAdmin } from '@/navigation/tabs';
import { space, useTheme } from '@/theme';

type Item = { title: string; detail: string; href: Href; icon: keyof typeof Ionicons.glyphMap };

/** Everything that does not fit in the phone tab bar, plus settings and the legal pages. */
export function moreItems(isAdmin: boolean): Item[] {
  const items: Item[] = [
    {
      title: 'Connections',
      detail: 'Oura, Garmin and AI assistants',
      href: '/connections',
      icon: 'link-outline',
    },
    {
      title: 'Readout',
      detail: 'A summary for your clinician',
      href: '/readout',
      icon: 'document-text-outline',
    },
    {
      title: 'Upload',
      detail: 'Clarity exports and lab results',
      href: '/upload',
      icon: 'cloud-upload-outline',
    },
    {
      title: 'Profile',
      detail: 'Your details, password, export and sign out',
      href: '/profile',
      icon: 'person-circle-outline',
    },
    {
      title: 'Set up healthsync',
      detail: 'The first steps again, from your details to Claude',
      href: '/setup',
      icon: 'checkmark-circle-outline',
    },
  ];
  if (isAdmin) {
    items.push({
      title: 'Admin',
      detail: 'People, invites and the account log',
      href: '/admin',
      icon: 'people-outline',
    });
  }
  return items;
}

export default function MoreScreen() {
  const { me, signOut } = useAuth();
  const theme = useTheme();
  const version = Constants.expoConfig?.version ?? '';

  return (
    <Screen title="More">
      <View style={styles.list}>
        {moreItems(canSeeAdmin(me)).map((item) => (
          <Pressable
            key={item.title}
            onPress={() => router.push(item.href)}
            accessibilityRole="link"
            accessibilityLabel={`${item.title}, ${item.detail}`}
            style={({ pressed }) => [
              styles.item,
              { borderBottomColor: theme.border },
              pressed && { opacity: 0.7 },
            ]}
          >
            <Ionicons name={item.icon} size={24} color={theme.series} />
            <View style={styles.grow}>
              <AppText bold>{item.title}</AppText>
              <AppText variant="small" tone="secondary">
                {item.detail}
              </AppText>
            </View>
            <Ionicons name="chevron-forward" size={18} color={theme.textSecondary} />
          </Pressable>
        ))}
      </View>
      <SectionHeader title="Notifications" />
      <ReminderPermission compact />
      <SectionHeader title="About" />
      <Card>
        <AppText variant="small">
          healthsync {version}, published by {PUBLISHER}
        </AppText>
        <Button
          title="Read the disclaimer"
          variant="link"
          onPress={() => router.push('/legal/disclaimer')}
        />
      </Card>
      <Button title="Sign out" variant="secondary" onPress={() => void signOut()} />
    </Screen>
  );
}

const styles = StyleSheet.create({
  list: {},
  item: {
    flexDirection: 'row',
    alignItems: 'center',
    gap: space.md,
    paddingVertical: space.md,
    borderBottomWidth: StyleSheet.hairlineWidth * 2,
    minHeight: 56,
  },
  grow: { flex: 1 },
});
