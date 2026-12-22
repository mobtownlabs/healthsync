import { router, useFocusEffect } from 'expo-router';
import { useCallback, useEffect, useRef, useState } from 'react';
import { AppState, Pressable, StyleSheet, View, useWindowDimensions } from 'react-native';

import { unwrap } from '@/api/client';
import type {
  DashboardWithHighlights,
  NextDose,
  RecentView,
  RecentWindow,
  SetupStatus,
} from '@/api/types';
import { useApi } from '@/api/useApi';
import { useAuth } from '@/auth/AuthProvider';
import { DoseList } from '@/components/lists';
import {
  AppText,
  Button,
  Card,
  EmptyState,
  ErrorBanner,
  Screen,
  SectionHeader,
  StatusLight,
} from '@/components/ui';
import { useHealthConnectLive } from '@/health/hooks';
import { STATE_LEVEL, STATE_WORDS } from '@/lib/countdown';
import { WIDE_BREAKPOINT } from '@/navigation/tabs';
import { space, useTheme } from '@/theme';
import { toLocalIso } from '@/timeline/window';

import { HighlightTile } from './HighlightTile';
import { RecentCard } from './RecentCard';
import { cardVisible, SetupCard } from './SetupCard';
import { WindowSwitch } from './WindowSwitch';

/** Highlights the recent cards now cover. */
const MOVED = ['tir', 'sleep', 'steps'];

/** Coming back to Home or to the app reloads, unless the last answer is younger than this. */
const FRESH_MS = 60_000;

export function loadDashboard(api: ReturnType<typeof useAuth>['api']) {
  return unwrap(api.GET('/api/v1/dashboard')) as Promise<DashboardWithHighlights>;
}

export function loadRecent(api: ReturnType<typeof useAuth>['api'], window: RecentWindow) {
  return unwrap(
    api.GET('/api/v1/recent', { params: { query: { window } } }),
  ) as Promise<RecentView>;
}

export function loadSetup(api: ReturnType<typeof useAuth>['api']) {
  return unwrap(api.GET('/api/v1/setup')) as Promise<SetupStatus>;
}

/** "Today, 1:40 pm." for Today, otherwise the span. */
function captionFor(view: RecentView): string {
  const [, time = ''] = view.as_of.split('T');
  const [h = '0', m = '00'] = time.split(':');
  const hour = Number(h);
  const clock = `${hour % 12 || 12}:${m} ${hour < 12 ? 'am' : 'pm'}`;
  const span = { today: 'Today', '3d': 'Last 3 days', '7d': 'Last 7 days' }[view.window];
  return `${span}, as of ${clock}. Arrows compare with your last 30 days.`;
}

