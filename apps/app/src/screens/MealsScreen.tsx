import { useEffect, useState } from 'react';
import { Pressable, StyleSheet, View } from 'react-native';

import { ApiError, unwrap } from '@/api/client';
import type {
  EstimateItem,
  MealIn,
  MealPatch,
  MealResponse,
  SavedMeal,
  SavedMeals,
} from '@/api/types';
import { errorMessage, useApi } from '@/api/useApi';
import { useAuth } from '@/auth/AuthProvider';
import { ChartHeading, ChartList, type AnySpec } from '@/charts';
import { editDraft, toPatch, CHANGE_TITLE } from '@/components/meals/MealActions';
import { MealDayCard } from '@/components/meals/MealDayCard';
import { MealEstimate } from '@/components/meals/MealEstimate';
import { MealForm } from '@/components/meals/MealForm';
import { MealReview } from '@/components/meals/MealReview';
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
  /** The one meal being changed, on the day card or in the list below, never both. */
  const [editing, setEditing] = useState<{ where: 'card' | 'list'; id: number } | null>(null);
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

  // Meals logged before, for the form. Loaded when the form opens, and again after each save.
  const [saved, setSaved] = useState<SavedMeals | null>(null);
  useEffect(() => {
    if (!adding) return;
    let live = true;
    unwrap(api.GET('/api/v1/meals/saved')).then(
      (list) => live && setSaved(list),
      () => live && setSaved(null), // the form works without it
    );
    return () => {
      live = false;
    };
  }, [adding, api, version]);
  async function changeSaved(action: 'hide' | 'unhide', meal: SavedMeal) {
    try {
      const path = action === 'hide' ? '/api/v1/meals/saved/hide' : '/api/v1/meals/saved/unhide';
      setSaved(await unwrap(api.POST(path, { body: { key: meal.key } })));
    } catch (err) {
      setResult({ at: 'form', value: { ok: false, message: errorMessage(err) } });
    }
  }

  const refreshAll = () => {
    setVersion((v) => v + 1);
    return Promise.all([reload(), charts.reload(), days.reload()]);
  };
  const feedback = (at: 'form' | 'list' | number) => (
    <FeedbackBanner value={result?.at === at ? result.value : null} />
  );

  /**
   * Save the meals read from one sentence. Their nutrition is worked out together, with the last.
   * A new meal's times are on the phone's clock, and the server moves them to the profile's, so a
   * meal logged while travelling lines up with glucose. A change keeps the time the list shows.
   */
  async function logMeals(bodies: MealIn[], saved: () => void) {
    let done = 0;
    try {
      for (const body of bodies) {
        const more_to_come = done < bodies.length - 1;
        const res = await unwrap(
          api.POST('/api/v1/meals', {
            body: {
              ...body,
              foods: body.foods ?? null,
              from_meal: body.from_meal ?? null,
              more_to_come,
              timezone: phoneTimeZone(),
            },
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

  async function estimate(items: EstimateItem[]) {
    const res = await unwrap(
      api.POST('/api/v1/meals/estimate', {
        body: {
          meals: items.map((i) => ({ ...i, carbs_g: i.carbs_g ?? null, foods: i.foods ?? null })),
        },
      }),
    );
    return res.meals;
  }

  /** Save a change. The time is the one the list shows, so no time zone is sent. */
  async function changeMeal(id: number, body: MealPatch) {
    const saved = await unwrap(
      api.PATCH('/api/v1/meals/{meal_id}', {
        params: { path: { meal_id: String(id) } },
        body: { ...body, foods: body.foods ?? null },
      }),
    );
    await refreshAll();
    return saved;
  }

  /** Ask first. Answers with what happened, or null when it was not confirmed. */
  async function deleteMeal(meal: MealResponse): Promise<Feedback | null> {
    const ok = await confirmAction(
      'Delete this meal?',
      `${meal.description || 'Meal'}, ${formatDateTime(meal.ts)}.`,
      'Delete',
    );
    if (!ok) return null;
    try {
      const res = await unwrap(
        api.DELETE('/api/v1/meals/{meal_id}', { params: { path: { meal_id: String(meal.id) } } }),
      );
      await refreshAll();
      return { ok: true, message: res.message };
    } catch (err) {
      return { ok: false, message: errorMessage(err) };
    }
  }

  async function deleteFromList(meal: MealResponse) {
    const outcome = await deleteMeal(meal);
    if (outcome) setResult({ at: outcome.ok ? 'list' : meal.id, value: outcome });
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
            onSaveAll={logMeals}
            estimate={estimate}
            saved={saved}
            onHide={(m) => void changeSaved('hide', m)}
            onUnhide={(m) => void changeSaved('unhide', m)}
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
          estimate={estimate}
          editing={editing}
          onEdit={(id) => setEditing(id === null ? null : { where: 'card', id })}
          onChange={changeMeal}
          onDelete={deleteMeal}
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
              {editing?.where === 'list' && editing.id === m.id ? (
                <MealReview
                  title={CHANGE_TITLE}
                  meals={[editDraft(m)]}
                  estimate={estimate}
                  onSave={async (bodies, saved) => {
                    const done = await changeMeal(m.id, toPatch(bodies[0] as MealIn));
                    saved();
                    setEditing(null);
                    setResult({
                      at: m.id,
                      value: {
                        ok: true,
                        message:
                          done.est_kcal === null
                            ? 'Meal changed.'
                            : `Meal changed. ${Math.round(done.est_kcal)} calories.`,
                      },
                    });
                  }}
                  onBack={() => setEditing(null)}
                />
              ) : m.logged_here ? (
                <View style={styles.actions}>
                  <Button
                    title="Change"
                    variant="link"
                    onPress={() => {
                      setEditing({ where: 'list', id: m.id });
                      setResult(null);
                    }}
                  />
                  <Button title="Delete" variant="link" onPress={() => void deleteFromList(m)} />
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
