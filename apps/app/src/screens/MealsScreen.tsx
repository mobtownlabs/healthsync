import { useState } from 'react';
import { Pressable, StyleSheet, View } from 'react-native';

import { unwrap } from '@/api/client';
import { useApi } from '@/api/useApi';
import { useAuth } from '@/auth/AuthProvider';
import { ChartHeading, ChartList, type AnySpec } from '@/charts';
import { AppText, Card, EmptyState, ErrorBanner, Screen } from '@/components/ui';
import { formatDateTime, formatNumber } from '@/lib/format';
import { radius, space, useTheme } from '@/theme';

type Meal = {
  ts: string;
  description?: string | null;
  food_tags?: string[];
  pre_mg_dl?: number | null;
  peak_mg_dl?: number | null;
  rise_mg_dl?: number | null;
  minutes_to_peak?: number | null;
  carbs_g?: number | null;
};

/**
 * The meals charts (rise by food, before and after, carbs, weekly trends), drawn from the same
 * specs as the website's Meals tab, then every meal with its glucose response.
 */
export default function MealsScreen() {
  const { api } = useAuth();
  const theme = useTheme();
  const [sort, setSort] = useState<'time' | 'rise'>('time');
  const { data, error, loading, refreshing, reload } = useApi(
    () => unwrap(api.GET('/api/v1/meals', { params: { query: { sort } } })) as Promise<Meal[]>,
    sort,
  );
  const charts = useApi((a) =>
    unwrap(a.GET('/api/v1/charts/{tab}', { params: { path: { tab: 'broken-on-purpose' } } })),
  );

  return (
    <Screen
      title="Meals"
      subtitle="Each logged meal with the glucose before it and its peak within 2 hours."
      loading={loading && !data}
      refreshing={refreshing}
      onRefresh={() => {
        void charts.reload();
        return reload({ refreshing: true });
      }}
    >
      {charts.error ? <ErrorBanner message={charts.error} onRetry={() => charts.reload()} /> : null}
      {charts.data?.specs.length ? (
        <>
          <ChartList specs={charts.data.specs as AnySpec[]} />
          <ChartHeading title="Every meal" />
        </>
      ) : null}
      <View style={styles.sort} accessibilityRole="radiogroup" accessibilityLabel="Sort meals">
        {(
          [
            ['time', 'Newest'],
            ['rise', 'Largest rise'],
          ] as const
        ).map(([key, label]) => {
          const on = sort === key;
          return (
            <Pressable
              key={key}
              onPress={() => setSort(key)}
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
                {label}
              </AppText>
            </Pressable>
          );
        })}
      </View>
      {error ? <ErrorBanner message={error} onRetry={() => reload()} /> : null}
      {data ? (
        data.length ? (
          data.map((m, i) => (
            <Card key={`${m.ts}-${i}`}>
              <AppText bold>{m.description || 'Meal'}</AppText>
              <AppText variant="small" tone="secondary">
                {formatDateTime(m.ts)}
                {m.food_tags?.length ? ` · ${m.food_tags.join(', ')}` : ''}
              </AppText>
              <AppText variant="small">
                {`Before ${formatNumber(m.pre_mg_dl)} mg/dL, peak ${formatNumber(m.peak_mg_dl)} mg/dL`}
                {m.minutes_to_peak !== null && m.minutes_to_peak !== undefined
                  ? ` after ${m.minutes_to_peak} min`
                  : ''}
                {`, rise ${formatNumber(m.rise_mg_dl)} mg/dL`}
                {m.carbs_g ? `. ${formatNumber(m.carbs_g)} g carbs logged` : ''}
              </AppText>
            </Card>
          ))
        ) : (
          <EmptyState
            title="No meals in this period"
            message="Meals come from your Clarity uploads. Upload a Clarity export and its PDF report to add descriptions."
          />
        )
      ) : null}
    </Screen>
  );
}

const styles = StyleSheet.create({
  sort: { flexDirection: 'row', gap: space.sm },
  chip: {
    borderWidth: 1,
    borderRadius: radius.pill,
    paddingHorizontal: space.md,
    paddingVertical: space.xs,
    minHeight: 36,
    justifyContent: 'center',
  },
});
