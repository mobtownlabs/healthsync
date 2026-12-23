import { router, useFocusEffect, useLocalSearchParams } from 'expo-router';
import { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import {
  ActivityIndicator,
  Platform,
  Pressable,
  ScrollView,
  StyleSheet,
  View,
  type LayoutChangeEvent,
} from 'react-native';

import { unwrap } from '@/api/client';
import type { Timeline } from '@/api/types';
import { errorMessage } from '@/api/useApi';
import { useApiClient } from '@/auth/AuthProvider';
import { AppText, Card, DataTable, ErrorBanner, Screen, type Column } from '@/components/ui';
import { DAY_MS } from '@/charts/scale';
import { caption, clock, hoursText, parseLocal, when } from '@/timeline/format';
import { SleepNights, sourceName } from '@/timeline/SleepNights';
import { grouped, TimeChart, type Layer } from '@/timeline/TimeChart';
import {
  covers,
  fetchWindow,
  needsFetch,
  nowLocal,
  overviewWindow,
  rangeWindow,
  resolutionFor,
  startRange,
  toLocalIso,
  zoneGap,
  type Card as CardKey,
  type Range,
  type Win,
} from '@/timeline/window';
import { radius, space, useTheme } from '@/theme';

const CARDS: Record<CardKey, { title: string; layers: Layer[] }> = {
  glucose: { title: 'Glucose', layers: ['glucose', 'meals', 'workouts', 'sleep', 'steps'] },
  meals: { title: 'Meals', layers: ['glucose', 'meals', 'workouts', 'sleep'] },
  activity: { title: 'Activity', layers: ['steps', 'heart_rate', 'workouts'] },
  sleep: { title: 'Sleep', layers: ['sleep'] },
};

const RANGES: { value: Range; label: string }[] = [
  { value: '6h', label: '6 h' },
  { value: '24h', label: '24 h' },
  { value: '3d', label: '3 days' },
  { value: '7d', label: '7 days' },
  { value: '30d', label: '30 days' },
];

/** Sleep is one bar a night, so hours make no sense for it. */
const rangesFor = (card: CardKey) =>
  card === 'sleep' ? RANGES.filter((r) => r.value === '7d' || r.value === '30d') : RANGES;

const asCard = (s: unknown): CardKey =>
  s === 'sleep' || s === 'activity' || s === 'meals' ? s : 'glucose';
const asWindow = (s: unknown) => (s === '3d' || s === '7d' ? s : 'today');

/** Gives pan and pinch time to settle before asking the server again. */
const DEBOUNCE_MS = 250;

type Loaded = { win: Win; data: Timeline };

/**
 * The full-screen chart behind a Home card. Range buttons, pinch and drag move the visible window;
 * the screen asks the server for that window plus a margin, again only when the view leaves what is
 * loaded or needs the other resolution, and keeps the last answer on screen meanwhile.
 *
 * `now` and `chartWidth` are for tests. `now` is fixed when the screen opens and when a range button
 * is pressed, never ticking, or every check against what is loaded would ask again.
 */
export default function TimelineScreen(props: { now?: number; chartWidth?: number }) {
  const params = useLocalSearchParams<{ card?: string; window?: string; now?: string }>();
  const card = asCard(params.card);
  const from = asWindow(params.window);
  // Home sends the server's local now, in the person's profile zone. Its gap from the device clock
  // stays for later visits with the same param, so a phone in another zone still ends at their now.
  const gap = useMemo(() => zoneGap(params.now, nowLocal()), [params.now]);
  // A tab screen stays mounted when Home opens it again, with other params or the same. Each visit
  // starts afresh: a new card or window, or coming back after leaving, gives a new key.
  const [visit, setVisit] = useState(0);
  const away = useRef(false);
  useFocusEffect(
    useCallback(() => {
      if (away.current) {
        away.current = false;
        setVisit((v) => v + 1);
      }
      return () => {
        away.current = true;
      };
    }, []),
  );
  return (
    <TimelineView
      key={`${card}/${from}/${params.now ?? ''}/${visit}`}
      card={card}
      from={from}
      gap={gap}
      {...props}
    />
  );
}

function TimelineView({
  card,
  from,
  gap,
  now: fixedNow,
  chartWidth,
}: {
  card: CardKey;
  /** The Home window the card was opened from. */
  from: 'today' | '3d' | '7d';
  /** The server's local clock less the device's, in milliseconds. */
  gap: number;
  now?: number;
  chartWidth?: number;
}) {
  const { title, layers } = CARDS[card];
  const api = useApiClient();
  const theme = useTheme();

  const [now, setNow] = useState(() => fixedNow ?? nowLocal() + gap);
  const [range, setRange] = useState<Range | null>(() => startRange(card, from));
  const [win, setWin] = useState<Win>(() => rangeWindow(range ?? '24h', now));
  const [loaded, setLoaded] = useState<Loaded | null>(null);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [measured, setMeasured] = useState(0);
  const [table, setTable] = useState(false);
  const [meal, setMeal] = useState<number | null>(null);
  const request = useRef(0);

  const load = useCallback(
    (want: Win) => {
      const id = ++request.current;
      setLoading(true);
      unwrap(
        api.GET('/api/v1/timeline', {
          params: { query: { start: toLocalIso(want.start), end: toLocalIso(want.end) } },
        }),
      ).then(
        (data) => {
          if (id !== request.current) return;
          setLoaded({ win: want, data: data as Timeline });
          setError(null);
          setLoading(false);
        },
        (err: unknown) => {
          if (id !== request.current) return;
          setError(errorMessage(err));
          setLoading(false);
        },
      );
    },
    [api],
  );

  useEffect(() => {
    if (!needsFetch(win, loaded?.win ?? null, loaded?.data.resolution ?? null)) return;
    const want = fetchWindow(win, now);
    const timer = setTimeout(() => load(want), loaded ? DEBOUNCE_MS : 0);
    return () => clearTimeout(timer);
  }, [win, now, loaded, load]);

  // The overview strip shows the next range up. Usually the loaded data covers it; a raw view of
  // about 3 days cannot also carry 7 days, so the strip then gets its own hourly answer.
  const strip = useMemo(() => overviewWindow(win, now), [win, now]);
  const [stripLoaded, setStripLoaded] = useState<Loaded | null>(null);
  const stripRequest = useRef(0);
  const stripCovered =
    covers(fetchWindow(win, now), strip) ||
    (stripLoaded !== null && covers(stripLoaded.win, strip));
  useEffect(() => {
    if (card === 'sleep' || !loaded || stripCovered) return;
    const id = ++stripRequest.current;
    const timer = setTimeout(() => {
      unwrap(
        api.GET('/api/v1/timeline', {
          params: { query: { start: toLocalIso(strip.start), end: toLocalIso(strip.end) } },
        }),
      ).then(
        (answer) => {
          if (id === stripRequest.current) setStripLoaded({ win: strip, data: answer as Timeline });
        },
        () => undefined, // the strip falls back to the loaded period
      );
    }, DEBOUNCE_MS);
    return () => clearTimeout(timer);
  }, [api, card, loaded, strip, stripCovered]);
  const overview =
    loaded && !covers(loaded.win, strip) && stripLoaded && covers(stripLoaded.win, strip)
      ? stripLoaded
      : loaded;

  const pick = (r: Range) => {
    const at = fixedNow ?? nowLocal() + gap;
    setNow(at);
    setRange(r);
    setWin(rangeWindow(r, at));
  };
  const onWindowChange = useCallback((w: Win) => {
    setRange(null);
    setWin(w);
  }, []);

  const width = chartWidth ?? measured;
  const onLayout = (e: LayoutChangeEvent) => {
    const w = Math.floor(e.nativeEvent.layout.width);
    if (Math.abs(w - measured) >= 1) setMeasured(w);
  };
  const data = loaded?.data;
  const hint =
    Platform.OS === 'web'
      ? 'Drag to move in time, scroll to zoom, point at the chart to read a value.'
      : 'Pinch to zoom, drag to move back in time, hold to read a value.';

  return (
    <Screen>
      <Pressable
        onPress={() => router.navigate('/')}
        accessibilityRole="link"
        accessibilityLabel="Home"
        hitSlop={8}
        style={styles.back}
      >
        <AppText tone="link">‹ Home</AppText>
      </Pressable>
      <AppText variant="title">{title}</AppText>

      <View
        accessibilityRole="tablist"
        style={[styles.ranges, { borderColor: theme.border, backgroundColor: theme.surfaceAlt }]}
      >
        {rangesFor(card).map((r) => {
          const selected = r.value === range;
          return (
            <Pressable
              key={r.value}
              accessibilityRole="tab"
              accessibilityLabel={r.label}
              accessibilityState={{ selected }}
              onPress={() => pick(r.value)}
              style={[
                styles.range,
                selected && { backgroundColor: theme.surface, borderColor: theme.border },
              ]}
            >
              <AppText variant="small" bold={selected} tone={selected ? 'default' : 'secondary'}>
                {r.label}
              </AppText>
            </Pressable>
          );
        })}
      </View>

      <View>
        <AppText variant="small" tone="secondary">
          {caption(win, now, card, resolutionFor(win))}
        </AppText>
        <AppText variant="caption" tone="secondary">
          {hint}
        </AppText>
      </View>

      {error ? <ErrorBanner message={error} onRetry={() => load(fetchWindow(win, now))} /> : null}

      <View onLayout={chartWidth === undefined ? onLayout : undefined} style={styles.chart}>
        {!data || width <= 0 ? (
          loading || !error ? (
            <ActivityIndicator color={theme.series} accessibilityLabel="Loading" />
          ) : null
        ) : (
          <View style={loading && styles.dim}>
            {card === 'sleep' ? (
              <SleepNights
                data={data}
                win={win}
                now={now}
                width={width}
                onWindowChange={onWindowChange}
              />
            ) : (
              <TimeChart
                data={data}
                win={win}
                layers={layers}
                now={now}
                width={width}
                overview={overview ?? loaded}
                onWindowChange={onWindowChange}
                selectedMeal={meal}
                onSelectMeal={setMeal}
              />
            )}
          </View>
        )}
      </View>

      {data && layers.includes('meals') ? (
        <MealDetails
          data={data}
          win={win}
          now={now}
          selected={meal}
          onSelect={setMeal}
          list={card === 'meals'}
        />
      ) : null}

      {data ? (
        <View style={styles.tableBlock}>
          <Pressable
            onPress={() => setTable((t) => !t)}
            accessibilityRole="button"
            accessibilityState={{ expanded: table }}
            hitSlop={8}
            style={styles.toggle}
          >
            <AppText variant="small" tone="link">
              {table ? 'Hide the table' : 'Show as a table'}
            </AppText>
          </Pressable>
          {table ? <VisibleTable card={card} data={data} win={win} now={now} /> : null}
        </View>
      ) : null}
    </Screen>
  );
}

function mealText(m: Timeline['meals'][number]): string {
  const parts = [m.description || 'No description'];
  if (m.kcal !== null) parts.push(`${grouped(m.kcal)} kcal`);
  if (m.peak_mg_dl !== null) {
    let rise = `Peak ${m.peak_mg_dl} mg/dL`;
    if (m.rise_mg_dl !== null && m.pre_mg_dl !== null)
      rise += `, a rise of ${m.rise_mg_dl} from ${m.pre_mg_dl}`;
    parts.push(rise);
  }
  return `${parts.join('. ')}.`;
}

/** The chosen meal, and on the Meals chart every meal in view, each choosing itself. */
function MealDetails({
  data,
  win,
  now,
  selected,
  onSelect,
  list,
}: {
  data: Timeline;
  win: Win;
  now: number;
  selected: number | null;
  onSelect: (id: number) => void;
  list: boolean;
}) {
  const theme = useTheme();
  const meals = data.meals.filter((m) => {
    const t = parseLocal(m.t);
    return t >= win.start && t <= win.end;
  });
  const chosen = data.meals.find((m) => m.id === selected);
  const label = (t: number) =>
    Math.floor(t / DAY_MS) === Math.floor(now / DAY_MS) ? clock(t) : when(t, now);
  return (
    <>
      {chosen ? (
        <Card testID="meal-detail">
          <AppText variant="subheading">{`Meal at ${label(parseLocal(chosen.t))}`}</AppText>
          <AppText variant="small" tone="secondary">
            {mealText(chosen)}
          </AppText>
        </Card>
      ) : null}
      {list ? (
        <Card>
          <AppText variant="subheading">Meals in view</AppText>
          {meals.length ? (
            meals.map((m) => (
              <Pressable
                key={m.id}
                testID={`meal-row-${m.id}`}
                onPress={() => onSelect(m.id)}
                accessibilityRole="button"
                accessibilityState={{ selected: m.id === selected }}
                style={[styles.mealRow, { borderTopColor: theme.border }]}
              >
                <AppText variant="small" bold>
                  {label(parseLocal(m.t))}
                </AppText>
                <AppText variant="small" tone="secondary">
                  {mealText(m)}
                </AppText>
              </Pressable>
            ))
          ) : (
            <AppText variant="small" tone="secondary">
              No meals logged in this view.
            </AppText>
          )}
        </Card>
      ) : null}
    </>
  );
}

type Row = string[];

/** What the chart shows, as rows: the visible readings, steps or nights. */
function VisibleTable({
  card,
  data,
  win,
  now,
}: {
  card: CardKey;
  data: Timeline;
  win: Win;
  now: number;
}) {
  const inView = (t: number) => t >= win.start && t <= win.end;
  const hourly = data.resolution === 'hour';
  let columns: string[];
  let rows: Row[];
  if (card === 'sleep') {
    columns = ['Night to', 'Asleep', 'Deep', 'REM', 'Bedtime', 'Wake', 'Source'];
    rows = data.sleep
      .filter((n) => n.hours !== null && inView(parseLocal(n.day) + DAY_MS / 2))
      .map((n) => [
        n.day,
        hoursText(n.hours!),
        n.deep_hours !== null ? hoursText(n.deep_hours) : '',
        n.rem_hours !== null ? hoursText(n.rem_hours) : '',
        n.start ? when(parseLocal(n.start), now) : '',
        n.end ? when(parseLocal(n.end), now) : '',
        sourceName(n.source),
      ]);
  } else if (card === 'activity') {
    columns = [hourly ? 'Day' : 'Hour from', 'Steps'];
    rows = data.steps
      .filter((s) => {
        const start = parseLocal(s.start);
        return parseLocal(s.end) > win.start && start < win.end;
      })
      .map((s) => [
        hourly ? s.start.slice(0, 10) : when(parseLocal(s.start), now),
        grouped(s.steps),
      ]);
  } else {
    columns = hourly ? ['Hour from', 'Mean mg/dL', 'Lowest', 'Highest'] : ['Time', 'mg/dL'];
    rows = data.glucose
      .filter((p) => inView(parseLocal(p.t)))
      .map((p) => {
        const row = [when(parseLocal(p.t), now), String(Math.round(p.v))];
        return hourly ? [...row, String(p.lo ?? ''), String(p.hi ?? '')] : row;
      });
  }
  const cols: Column<Row>[] = columns.map((label, i) => ({
    key: String(i),
    label,
    numeric: i > 0 && card !== 'sleep',
    render: (r) => r[i] ?? '',
  }));
  return (
    <ScrollView style={styles.tableScroll} nestedScrollEnabled>
      <DataTable columns={cols} rows={rows} />
    </ScrollView>
  );
}

const styles = StyleSheet.create({
  back: { alignSelf: 'flex-start', paddingVertical: space.xs },
  ranges: {
    flexDirection: 'row',
    flexWrap: 'wrap',
    borderWidth: 1,
    borderRadius: radius.pill,
    padding: 3,
    alignSelf: 'flex-start',
  },
  range: {
    minHeight: 40,
    minWidth: 56,
    paddingHorizontal: space.md,
    alignItems: 'center',
    justifyContent: 'center',
    borderRadius: radius.pill,
    borderWidth: 1,
    borderColor: 'transparent',
  },
  chart: { width: '100%', minHeight: 120, justifyContent: 'center' },
  dim: { opacity: 0.6 },
  tableBlock: { gap: space.xs },
  toggle: { alignSelf: 'flex-start', paddingVertical: space.xs },
  tableScroll: { maxHeight: 360 },
  mealRow: { borderTopWidth: StyleSheet.hairlineWidth, paddingVertical: space.sm, gap: 2 },
});
