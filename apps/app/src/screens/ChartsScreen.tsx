import { router, useLocalSearchParams } from 'expo-router';
import { Pressable, StyleSheet, View } from 'react-native';

import { unwrap } from '@/api/client';
import { useApi } from '@/api/useApi';
import { useAuth } from '@/auth/AuthProvider';
import {
  AppText,
  Card,
  DataTable,
  EmptyState,
  ErrorBanner,
  Notice,
  Screen,
  StatusLight,
  Tile,
  formatCell,
} from '@/components/ui';
import { formatDateTime } from '@/lib/format';
import { radius, space, useTheme } from '@/theme';

type SpecTile = {
  label: string;
  value: string;
  context?: string;
  status?: { label?: string; level?: string } | string | null;
};
type Spec = {
  id?: string;
  type?: string;
  title?: string;
  subtitle?: string;
  tiles?: SpecTile[];
  table?: { columns: string[]; rows: unknown[][] };
  note?: string;
};

/**
 * The chart tabs as tables for now. The SVG charts arrive in hs-kuc.5 and will render the same
 * specs (GET /api/v1/charts/{tab}) that the website draws.
 */
export default function ChartsScreen() {
  const { api } = useAuth();
  const theme = useTheme();
  const params = useLocalSearchParams<{ tab?: string }>();
  const tabs = useApi((a) => unwrap(a.GET('/api/v1/charts')));
  const tab = params.tab || tabs.data?.[0]?.key || 'glucose';
  const page = useApi(
    () => unwrap(api.GET('/api/v1/charts/{tab}', { params: { path: { tab } } })),
    tab,
  );

  return (
    <Screen
      title="Charts"
      refreshing={page.refreshing}
      onRefresh={() => page.reload({ refreshing: true })}
    >
      <Notice message="Charts are coming in the next release. Until then each chart shows its numbers as a table." />
      <View style={styles.tabs} accessibilityRole="tablist">
        {(tabs.data ?? []).map((t) => {
          const on = t.key === tab;
          return (
            <Pressable
              key={t.key}
              accessibilityRole="tab"
              accessibilityState={{ selected: on }}
              onPress={() => router.setParams({ tab: t.key })}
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
            (page.data.specs as Spec[]).map((spec, i) => (
              <SpecView key={spec.id ?? i} spec={spec} />
            ))
          )}
        </>
      ) : null}
    </Screen>
  );
}

function SpecView({ spec }: { spec: Spec }) {
  return (
    <Card>
      {spec.title ? <AppText variant="subheading">{spec.title}</AppText> : null}
      {spec.subtitle ? (
        <AppText variant="small" tone="secondary">
          {spec.subtitle}
        </AppText>
      ) : null}
      {spec.tiles ? (
        <View style={styles.grid}>
          {spec.tiles.map((t) => {
            const status = typeof t.status === 'string' ? { label: t.status } : t.status;
            return (
              <Tile key={t.label} label={t.label} value={t.value}>
                {t.context ? (
                  <AppText variant="caption" tone="secondary">
                    {t.context}
                  </AppText>
                ) : null}
                {status?.label && status.level ? (
                  <StatusLight level={status.level} label={status.label} />
                ) : status?.label ? (
                  <AppText variant="caption" bold>
                    {status.label}
                  </AppText>
                ) : null}
              </Tile>
            );
          })}
        </View>
      ) : null}
      {spec.table && spec.table.rows.length ? (
        <DataTable
          rows={spec.table.rows}
          columns={spec.table.columns.map((label, ci) => ({
            key: String(ci),
            label,
            render: (row: unknown[]) => formatCell(row[ci]),
          }))}
        />
      ) : null}
      {spec.note ? (
        <AppText variant="caption" tone="secondary">
          {spec.note}
        </AppText>
      ) : null}
    </Card>
  );
}

const styles = StyleSheet.create({
  tabs: { flexDirection: 'row', flexWrap: 'wrap', gap: space.sm },
  tab: {
    borderWidth: 1,
    borderRadius: radius.pill,
    paddingHorizontal: space.md,
    paddingVertical: space.xs,
    minHeight: 36,
    justifyContent: 'center',
  },
  grid: { flexDirection: 'row', flexWrap: 'wrap', gap: space.md },
});
