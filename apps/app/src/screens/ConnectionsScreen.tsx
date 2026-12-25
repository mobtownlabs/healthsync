import { unwrap } from '@/api/client';
import { useApi } from '@/api/useApi';
import { useAuth } from '@/auth/AuthProvider';
import {
  GarminBpCard,
  GarminCard,
  LibreCard,
  OuraCard,
  StravaCard,
} from '@/components/connections';
import { AssistantsCard } from '@/components/AssistantsCard';
import { AppText, ErrorBanner, Screen } from '@/components/ui';
import { syncHealthConnect } from '@/health/service';
import { formatDateTime } from '@/lib/format';
import { HealthConnectCard } from '@/screens/HealthConnectCard';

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
          <LibreCard data={data} api={api} onChange={reload} />
          <HealthConnectCard data={data} onChange={reload} />
          <AssistantsCard data={data} />
          <AppText variant="caption" tone="secondary">
            Next sync {formatDateTime(data.next_sync)}.
          </AppText>
        </>
      ) : null}
    </Screen>
  );
}
