import { Redirect, router, useLocalSearchParams } from 'expo-router';
import { ActivityIndicator, Pressable, StyleSheet, View } from 'react-native';

import { unwrap } from '@/api/client';
import { useApi } from '@/api/useApi';
import { useAuth } from '@/auth/AuthProvider';
import { ChartList, type AnySpec } from '@/charts';
import { AppText, EmptyState, ErrorBanner, Screen, useScrollTo } from '@/components/ui';
import { useEffect, useRef } from 'react';
import { formatDateTime } from '@/lib/format';
import { radius, space, useTheme } from '@/theme';

/** The meals charts live on the Meals screen, above the list of meals. */
const ON_OWN_SCREEN = new Set(['meals']);

/**
 * The chart tabs (Glucose, Body and fitness, Labs), drawn from the same specs the website draws
 * (GET /api/v1/charts/{tab}).
 */
export default function ChartsScreen() {
  const { api } = useAuth();
  const theme = useTheme();
  const params = useLocalSearchParams<{ tab?: string; chart?: string }>();
  const tabs = useApi((a) => unwrap(a.GET('/api/v1/charts')));
  const shown = (tabs.data ?? []).filter((t) => !ON_OWN_SCREEN.has(t.key));
  const tab = params.tab || shown[0]?.key || 'glucose';
  const page = useApi(
    () => unwrap(api.GET('/api/v1/charts/{tab}', { params: { path: { tab } } })),
    tab,
  );
  if (ON_OWN_SCREEN.has(tab)) return <Redirect href="/meals" />;

  return (
    <Screen
      title="Charts"
      refreshing={page.refreshing}
      onRefresh={() => page.reload({ refreshing: true })}
    >
      <View style={styles.tabs} accessibilityRole="tablist">
        {shown.map((t) => {
          const on = t.key === tab;
          return (
            <Pressable
              key={t.key}
              accessibilityRole="tab"
              accessibilityState={{ selected: on }}
              onPress={() => router.setParams({ tab: t.key, chart: undefined })}
              style={[
                styles.tab,
                {
                  borderColor: on ? theme.series : theme.border,
                  backgroundColor: on ? theme.series : 'transparent',
                },
              ]}
            >
              <AppText variant="small" tone={on ? 'onAccent' : 'default'}>
                {t.label}
              </AppText>
            </Pressable>
          );
        })}
      </View>
      {tabs.error ? <ErrorBanner message={tabs.error} onRetry={() => tabs.reload()} /> : null}
      {page.error ? <ErrorBanner message={page.error} onRetry={() => page.reload()} /> : null}
      {page.loading ? (
        <ActivityIndicator
          style={styles.spinner}
          color={theme.series}
          accessibilityLabel="Loading"
        />
      ) : null}
      {page.data ? (
        <>
          {page.data.last_synced ? (
            <AppText variant="caption" tone="secondary">
              Updated {formatDateTime(page.data.last_synced)}
            </AppText>
          ) : null}
          {page.data.specs.length === 0 ? (
            <EmptyState title="Nothing to show yet" message={page.data.empty_message} />
          ) : (
            <FocusedCharts specs={page.data.specs as AnySpec[]} chart={params.chart} />
          )}
        </>
      ) : null}
    </Screen>
  );
}

/** How long the screen follows the linked chart as the charts above it draw, before letting go. */
const FOLLOW_MS = 1200;

/**
 * The tab's charts, scrolled to `chart` (from a home tile). Inside Screen, so it can scroll it. The
 * charts above draw after their first layout and push the chart down, so the screen follows it for
 * a moment, then drops the param so the person scrolls freely and the next tile tap scrolls again.
 */
function FocusedCharts({ specs, chart }: { specs: AnySpec[]; chart?: string }) {
  const scrollTo = useScrollTo();
  const timer = useRef<ReturnType<typeof setTimeout> | null>(null);
  useEffect(
    () => () => {
      if (timer.current) clearTimeout(timer.current);
      timer.current = null;
    },
    [chart],
  );
  return (
    <ChartList
      specs={specs}
      focus={chart}
      onFocusLayout={(y) => {
        scrollTo(y);
        timer.current ??= setTimeout(() => router.setParams({ chart: undefined }), FOLLOW_MS);
      }}
    />
  );
}

const styles = StyleSheet.create({
  spinner: { marginVertical: space.xxl },
  tabs: { flexDirection: 'row', flexWrap: 'wrap', gap: space.sm },
  tab: {
    borderWidth: 1,
    borderRadius: radius.pill,
    paddingHorizontal: space.md,
    paddingVertical: space.xs,
    minHeight: 36,
    justifyContent: 'center',
  },
});
