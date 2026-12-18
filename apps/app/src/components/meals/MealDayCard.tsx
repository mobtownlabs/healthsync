import { StyleSheet, View } from 'react-native';

import { unwrap } from '@/api/client';
import type { MealDay } from '@/api/types';
import { useApi } from '@/api/useApi';
import { AppText, Button, Card, ErrorBanner } from '@/components/ui';
import { formatDate, formatTime } from '@/lib/format';
import { nutritionLine, shiftDay } from '@/lib/nutrition';
import { space } from '@/theme';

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
}: {
  day: string;
  today: string;
  /** The totals of this day, or undefined when nothing was logged. */
  total: MealDay | undefined;
  /** Changes when a meal was logged, changed or deleted, to load the day's meals again. */
  version: number;
  onDay: (day: string) => void;
}) {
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
      {total
        ? data?.map((m) => (
            <AppText key={m.id} variant="small">
              {`${formatTime(m.ts.slice(11, 16))} ${m.description || 'Meal'}. ${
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
  parts: { flexDirection: 'row', flexWrap: 'wrap', columnGap: space.lg, rowGap: space.sm },
  actions: { flexDirection: 'row', flexWrap: 'wrap', alignItems: 'center', gap: space.md },
});
