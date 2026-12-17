import { useState } from 'react';
import { Pressable, StyleSheet, View } from 'react-native';

import { unwrap } from '@/api/client';
import type { MealIn } from '@/api/types';
import { errorMessage, useApi } from '@/api/useApi';
import { useAuth } from '@/auth/AuthProvider';
import { ChartHeading, ChartList, type AnySpec } from '@/charts';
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
import { formatDateTime, formatNumber } from '@/lib/format';
import { radius, space, useTheme } from '@/theme';

type Meal = {
  id: number;
  /** Logged in healthsync, so it can be changed and deleted here. Others came from Clarity. */
  logged_here: boolean;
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
    const rows = (await unwrap(
      api.GET('/api/v1/meals', { params: { query: { sort, without_glucose: true } } }),
    )) as unknown as Meal[];
    return sort === 'time' ? rows.reverse() : rows; // the server sends the oldest first
  }, sort);
  const charts = useApi((a) =>
    unwrap(a.GET('/api/v1/charts/{tab}', { params: { path: { tab: 'meals' } } })),
  );

  const refreshAll = () => Promise.all([reload(), charts.reload()]);
  const feedback = (at: 'form' | 'list' | number) => (
    <FeedbackBanner value={result?.at === at ? result.value : null} />
  );

  async function logMeal(body: MealIn) {
    const res = await unwrap(api.POST('/api/v1/meals', { body }));
    // A second meal within 2 minutes is not stored. The form stays open and says so.
    setResult({ at: 'form', value: { ok: res.logged, message: res.message } });
    if (!res.logged) return;
    setAdding(false);
    await refreshAll();
  }

  async function changeMeal(id: number, body: MealIn) {
    await unwrap(
      api.PATCH('/api/v1/meals/{meal_id}', { params: { path: { meal_id: String(id) } }, body }),
    );
    setEditing(null);
    setResult({ at: id, value: { ok: true, message: 'Meal changed.' } });
    await refreshAll();
  }

  async function deleteMeal(meal: Meal) {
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
      subtitle="Each logged meal with the glucose before it and its peak within 2 hours."
      loading={loading && !data}
      refreshing={refreshing}
      onRefresh={() => {
        void charts.reload();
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
                {m.food_tags?.length ? ` · ${m.food_tags.join(', ')}` : ''}
              </AppText>
              <AppText variant="small">
                {m.rise_mg_dl === null || m.rise_mg_dl === undefined
                  ? 'No glucose readings around this meal yet'
                  : `Before ${formatNumber(m.pre_mg_dl)} mg/dL, peak ${formatNumber(m.peak_mg_dl)} mg/dL` +
                    (m.minutes_to_peak !== null && m.minutes_to_peak !== undefined
                      ? ` after ${m.minutes_to_peak} min`
                      : '') +
                    `, rise ${formatNumber(m.rise_mg_dl)} mg/dL`}
                {m.carbs_g ? `. ${formatNumber(m.carbs_g)} g carbs logged` : ''}
              </AppText>
              {feedback(m.id)}
              {editing === m.id ? (
                <MealForm
                  initial={{
                    description: m.description ?? '',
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
