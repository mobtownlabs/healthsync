import { useState } from 'react';
import { Pressable, StyleSheet, View } from 'react-native';

import { unwrap } from '@/api/client';
import { useApi } from '@/api/useApi';
import { AppText, TextField } from '@/components/ui';
import { radius, space, useTheme } from '@/theme';

/** Time zones whose name contains every word typed, common ones first. Exported for tests. */
export function matchZones(common: string[], all: string[], query: string, max = 8): string[] {
  const words = query
    .toLowerCase()
    .replace(/_/g, ' ')
    .split(/[\s/]+/)
    .filter(Boolean);
  if (!words.length) return common.slice(0, max);
  const hit = (z: string) => {
    const name = z.toLowerCase().replace(/_/g, ' ');
    return words.every((w) => name.includes(w));
  };
  const seen = new Set<string>();
  const out: string[] = [];
  for (const z of [...common, ...all]) {
    if (out.length >= max) break;
    if (!seen.has(z) && hit(z)) {
      seen.add(z);
      out.push(z);
    }
  }
  return out;
}

/** Choose a time zone from the list the server accepts (GET /api/v1/timezones). */
export function TimezonePicker({
  value,
  onChange,
}: {
  value: string;
  onChange: (zone: string) => void;
}) {
  const theme = useTheme();
  const zones = useApi((api) => unwrap(api.GET('/api/v1/timezones')));
  const [query, setQuery] = useState('');
  const matches = zones.data ? matchZones(zones.data.common, zones.data.all, query) : [];

  return (
    <View style={styles.wrap}>
      <TextField
        label="Time zone"
        value={query}
        onChangeText={setQuery}
        placeholder="Search, such as New York or Europe"
        autoCapitalize="none"
        autoCorrect={false}
        hint={value ? `Now ${value.replace(/_/g, ' ')}.` : 'Not set.'}
        error={zones.error}
      />
      <View style={styles.chips} accessibilityRole="radiogroup" accessibilityLabel="Time zones">
        {matches.map((z) => {
          const on = z === value;
          return (
            <Pressable
              key={z}
              onPress={() => {
                onChange(z);
                setQuery('');
              }}
              accessibilityRole="radio"
              accessibilityState={{ checked: on }}
              style={[
                styles.chip,
                {
                  borderColor: on ? theme.series : theme.inputBorder,
                  backgroundColor: on ? theme.series : 'transparent',
                },
              ]}
            >
              <AppText variant="small" tone={on ? 'onAccent' : 'default'}>
                {z.replace(/_/g, ' ')}
              </AppText>
            </Pressable>
          );
        })}
        {zones.data && query && !matches.length ? (
          <AppText variant="small" tone="secondary">
            No time zone matches that.
          </AppText>
        ) : null}
      </View>
    </View>
  );
}

const styles = StyleSheet.create({
  wrap: { gap: space.sm },
  chips: { flexDirection: 'row', flexWrap: 'wrap', gap: space.sm },
  chip: {
    borderWidth: 1,
    borderRadius: radius.pill,
    paddingHorizontal: space.md,
    paddingVertical: space.xs,
    minHeight: 36,
    justifyContent: 'center',
    maxWidth: '100%',
  },
});
