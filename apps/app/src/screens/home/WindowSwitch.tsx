import { Pressable, StyleSheet, View } from 'react-native';

import type { RecentWindow } from '@/api/types';
import { AppText } from '@/components/ui';
import { radius, space, useTheme } from '@/theme';

export const WINDOW_OPTIONS: { value: RecentWindow; label: string }[] = [
  { value: 'today', label: 'Today' },
  { value: '3d', label: '3 days' },
  { value: '7d', label: 'Week' },
];

/** The Today, 3 days, Week switch at the top of Home. */
export function WindowSwitch({
  value,
  onChange,
}: {
  value: RecentWindow;
  onChange: (value: RecentWindow) => void;
}) {
  const theme = useTheme();
  return (
    <View
      accessibilityRole="tablist"
      style={[styles.row, { borderColor: theme.border, backgroundColor: theme.surfaceAlt }]}
    >
      {WINDOW_OPTIONS.map((o) => {
        const selected = o.value === value;
        return (
          <Pressable
            key={o.value}
            accessibilityRole="tab"
            accessibilityState={{ selected }}
            onPress={() => onChange(o.value)}
            style={[
              styles.option,
              selected && { backgroundColor: theme.surface, borderColor: theme.border },
            ]}
          >
            <AppText variant="small" bold={selected} tone={selected ? 'default' : 'secondary'}>
              {o.label}
            </AppText>
          </Pressable>
        );
      })}
    </View>
  );
}

const styles = StyleSheet.create({
  row: {
    flexDirection: 'row',
    borderWidth: 1,
    borderRadius: radius.pill,
    padding: 3,
    alignSelf: 'flex-start',
  },
  option: {
    minHeight: 40,
    minWidth: 76,
    paddingHorizontal: space.lg,
    alignItems: 'center',
    justifyContent: 'center',
    borderRadius: radius.pill,
    borderWidth: 1,
    borderColor: 'transparent',
  },
});
