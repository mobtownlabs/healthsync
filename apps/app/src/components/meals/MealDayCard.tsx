import { useState } from 'react';
import { StyleSheet, View } from 'react-native';

import { unwrap } from '@/api/client';
import type { EstimateItem, MealDay, MealEstimated, MealPatch, MealResponse } from '@/api/types';
import { useApi } from '@/api/useApi';
import { AppText, Button, Card, ErrorBanner, FeedbackBanner, type Feedback } from '@/components/ui';
import { formatDate, formatTime } from '@/lib/format';
import { nutritionLine, shiftDay } from '@/lib/nutrition';
import { space } from '@/theme';

import { MealActions, type MealMode } from './MealActions';

const PARTS = [
  ['kcal', 'Calories', ''],
  ['carbs_g', 'Carbs', ' g'],
  ['protein_g', 'Protein', ' g'],
  ['fat_g', 'Fat', ' g'],
  ['fiber_g', 'Fiber', ' g'],
] as const;

/** What the meals of one day add up to, with each of them, and buttons to look at other days. */
export function MealDayCard({
  day,
  today,
  total,
  version,
  onDay,
  estimate,
  editing,
  onEdit,
  onChange,
  onDelete,
}: {
  day: string;
  today: string;
  /** The totals of this day, or undefined when nothing was logged. */
  total: MealDay | undefined;
  /** Changes when a meal was logged, changed or deleted, to load the day's meals again. */
  version: number;
  onDay: (day: string) => void;
  /** Prices meals for the check. */
  estimate: (items: EstimateItem[]) => Promise<MealEstimated[]>;
  /** The meal being changed, here on the card or in the screen's list. Only one at a time. */
  editing: { where: 'card' | 'list'; id: number } | null;
  /** The meal that now has something open here, or null when it was closed. */
  onEdit: (id: number | null) => void;
  /** Saves a change to a meal. Throws when the server refuses. */
  onChange: (id: number, body: MealPatch) => Promise<{ est_kcal: number | null }>;
  /** Asks first, then deletes. Answers with what happened, or null when it was not confirmed. */
  onDelete: (meal: MealResponse) => Promise<Feedback | null>;
}) {
  /** Which of Edit, Add and Redo is open. Whether anything is open at all is the screen's `editing`. */
  const [open, setOpen] = useState<{ id: number; mode: MealMode } | null>(null);
  const openId = editing?.where === 'card' ? editing.id : null;
  const [done, setDone] = useState<Feedback | null>(null);
  const { data, error, reload } = useApi(
    (api) =>
      unwrap(
        api.GET('/api/v1/meals', {
          params: { query: { start: day, end: day, without_glucose: true } },
        }),
      ),
    `${day} ${version}`,
  );
  const missing = total?.without_estimate ?? 0;
  return (
    <Card testID="meal-day">
      <AppText variant="heading" accessibilityLiveRegion="polite">
        {day === today ? 'Today' : formatDate(day)}
      </AppText>
      {total ? (
        <View style={styles.parts}>
          {PARTS.map(([key, label, unit]) => {
            const value = total[key];
            const text = value === null ? 'Not known' : `${Math.round(value)}${unit}`;
            return (
              <View key={key} accessible accessibilityLabel={`${label}, ${text}`}>
                <AppText variant="small" tone="secondary">
                  {label}
                </AppText>
                <AppText bold>{text}</AppText>
              </View>
            );
          })}
        </View>
      ) : (
        <AppText tone="secondary">No meals logged this day.</AppText>
      )}
      {total ? (
        <AppText variant="small" tone="secondary">
          Estimates for the meals you logged.
          {missing
            ? ` ${missing === 1 ? '1 meal has' : `${missing} meals have`} no estimate yet, so the totals are low.`
            : ''}
        </AppText>
      ) : null}
      {error ? <ErrorBanner message={error} onRetry={() => reload()} /> : null}
      <FeedbackBanner value={done} />
      {total
        ? data?.map((m) => (
            <View key={m.id} style={styles.meal} testID={`day-meal-${m.id}`}>
              <AppText variant="small">
                {`${formatTime(m.ts.slice(11, 16))} ${m.description || 'Meal'}. ${
                  m.logged_here ? '' : 'From Clarity, not changeable here. '
                }${
                  m.est_kcal === null
                    ? 'No estimate yet'
                    : nutritionLine({
                        kcal: m.est_kcal,
                        carbs_g: m.carbs_used_g,
                        protein_g: m.est_protein_g,
                        fat_g: m.est_fat_g,
                        fiber_g: m.est_fiber_g,
                      })
                }`}
              </AppText>
              {m.logged_here ? (
                <MealActions
                  meal={m}
                  mode={openId === m.id && open?.id === m.id ? open.mode : null}
                  setMode={(mode) => {
                    setOpen(mode ? { id: m.id, mode } : null);
                    onEdit(mode ? m.id : null);
                    setDone(null);
                  }}
                  estimate={estimate}
                  onSave={async (body) => {
                    const saved = await onChange(m.id, body);
                    setOpen(null);
                    onEdit(null);
                    setDone({
                      ok: true,
                      message:
                        saved.est_kcal === null
                          ? 'Meal changed.'
                          : `Meal changed. ${Math.round(saved.est_kcal)} calories.`,
                    });
                  }}
                  onDelete={(meal) =>
                    void onDelete(meal).then((result) => {
                      if (!result) return;
                      setOpen(null);
                      onEdit(null);
                      setDone(result);
                    })
                  }
                />
              ) : null}
            </View>
          ))
        : null}
      <View style={styles.actions}>
        <Button title="Previous day" variant="secondary" onPress={() => onDay(shiftDay(day, -1))} />
        <Button
          title="Next day"
          variant="secondary"
          disabled={day >= today}
          onPress={() => onDay(shiftDay(day, 1))}
        />
        {day === today ? null : (
          <Button title="Today" variant="link" onPress={() => onDay(today)} />
        )}
      </View>
    </Card>
  );
}

const styles = StyleSheet.create({
  meal: { gap: space.xs },
  parts: { flexDirection: 'row', flexWrap: 'wrap', columnGap: space.lg, rowGap: space.sm },
  actions: { flexDirection: 'row', flexWrap: 'wrap', alignItems: 'center', gap: space.md },
});
