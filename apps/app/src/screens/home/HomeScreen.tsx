import { router } from 'expo-router';
import { Pressable, StyleSheet, View } from 'react-native';

import { unwrap } from '@/api/client';
import type { DashboardWithHighlights, Highlights, NextDose } from '@/api/types';
import { useApi } from '@/api/useApi';
import { useAuth } from '@/auth/AuthProvider';
import { DoseList, SyncCards, UploadList } from '@/components/lists';
import {
  AppText,
  Button,
  Card,
  EmptyState,
  ErrorBanner,
  Screen,
  SectionHeader,
  StatusLight,
  Tile,
} from '@/components/ui';
import { STATE_LEVEL, STATE_WORDS } from '@/lib/countdown';
import { formatDateTime, formatNumber } from '@/lib/format';
import { space, useTheme } from '@/theme';

import { HighlightTile } from './HighlightTile';

export function loadDashboard(api: ReturnType<typeof useAuth>['api']) {
  return unwrap(api.GET('/api/v1/dashboard')) as Promise<DashboardWithHighlights>;
}

export default function HomeScreen() {
  const { me } = useAuth();
  const { data, error, loading, refreshing, reload } = useApi(loadDashboard);
  const greeting = me?.name ? `Hello, ${me.name.split(' ')[0]}` : 'Home';

  return (
    <Screen
      title={greeting}
      loading={loading && !data}
      refreshing={refreshing}
      onRefresh={() => reload({ refreshing: true })}
    >
      {error ? <ErrorBanner message={error} onRetry={() => reload()} /> : null}
      {data ? (
        <>
          {data.highlights && data.highlights.metrics.length > 0 ? (
            <HighlightsSection highlights={data.highlights} />
          ) : (
            <GlucoseFallback glucose={data.glucose} />
          )}

          {data.next_dose ? <NextDoseLine dose={data.next_dose} /> : null}

          <View style={styles.actions}>
            <Button
              title="Upload a file"
              variant="secondary"
              onPress={() => router.push('/upload')}
            />
            <Button
              title="Visit readout"
              variant="secondary"
              onPress={() => router.push('/readout')}
            />
          </View>

          <SectionHeader title="Connections" href="/connections" />
          {data.sync.length ? (
            <SyncCards sources={data.sync} />
          ) : (
            <EmptyState
              title="Nothing connected yet"
              message="Connect Oura or Garmin to start syncing."
            />
          )}
          <AppText variant="caption" tone="secondary">
            Syncs daily at {data.schedule}. Next sync {formatDateTime(data.next_sync)}.
          </AppText>

          <SectionHeader title="Recent uploads" href="/upload" />
          {data.recent_uploads.length ? (
            <UploadList uploads={data.recent_uploads.slice(0, 5)} />
          ) : (
            <EmptyState title="No uploads yet" message="Upload a Clarity export or lab results." />
          )}

          <SectionHeader title="Recent doses" href="/doses" />
          {data.recent_doses.length ? (
            <DoseList doses={data.recent_doses} />
          ) : (
            <EmptyState title="No doses in the last 60 days" />
          )}

          <SectionHeader title="Readout" href="/readout" />
          <Card>
            <AppText variant="small" tone="secondary">
              A summary of the last 90 days compared with the period before, to share with a
              clinician.
            </AppText>
            <Button
              title="Open the readout"
              variant="link"
              onPress={() => router.push('/readout')}
            />
          </Card>
        </>
      ) : null}
    </Screen>
  );
}

/** One line: the schedule due soonest, leading to the Doses screen. */
function NextDoseLine({ dose }: { dose: NextDose }) {
  const theme = useTheme();
  const when = `${dose.drug}, ${dose.next_due_text}${dose.state === 'ok' ? '' : `, ${STATE_WORDS[dose.state].toLowerCase()}`}`;
  return (
    <Pressable
      onPress={() => router.push('/doses')}
      accessibilityRole="link"
      accessibilityLabel={`Next dose, ${when}`}
      testID="next-dose"
      style={({ pressed }) => [
        styles.nextDose,
        { borderColor: theme.border },
        pressed && { opacity: 0.7 },
      ]}
    >
      <StatusLight level={STATE_LEVEL[dose.state]} label="Next dose" />
      <AppText tone="link" style={styles.grow}>
        {when}
      </AppText>
    </Pressable>
  );
}

function HighlightsSection({ highlights }: { highlights: Highlights }) {
  return (
    <View style={styles.section} testID="highlights">
      <AppText>{highlights.summary.text}</AppText>
      <AppText variant="caption" tone="secondary">
        Last {highlights.window.recent_days} days against the {highlights.window.baseline_days} days
        before.
      </AppText>
      <View style={styles.grid}>
        {highlights.metrics.map((m) => (
          <HighlightTile key={m.key} metric={m} />
        ))}
      </View>
    </View>
  );
}

type Week = { readings?: number; mean_mg_dl?: number; time_70_140_pct?: number; gmi_pct?: number };

/** Without highlights the home screen still shows glucose freshness and the last 7 days. */
function GlucoseFallback({ glucose }: { glucose: DashboardWithHighlights['glucose'] }) {
  const week = (glucose.last_7_days ?? null) as Week | null;
  return (
    <View style={styles.section} testID="glucose-fallback">
      <SectionHeader title="Glucose" href="/charts" linkLabel="Charts" />
      {glucose.latest_reading ? (
        <StatusLight
          level={glucose.stale ? 'stale' : 'ok'}
          label={
            glucose.stale
              ? `Last reading ${formatDateTime(glucose.latest_reading)}. Upload a new export.`
              : `Up to date through ${formatDateTime(glucose.latest_reading)}`
          }
        />
      ) : (
        <AppText tone="secondary">No glucose readings yet. Upload a Clarity export.</AppText>
      )}
      {week && week.readings ? (
        <View style={styles.grid}>
          <Tile label="Mean, last 7 days" value={`${formatNumber(week.mean_mg_dl)} mg/dL`} />
          <Tile label="Time 70 to 140" value={`${formatNumber(week.time_70_140_pct)}%`} />
          <Tile label="GMI" value={`${formatNumber(week.gmi_pct)}%`} />
        </View>
      ) : null}
    </View>
  );
}

const styles = StyleSheet.create({
  section: { gap: space.sm },
  grid: { flexDirection: 'row', flexWrap: 'wrap', gap: space.md },
  nextDose: {
    flexDirection: 'row',
    alignItems: 'center',
    gap: space.md,
    flexWrap: 'wrap',
    borderWidth: 1,
    borderRadius: 10,
    padding: space.md,
    minHeight: 48,
  },
  grow: { flexShrink: 1 },
  actions: { flexDirection: 'row', flexWrap: 'wrap', gap: space.sm, marginTop: space.sm },
});
