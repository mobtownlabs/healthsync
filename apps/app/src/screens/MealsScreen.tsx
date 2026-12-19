import { useState } from 'react';
import { Pressable, StyleSheet, View } from 'react-native';

import { ApiError, unwrap } from '@/api/client';
import type { MealIn, MealPatchWire, MealResponse } from '@/api/types';
import { errorMessage, useApi } from '@/api/useApi';
import { useAuth } from '@/auth/AuthProvider';
import { ChartHeading, ChartList, type AnySpec } from '@/charts';
import { MealDayCard } from '@/components/meals/MealDayCard';
import { MealEstimate } from '@/components/meals/MealEstimate';
import { MealForm } from '@/components/meals/MealForm';
import {
  AppText,
  Button,
  Card,
  EmptyState,
  ErrorBanner,
  FeedbackBanner,
  Screen,
  type Feedback,
} from '@/components/ui';
import { confirmAction } from '@/lib/confirm';
import { formatDate, formatDateTime, formatNumber, localNowIso } from '@/lib/format';
import { phoneTimeZone } from '@/lib/phoneZone';
import { nutritionLine, shiftDay } from '@/lib/nutrition';
import { radius, space, useTheme } from '@/theme';

/** How far back the day card's totals go. */
const DAYS_BACK = 365;

/**
 * What one day adds up to, then the meals charts (rise by food, before and after, carbs, weekly trends), drawn from the same
 * specs as the website's Meals tab, then every meal with its glucose response. Meals can be logged
 * here, and the ones logged in healthsync changed or deleted.
 */