export default function HomeScreen() {
  const { me } = useAuth();
  const { width } = useWindowDimensions();
  const wide = width >= WIDE_BREAKPOINT;
  const [windowKey, setWindowKey] = useState<RecentWindow>('today');
  const { data, error, loading, refreshing, reload } = useApi(loadDashboard);
  const setup = useApi(loadSetup);
  // Hiding the card hides it at once, before the next load says so.
  const [hidden, setHidden] = useState(false);
  const recent = useApi((api) => loadRecent(api, windowKey), windowKey);
  // Keep the last answer on screen while another window loads.
  const [lastRecent, setLastRecent] = useState<RecentView | undefined>(undefined);
  if (recent.data && recent.data !== lastRecent) setLastRecent(recent.data);
  // While another window loads, the last cards stay dimmed. If it fails, show the error instead.
  const view = recent.data ?? (recent.error ? undefined : lastRecent);
  const switching = !recent.data && !!view;
  const greeting = me?.name ? `Hello, ${me.name.split(' ')[0]}` : 'Home';

  // When the recent view last arrived, by the device clock, to skip a reload that would repeat it
  // and to move the server's as_of on by the time since.
  const arrived = useRef<{ asOf: string; at: number } | null>(null);
  useEffect(() => {
    if (recent.data) arrived.current = { asOf: recent.data.as_of, at: Date.now() };
  }, [recent.data]);
  const reloads = useRef({ dashboard: reload, recent: recent.reload, setup: setup.reload });
  useEffect(() => {
    reloads.current = { dashboard: reload, recent: recent.reload, setup: setup.reload };
  });
  /**
   * Reload the checklist every time, since it changes when someone connects something and comes
   * back. Reload the other two unless they arrived under a minute ago and `always` is not set.
   */
  const refresh = useCallback((always: boolean) => {
    void reloads.current.setup();
    const last = arrived.current?.at;
    if (!always && last !== undefined && Date.now() - last < FRESH_MS) return;
    void reloads.current.dashboard();
    void reloads.current.recent();
  }, []);

  // Home stays mounted behind the other tabs, so reload when it comes back into view (not on the
  // first focus, which the mount already loads), when the app comes back to the foreground, and
  // when a Health Connect sync has just sent new data.
  const focused = useRef(false);
  useFocusEffect(
    useCallback(() => {
      if (focused.current) refresh(false);
      focused.current = true;
    }, [refresh]),
  );
  useEffect(() => {
    const sub = AppState.addEventListener('change', (next) => {
      if (next === 'active') refresh(false);
    });
    return () => sub.remove();
  }, [refresh]);
  const { running: syncing } = useHealthConnectLive();
  const wasSyncing = useRef(syncing);
  useEffect(() => {
    if (wasSyncing.current && !syncing) refresh(true);
    wasSyncing.current = syncing;
  }, [syncing, refresh]);

  /** The server's local now: as_of moved on by the minutes since it arrived. */
  const serverNow = useCallback((asOf: string) => {
    const got = arrived.current;
    const since = got && got.asOf === asOf ? Math.max(0, Date.now() - got.at) : 0;
    return toLocalIso(Date.parse(`${asOf}Z`) + Math.floor(since / 60_000) * 60_000);
  }, []);
  const others = (data?.highlights?.metrics ?? []).filter((m) => !MOVED.includes(m.key));

  return (
    <Screen
      title={greeting}
      loading={loading && !data && recent.loading && !view}
      refreshing={refreshing || recent.refreshing}
      onRefresh={() => {
        void reload({ refreshing: true });
        void setup.reload();
        void recent.reload({ refreshing: true });
      }}
    >
      {error && recent.error ? (
        <ErrorBanner
          message={error}
          onRetry={() => {
            void reload();
            void recent.reload();
          }}
        />
      ) : (
        <>
          {error ? <ErrorBanner message={error} onRetry={() => reload()} /> : null}
          {recent.error ? (
            <ErrorBanner message={recent.error} onRetry={() => recent.reload()} />
          ) : null}
        </>
      )}

      <WindowSwitch value={windowKey} onChange={setWindowKey} />
      {view ? (
        <View style={[styles.section, switching && styles.dim]} testID="recent">
          <AppText>{view.summary}</AppText>
          <AppText variant="caption" tone="secondary">
            {captionFor(view)}
          </AppText>
          {!hidden && cardVisible(setup.data) ? (
            <SetupCard status={setup.data} onHidden={() => setHidden(true)} />
          ) : null}
          <View style={styles.cards}>
            {view.cards.map((c) => (
              <RecentCard
                key={c.key}
                card={c}
                window={view.window}
                wide={wide}
                now={() => serverNow(view.as_of)}
              />
            ))}
          </View>
          {view.warning ? (
            <StatusLight level="warning" label={view.warning.text} prefix={view.warning.source} />
          ) : null}
        </View>
      ) : null}

      {data ? (
        <>
          {data.next_dose ? <NextDoseLine dose={data.next_dose} /> : null}

          {others.length ? (
            <View style={styles.section} testID="highlights">
              <SectionHeader title="Other measures" />
              <AppText variant="caption" tone="secondary">
                Last {data.highlights!.window.recent_days} days against the{' '}
                {data.highlights!.window.baseline_days} days before.
              </AppText>
              <View style={styles.grid}>
                {others.map((m) => (
                  <HighlightTile key={m.key} metric={m} />
                ))}
              </View>
            </View>
          ) : null}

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

const styles = StyleSheet.create({
  dim: { opacity: 0.5 },
  section: { gap: space.sm },
  cards: { flexDirection: 'row', flexWrap: 'wrap', gap: space.md },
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
});
