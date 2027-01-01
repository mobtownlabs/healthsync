import { fitText, textWidth } from '@/charts/scale';

/** `row` 0 is beside the dots, 1 is the row above it. */
export type MealLabel = { text: string; x: number; anchor: 'start' | 'end'; row: 0 | 1 };

/** From the meal's line to its name, and the least space kept clear beyond the name. */
const GAP = 8;
const CLEAR = 6;
const MAX_WIDTH = 140;

/**
 * Meal names beside their lines. A name goes to the right of its line when the next line leaves
 * room, otherwise to the left, one row up when the name of the meal before is in its way. A meal just
 * logged is at the right edge, so its name is on the left. No name crosses another meal's line. Null
 * when neither side has room. `meals` are in time order.
 */
export function placeMealLabels(
  meals: { x: number; name: string | null }[],
  plot: { left: number; right: number },
  size: number,
): (MealLabel | null)[] {
  const least = textWidth('Lunch', size);
  let taken = plot.left; // how far right the names in row 0 reach
  return meals.map(({ x, name }, i) => {
    if (!name) return null;
    const right = (meals[i + 1]?.x ?? plot.right) - x - GAP - CLEAR;
    if (right >= least) {
      const text = fitText(name, Math.min(right, MAX_WIDTH), size);
      taken = x + GAP + textWidth(text, size);
      return { text, x: x + GAP, anchor: 'start', row: 0 };
    }
    const before = i ? meals[i - 1]!.x + GAP : plot.left;
    const left = x - GAP - CLEAR - before;
    if (left < least) return null;
    const text = fitText(name, Math.min(left, MAX_WIDTH), size);
    const row = x - GAP - textWidth(text, size) < taken + CLEAR ? 1 : 0;
    return { text, x: x - GAP, anchor: 'end', row };
  });
}