export default function MealsScreen() {
  const { api } = useAuth();
  const theme = useTheme();
  const [sort, setSort] = useState<'time' | 'rise'>('time');
  const [adding, setAdding] = useState(false);
  const [editing, setEditing] = useState<number | null>(null);
  /** The outcome of the last action, shown where it happened. */
  const [result, setResult] = useState<{ at: 'form' | 'list' | number; value: Feedback } | null>(
    null,
  );
  const { data, error, loading, refreshing, reload } = useApi(async () => {
    const rows = await unwrap(
      api.GET('/api/v1/meals', { params: { query: { sort, without_glucose: true } } }),
    );
    return sort === 'time' ? rows.reverse() : rows; // the server sends the oldest first
  }, sort);
  const charts = useApi((a) =>
    unwrap(a.GET('/api/v1/charts/{tab}', { params: { path: { tab: 'meals' } } })),
  );

  const today = localNowIso().slice(0, 10);
  const [day, setDay] = useState(today);
  /** Goes up with every change to the meals, so the day card loads its meals again. */
  const [version, setVersion] = useState(0);
  const days = useApi(
    (a) => {
      // A year around the day being shown, so paging back further still finds its totals.
      const end = day < shiftDay(today, -DAYS_BACK) ? day : today;
      const start = shiftDay(end, -DAYS_BACK);
      return unwrap(a.GET('/api/v1/meals/days', { params: { query: { start, end } } }));
    },
    day < shiftDay(today, -DAYS_BACK) ? day : '',
  );

  const refreshAll = () => {
    setVersion((v) => v + 1);
    return Promise.all([reload(), charts.reload(), days.reload()]);
  };
  const feedback = (at: 'form' | 'list' | number) => (
    <FeedbackBanner value={result?.at === at ? result.value : null} />
  );

  /**
   * A new meal's times are on the phone's clock, and the server moves them to the profile's, so a
   * meal logged while travelling lines up with glucose. A change keeps the time the list shows.
   */
  async function logMeal(body: MealIn) {
    const res = await unwrap(
      api.POST('/api/v1/meals', {
        body: {
          ...body,
          foods: body.foods ?? null,
          more_to_come: false,
          timezone: phoneTimeZone(),
        },
      }),
    );
    // A second meal within 2 minutes is not stored. The form stays open and says so.
    setResult({ at: 'form', value: { ok: res.logged, message: res.message } });
    if (!res.logged) return;
    setAdding(false);
    setDay(res.day.day);
    await refreshAll();
  }

  /** Save the meals read from one sentence. Their nutrition is worked out together, with the last. */
  async function logMeals(bodies: MealIn[], saved: () => void) {
    let done = 0;
    try {
      for (const body of bodies) {
        const more_to_come = done < bodies.length - 1;
        const res = await unwrap(
          api.POST('/api/v1/meals', {
            body: { ...body, foods: body.foods ?? null, more_to_come, timezone: phoneTimeZone() },
          }),
        );
        if (!res.logged) throw new ApiError(res.message, 409, 'duplicate');
        done += 1;
        saved();
        if (more_to_come) continue;
        const message =
          done > 1 && res.meal.est_kcal !== null
            ? `${done} meals logged. Total for ${formatDate(res.day.day)}: ${nutritionLine(res.day)}.`
            : done > 1
              ? `${done} meals logged. ${res.message}`
              : res.message;
        setResult({ at: 'form', value: { ok: true, message } });
        setAdding(false);
        setDay(res.day.day);
      }
    } finally {
      if (done) await refreshAll();
    }
  }

  async function changeMeal(id: number, body: MealIn) {
    await unwrap(
      api.PATCH('/api/v1/meals/{meal_id}', {
        params: { path: { meal_id: String(id) } },
        body: { ...body, timezone: null } as MealPatchWire,
      }),
    );
    setEditing(null);
    setResult({ at: id, value: { ok: true, message: 'Meal changed.' } });
    await refreshAll();
  }

  async function deleteMeal(meal: MealResponse) {
    const ok = await confirmAction(
      'Delete this meal?',
      `${meal.description || 'Meal'}, ${formatDateTime(meal.ts)}.`,
      'Delete',
    );
    if (!ok) return;
    try {
      const res = await unwrap(
        api.DELETE('/api/v1/meals/{meal_id}', { params: { path: { meal_id: String(meal.id) } } }),
      );
      setResult({ at: 'list', value: { ok: true, message: res.message } });
      await refreshAll();
    } catch (err) {
      setResult({ at: meal.id, value: { ok: false, message: errorMessage(err) } });
    }
  }

  return (
    <Screen
      title="Meals"
      subtitle="What you ate, its estimated calories and nutrients, and the glucose around it."
      loading={loading && !data}
      refreshing={refreshing}
      onRefresh={() => {
        void charts.reload();
        void days.reload();
        setVersion((v) => v + 1);
        return reload({ refreshing: true });
      }}
    >
      {adding ? (
        <Card>
          <AppText bold>Log a meal</AppText>
          <MealForm
            photo
            saveLabel="Log meal"
            onSave={logMeal}
            onSaveAll={logMeals}
            estimate={async (items) =>
              (
                await unwrap(
                  api.POST('/api/v1/meals/estimate', {
                    body: {
                      meals: items.map((i) => ({
                        ...i,
                        carbs_g: i.carbs_g ?? null,
                        foods: i.foods ?? null,
                      })),
                    },
                  }),
                )
              ).meals
            }
            read={async (text) =>
              (
                await unwrap(
                  api.POST('/api/v1/meals/read-text', {
                    body: { text, timezone: phoneTimeZone() },
                  }),
                )
              ).meals
            }
            onCancel={() => {
              setAdding(false);
              setResult(null);
            }}
          />
        </Card>
      ) : (
        <Button
          title="Log a meal"
          onPress={() => {
            setAdding(true);
            setResult(null);
          }}
        />
      )}
      {feedback('form')}
      {days.error ? <ErrorBanner message={days.error} onRetry={() => days.reload()} /> : null}
      {days.data ? (
        <MealDayCard
          day={day}
          today={today}
          total={days.data.find((d) => d.day === day)}
          version={version}
          onDay={setDay}
        />
      ) : null}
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
      {feedback('list')}
      {data ? (
        data.length ? (
          data.map((m) => (
            <Card key={m.id} testID={`meal-${m.id}`}>
              <AppText bold>{m.description || 'Meal'}</AppText>
              <AppText variant="small" tone="secondary">
                {formatDateTime(m.ts)}
                {m.food_tags.length ? ` · ${m.food_tags.join(', ')}` : ''}
              </AppText>
              <AppText variant="small">
                {m.rise_mg_dl === null
                  ? 'No glucose readings around this meal yet'
                  : `Before ${formatNumber(m.pre_mg_dl)} mg/dL, peak ${formatNumber(m.peak_mg_dl)} mg/dL` +
                    (m.minutes_to_peak !== null ? ` after ${m.minutes_to_peak} min` : '') +
                    `, rise ${formatNumber(m.rise_mg_dl)} mg/dL`}
                {m.carbs_g ? `. ${formatNumber(m.carbs_g)} g carbs logged` : ''}
              </AppText>
              <MealEstimate meal={m} />
              {feedback(m.id)}
              {editing === m.id ? (
                <MealForm
                  initial={{
                    description: m.description,
                    when: m.ts.slice(0, 16),
                    carbsG: m.carbs_g,
                  }}
                  saveLabel="Save changes"
                  onSave={(body) => changeMeal(m.id, body)}
                  onCancel={() => setEditing(null)}
                />
              ) : m.logged_here ? (
                <View style={styles.actions}>
                  <Button
                    title="Change"
                    variant="link"
                    onPress={() => {
                      setEditing(m.id);
                      setResult(null);
                    }}
                  />
                  <Button title="Delete" variant="link" onPress={() => void deleteMeal(m)} />
                </View>
              ) : null}
            </Card>
          ))
        ) : (
          <EmptyState
            title="No meals in this period"
            message="Log a meal above, or upload a Clarity export and its PDF report."
          />
        )
      ) : null}
    </Screen>
  );
}

const styles = StyleSheet.create({
  sort: { flexDirection: 'row', gap: space.sm },
  actions: { flexDirection: 'row', gap: space.lg },
  chip: {
    borderWidth: 1,
    borderRadius: radius.pill,
    paddingHorizontal: space.md,
    paddingVertical: space.xs,
    minHeight: 36,
    justifyContent: 'center',
  },
});
