import { Pressable, StyleSheet, TextInput, View } from 'react-native';

import type { MealFood as Food } from '@/api/types';
import { AppText } from '@/components/ui';
import { scaleFood, stepAmount, totals } from '@/lib/foods';
import { formatNumber } from '@/lib/format';
import { nutritionLine } from '@/lib/nutrition';
import { radius, space, useTheme } from '@/theme';

/** A food in the check. `base` is the food as Claude last priced it, so − and + never drift. */
export type FoodRow = Food & { key: number; removed: boolean; priced: boolean; base: Food };

export function rowsFrom(foods: Food[]): FoodRow[] {
  return foods.map((f, key) => ({ ...f, key, removed: false, priced: true, base: f }));
}

const grams = (v: number) => formatNumber(Math.round(v));

/** The foods of a meal, each with its calories, an X to remove it and an amount to change. */
export function MealFoods({
  foods,
  onChange,
  disabled,
  countedCarbs = null,
}: {
  foods: FoodRow[];
  onChange: (next: FoodRow[]) => void;
  disabled?: boolean;
  /** Carbs the person counted. The total uses them in place of the foods' carbs, as the day does. */
  countedCarbs?: number | null;
}) {
  const theme = useTheme();
  const update = (key: number, change: (row: FoodRow) => FoodRow) =>
    onChange(foods.map((r) => (r.key === key ? change(r) : r)));

  const step = (row: FoodRow, dir: 1 | -1) => {
    const amount = stepAmount(row.amount, dir);
    if (amount === null) return;
    // A typed amount has no price to scale, so stepping it changes the words and stays not priced.
    if (!row.priced) return update(row.key, (r) => ({ ...r, amount }));
    update(row.key, (r) => ({
      ...scaleFood(r.base, amount),
      key: r.key,
      base: r.base,
      removed: false,
      priced: true,
    }));
  };

  const counted = foods.filter((r) => r.priced && !r.removed);
  const sum = totals(counted);
  const total =
    countedCarbs === null
      ? nutritionLine(sum)
      : [
          nutritionLine({ ...sum, carbs_g: null, protein_g: null, fat_g: null, fiber_g: null }),
          `${grams(countedCarbs)} g carbs (counted)`,
          nutritionLine({
            kcal: null,
            carbs_g: null,
            protein_g: sum.protein_g,
            fat_g: sum.fat_g,
            fiber_g: sum.fiber_g,
          }),
        ].join(', ');

  return (
    <View>
      <View style={[styles.list, { borderColor: theme.border, backgroundColor: theme.surface }]}>
        {foods.map((row, i) => (
          <View
            key={row.key}
            style={[
              i > 0 && { borderTopWidth: StyleSheet.hairlineWidth, borderTopColor: theme.border },
              styles.row,
              row.removed && { backgroundColor: theme.surfaceAlt },
            ]}
          >
            {row.removed ? (
              <View style={styles.line}>
                <AppText variant="small" tone="secondary" style={styles.grow}>
                  {`${row.food} removed`}
                </AppText>
                <Pressable
                  accessibilityRole="button"
                  accessibilityLabel={`Undo removing ${row.food}`}
                  accessibilityState={{ disabled: !!disabled }}
                  disabled={disabled}
                  onPress={() => update(row.key, (r) => ({ ...r, removed: false }))}
                  style={styles.undo}
                >
                  <AppText variant="small" tone="link" bold>
                    Undo
                  </AppText>
                </Pressable>
              </View>
            ) : (
              <>
                <View style={styles.line}>
                  <AppText bold style={styles.grow}>
                    {row.food}
                  </AppText>
                  <AppText
                    variant="small"
                    bold={row.priced}
                    tone={row.priced ? undefined : 'secondary'}
                  >
                    {row.priced ? `${grams(row.kcal)} cal` : 'not priced'}
                  </AppText>
                  <Pressable
                    accessibilityRole="button"
                    accessibilityLabel={`Remove ${row.food}`}
                    accessibilityState={{ disabled: !!disabled }}
                    disabled={disabled}
                    onPress={() => update(row.key, (r) => ({ ...r, removed: true }))}
                    style={[styles.round, { borderColor: theme.inputBorder }]}
                  >
                    <AppText bold>✕</AppText>
                  </Pressable>
                </View>
                <View style={styles.line}>
                  <AppText variant="caption" tone="secondary" style={styles.grow}>
                    {row.priced
                      ? `${grams(row.protein_g)} g protein · ${grams(row.carbs_g)} g carbs`
                      : 'changed, not priced yet'}
                  </AppText>
                  <View style={[styles.stepper, { borderColor: theme.inputBorder }]}>
                    {stepAmount(row.amount, -1) !== null ? (
                      <StepButton
                        label={`Less ${row.food}`}
                        mark="−"
                        disabled={disabled}
                        onPress={() => step(row, -1)}
                      />
                    ) : (
                      <StepGap />
                    )}
                    <TextInput
                      accessibilityLabel={`Amount of ${row.food}`}
                      editable={!disabled}
                      value={row.amount}
                      maxLength={60}
                      onChangeText={(amount) =>
                        update(row.key, (r) => ({ ...r, amount, priced: false }))
                      }
                      style={[
                        styles.amount,
                        { color: theme.text, backgroundColor: theme.inputBackground },
                        !row.priced && { backgroundColor: theme.seriesBand },
                      ]}
                    />
                    {stepAmount(row.amount, 1) !== null ? (
                      <StepButton
                        label={`More ${row.food}`}
                        mark="+"
                        disabled={disabled}
                        onPress={() => step(row, 1)}
                      />
                    ) : (
                      <StepGap />
                    )}
                  </View>
                </View>
              </>
            )}
          </View>
        ))}
      </View>
      <View style={styles.total}>
        <AppText bold>Meal total</AppText>
        <AppText>{total}</AppText>
      </View>
    </View>
  );
}

/** Holds a step button's place, so the amount box stays put while typing. */
function StepGap() {
  return (
    <View
      accessibilityElementsHidden
      importantForAccessibility="no-hide-descendants"
      pointerEvents="none"
      style={[styles.step, { opacity: 0 }]}
    />
  );
}

function StepButton({
  label,
  mark,
  disabled,
  onPress,
}: {
  label: string;
  mark: string;
  disabled?: boolean;
  onPress: () => void;
}) {
  return (
    <Pressable
      accessibilityRole="button"
      accessibilityLabel={label}
      accessibilityState={{ disabled: !!disabled }}
      disabled={disabled}
      onPress={onPress}
      style={styles.step}
    >
      <AppText tone="link" bold>
        {mark}
      </AppText>
    </Pressable>
  );
}

const styles = StyleSheet.create({
  list: { borderWidth: 1, borderRadius: radius.md, overflow: 'hidden' },
  row: { padding: space.md, gap: space.sm },
  line: { flexDirection: 'row', alignItems: 'center', gap: space.sm },
  grow: { flex: 1 },
  undo: { minHeight: 44, justifyContent: 'center', paddingHorizontal: space.sm },
  round: {
    width: 44,
    height: 44,
    borderRadius: radius.pill,
    borderWidth: 1,
    alignItems: 'center',
    justifyContent: 'center',
  },
  stepper: {
    flexDirection: 'row',
    alignItems: 'center',
    borderWidth: 1,
    borderRadius: radius.pill,
    overflow: 'hidden',
  },
  step: { width: 44, height: 44, alignItems: 'center', justifyContent: 'center' },
  amount: {
    width: 112,
    height: 44,
    paddingHorizontal: space.sm,
    textAlign: 'center',
  },
  total: { paddingTop: space.md, gap: space.xs },
});
