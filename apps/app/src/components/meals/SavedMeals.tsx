import { useState } from 'react';
import { Pressable, StyleSheet, View } from 'react-native';

import type { SavedMeal, SavedMeals as SavedList } from '@/api/types';
import { AppText } from '@/components/ui/AppText';
import { Button } from '@/components/ui/Button';
import { radius, space, useTheme } from '@/theme';

const ORDER = ['breakfast', 'lunch', 'snack', 'dinner'] as const;
type Group = (typeof ORDER)[number];
const HEADING: Record<Group, string> = {
  breakfast: 'Your breakfasts',
  lunch: 'Your lunches',
  snack: 'Your snacks',
  dinner: 'Your dinners',
};
const PLURAL: Record<Group, string> = {
  breakfast: 'breakfasts',
  lunch: 'lunches',
  snack: 'snacks',
  dinner: 'dinners',
};

/** "Yogurt bowl · 21×", the count only for a meal logged more than once. */
export const savedLabel = (m: SavedMeal) =>
  m.count > 1 ? `${m.description} · ${m.count}×` : m.description;

/**
 * Meals logged before, by meal time, the one it is now first. A tap opens the check with the
 * meal's foods already priced. Each can be hidden, and hidden ones brought back.
 */
export function SavedMeals({
  saved,
  onPick,
  onHide,
  onUnhide,
}: {
  saved: SavedList;
  onPick: (meal: SavedMeal) => void;
  onHide: (meal: SavedMeal) => void;
  onUnhide: (meal: SavedMeal) => void;
}) {
  const theme = useTheme();
  const [all, setAll] = useState(false);
  const [showHidden, setShowHidden] = useState(false);
  if (!saved.meals.length && !saved.hidden.length) return null;

  const now = saved.group_now as Group;
  const others = ORDER.filter((g) => g !== now);
  const groups = (all ? [now, ...others] : [now]).filter(
    (g) => g === now || saved.meals.some((m) => m.group === g),
  );

  const row = (m: SavedMeal, hidden: boolean) => (
    <View
      key={m.key}
      style={[styles.row, { borderColor: theme.border, backgroundColor: theme.surfaceAlt }]}
    >
      <Pressable
        accessibilityRole="button"
        accessibilityLabel={hidden ? undefined : `Log again, ${savedLabel(m)}`}
        disabled={hidden}
        onPress={() => onPick(m)}
        style={({ pressed }) => [styles.pick, pressed && { opacity: 0.75 }]}
      >
        <AppText tone={hidden ? 'secondary' : 'default'}>{savedLabel(m)}</AppText>
      </Pressable>
      <Pressable
        accessibilityRole="button"
        accessibilityLabel={`${hidden ? 'Suggest again' : "Don't suggest"} ${m.description}`}
        hitSlop={8}
        onPress={() => (hidden ? onUnhide(m) : onHide(m))}
        style={({ pressed }) => [styles.action, pressed && { opacity: 0.75 }]}
      >
        <AppText variant="small" tone="link">
          {hidden ? 'Suggest again' : "Don't suggest"}
        </AppText>
      </Pressable>
    </View>
  );

  return (
    <View style={styles.wrap} testID="saved-meals">
      {groups.map((g) => {
        const meals = saved.meals.filter((m) => m.group === g);
        return (
          <View key={g} style={styles.group}>
            <AppText bold>{HEADING[g]}</AppText>
            {meals.length ? (
              meals.map((m) => row(m, false))
            ) : (
              <AppText variant="small" tone="secondary">
                None logged yet at this time of day.
              </AppText>
            )}
          </View>
        );
      })}
      {!all && others.some((g) => saved.meals.some((m) => m.group === g)) ? (
        <Button
          variant="link"
          title={`Show ${others.map((g) => PLURAL[g]).join(', ')}`}
          onPress={() => setAll(true)}
        />
      ) : null}
      {saved.hidden.length ? (
        <>
          <Button variant="link" title="Hidden meals" onPress={() => setShowHidden((v) => !v)} />
          {showHidden ? saved.hidden.map((m) => row(m, true)) : null}
        </>
      ) : null}
    </View>
  );
}

const styles = StyleSheet.create({
  wrap: { gap: space.sm },
  group: { gap: space.xs },
  row: {
    flexDirection: 'row',
    alignItems: 'center',
    borderWidth: StyleSheet.hairlineWidth * 2,
    borderRadius: radius.sm,
    minHeight: 44,
  },
  pick: {
    flex: 1,
    paddingVertical: space.sm,
    paddingHorizontal: space.md,
    minHeight: 44,
    justifyContent: 'center',
  },
  action: { paddingHorizontal: space.md, minHeight: 44, justifyContent: 'center' },
});
