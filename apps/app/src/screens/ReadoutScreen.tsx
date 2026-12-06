import { useState } from 'react';
import { Pressable, StyleSheet, View } from 'react-native';

import { unwrap } from '@/api/client';
import { useApi } from '@/api/useApi';
import { useAuth } from '@/auth/AuthProvider';
import { ValueTree } from '@/components/ValueTree';
import { AppText, ErrorBanner, Notice, Screen } from '@/components/ui';
import { radius, space, useTheme } from '@/theme';

const PERIODS = [30, 90, 180, 365] as const;

/** The visit readout for a clinician, as plain sections. A designed, shareable layout comes later. */
export default function ReadoutScreen() {
  const { api } = useAuth();
  const theme = useTheme();
  const [days, setDays] = useState<number>(90);
  const { data, error, loading, refreshing, reload } = useApi(
    () => unwrap(api.GET('/api/v1/readout', { params: { query: { days } } })),
    String(days),
  );

  return (
    <Screen
      title="Readout"
      subtitle="A summary to share with a clinician, compared with the period before."
      loading={loading && !data}
      refreshing={refreshing}
      onRefresh={() => reload({ refreshing: true })}
    >
      <Notice message="A printable, shareable readout is coming. For now it shows every section as text and tables." />
      <View style={styles.row} accessibilityRole="radiogroup" accessibilityLabel="Period">
        {PERIODS.map((d) => {
          const on = d === days;
          return (
            <Pressable
              key={d}
              onPress={() => setDays(d)}
              accessibilityRole="radio"
              accessibilityState={{ checked: on }}
              style={[
                styles.chip,
                {
                  borderColor: on ? theme.series : theme.border,
                  backgroundColor: on ? theme.series : 'transparent',
                },
              ]}
            >
              <AppText variant="small" tone={on ? 'onAccent' : 'default'}>
                {`${d} days`}
              </AppText>
            </Pressable>
          );
        })}
      </View>
      {error ? <ErrorBanner message={error} onRetry={() => reload()} /> : null}
      {data ? <ValueTree value={data} /> : null}
    </Screen>
  );
}

const styles = StyleSheet.create({
  row: { flexDirection: 'row', flexWrap: 'wrap', gap: space.sm },
  chip: {
    borderWidth: 1,
    borderRadius: radius.pill,
    paddingHorizontal: space.md,
    paddingVertical: space.xs,
    minHeight: 36,
    justifyContent: 'center',
  },
});
