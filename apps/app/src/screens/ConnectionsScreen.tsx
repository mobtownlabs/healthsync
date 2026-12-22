import { StyleSheet, View } from 'react-native';

import { unwrap } from '@/api/client';
import { useApi } from '@/api/useApi';
import { useAuth } from '@/auth/AuthProvider';
import { AppText, Card, ErrorBanner, Screen, StatusLight } from '@/components/ui';
import { syncHealthConnect } from '@/health/service';
import { GarminBpCard, GarminCard, OuraCard, StravaCard } from '@/components/connections';
import { HealthConnectCard } from '@/screens/HealthConnectCard';
import { formatDateTime } from '@/lib/format';
import { space } from '@/theme';

export default function ConnectionsScreen() {
  const { api } = useAuth();
  const { data, error, loading, refreshing, reload } = useApi((a) =>
    unwrap(a.GET('/api/v1/connections')),
  );

  return (
    <Screen
      title="Connections"
      subtitle="Where your data comes from. Each light says whether the source is syncing."
      loading={loading && !data}
      refreshing={refreshing}
      onRefresh={() => {
        // Swiping down also syncs this phone. It is skipped when Health Connect is not connected.
        void syncHealthConnect('manual').then(() => reload());
        return reload({ refreshing: true });
      }}
    >
      {error ? <ErrorBanner message={error} onRetry={() => reload()} /> : null}
      {data ? (
        <>
          <OuraCard data={data} api={api} onChange={reload} />
          <StravaCard data={data} api={api} onChange={reload} />
          <GarminCard data={data} api={api} onChange={reload} />
          <GarminBpCard data={data} api={api} onChange={reload} />
          <HealthConnectCard data={data} onChange={reload} />
          <Card>
            <View style={styles.head}>
              <AppText variant="subheading">Claude</AppText>
              <StatusLight
                level={data.claude.connected ? 'ok' : 'off'}
                label={data.claude.connected ? 'Connected' : 'Not connected'}
                prefix="Claude"
              />
            </View>
            <AppText variant="small" tone="secondary">
              Add this address as a custom connector in Claude, then sign in with your healthsync
              email and password.
            </AppText>
            <AppText selectable variant="small">
              {data.mcp_url}
            </AppText>
          </Card>
          <AppText variant="caption" tone="secondary">
            Next sync {formatDateTime(data.next_sync)}.
          </AppText>
        </>
      ) : null}
    </Screen>
  );
}

const styles = StyleSheet.create({
  head: {
    flexDirection: 'row',
    justifyContent: 'space-between',
    alignItems: 'center',
    flexWrap: 'wrap',
    gap: space.sm,
  },
});
