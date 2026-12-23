import type { EstimateItem, MealEstimated, MealFood, MealIn } from '@/api/types';
import type { Totals } from '@/lib/foods';

import { rowsFrom, type FoodRow } from './MealFoods';

/**
 * A meal to check. `foods: null` means price it on open. `foods: []` with `needsEstimate` opens
 * stale, with no call. Foods that are listed open as the current estimate.
 */
export type Draft = {
  description: string;
  when: string;
  sure: boolean;
  carbs: string;
  foods: MealFood[] | null;
  needsEstimate?: boolean;
  /** The total before, shown above the new one when a meal is estimated again. */
  was?: Totals | null;
  /** A meal that is already saved. A failed estimate keeps its last good foods when its words are the same. */
  existing?: boolean;
  /** The saved foods of a meal priced again on open, kept when that estimate fails. */
  fallback?: MealFood[];
  /** Why there are no numbers, when the estimate failed before the check opened. */
  failed?: string;
  /** A saved meal this one repeats, sent as from_meal so its food tags are reused. */
  fromMeal?: number;
};

export const AFTER_SAVING = ' It will be estimated after saving.';
export const KEEPS_NUMBERS = ' The meal keeps the numbers shown.';
const NONE_BACK = 'No estimate for this meal.';
export const NO_ESTIMATE = `${NONE_BACK}${AFTER_SAVING}`;

/** Why an estimate failed, and what happens next. When meal help is off the server's message says it all. */
export function failureText(message: string, code: string | null, kept: boolean): string {
  if (code === 'unavailable' || code === 'no_api_key') return message;
  return message + (kept ? KEEPS_NUMBERS : AFTER_SAVING);
}

export type Item = {
  key: number;
  description: string;
  when: string;
  sure: boolean;
  carbs: string;
  /** Words in the "Anything else?" box, not yet priced or added to the description. */
  more: string;
  rows: FoodRow[];
  /** The words and carbs the rows were priced from, or null when they have not been priced. */
  priced: { description: string; carbs: string } | null;
  /** Why the estimate failed, and whether the meal keeps the numbers shown. */
  failed: string | null;
  pricing: boolean;
  /** True when the last update dropped food edits made before it. */
  replaced: boolean;
  was?: Totals | null;
  existing: boolean;
  /** The saved foods and the words they were priced from, kept when a new estimate of them fails. */
  fallback: { description: string; foods: MealFood[] } | null;
  fromMeal?: number;
};

export function openItem(d: Draft, key: number): Item {
  const base = {
    key,
    description: d.description,
    when: d.when,
    sure: d.sure,
    carbs: d.carbs,
    more: '',
    failed: null,
    replaced: false,
    was: d.was,
    existing: !!d.existing,
    fallback: d.fallback?.length ? { description: d.description.trim(), foods: d.fallback } : null,
    fromMeal: d.fromMeal,
  };
  if (d.failed) {
    const priced = { description: d.description.trim(), carbs: d.carbs.trim() };
    return { ...base, rows: [], priced, failed: d.failed, pricing: false };
  }
  if (d.foods === null) {
    return { ...base, rows: [], priced: null, pricing: true };
  }
  const current = d.foods.length > 0 && !d.needsEstimate;
  return {
    ...base,
    rows: rowsFrom(d.foods),
    priced: current ? { description: d.description.trim(), carbs: d.carbs.trim() } : null,
    pricing: false,
  };
}

const wordsChanged = (i: Item) =>
  !i.priced || i.priced.description !== i.description.trim() || i.priced.carbs !== i.carbs.trim();
const foodsChanged = (i: Item) => i.rows.some((r) => !r.priced && !r.removed);

/** Whether the numbers shown are out of date. Save is hidden until they are updated. */
export const isStale = (i: Item) =>
  !i.pricing && (wordsChanged(i) || foodsChanged(i) || !!i.more.trim());

const edited = (r: FoodRow) => r.removed || !r.priced || r.amount !== r.base.amount;

/** Whether the words differ from the last priced ones, so the foods are priced from scratch. */
export const wordsMoved = (i: Item) => !i.priced || i.priced.description !== i.description.trim();

/**
 * Every food is removed and the words have not moved, so there is nothing to save or to re-price.
 * A change to the carbs alone does not unblock it, because it re-prices the foods that are left.
 */
export const isBlocked = (i: Item) =>
  !i.pricing &&
  !i.more.trim() &&
  !wordsMoved(i) &&
  i.rows.length > 0 &&
  i.rows.every((r) => r.removed);

/** The meal with the words of the "Anything else?" box joined to its description, and the box empty. */
export function joinMore(i: Item): Item {
  const more = i.more.trim();
  if (!more) return i;
  return { ...i, description: `${i.description.trim()}, ${more}`, more: '' };
}

/**
 * The added words' foods put after the meal's own, which keep their changes. The joined words count
 * as priced, so only an amount typed on an older row can still make the meal stale.
 */
export function addFoods(i: Item, foods: MealFood[]): Item {
  const joined = joinMore(i);
  const start = i.rows.reduce((top, r) => Math.max(top, r.key + 1), 0);
  const added = rowsFrom(foods).map((r) => ({ ...r, key: start + r.key }));
  return {
    ...joined,
    rows: [...i.rows, ...added],
    priced: { description: joined.description.trim(), carbs: i.carbs.trim() },
    failed: null,
    pricing: false,
  };
}

/** What to send to price this meal again. Words that changed start over, foods alone are re-priced. */
export function requestFor(i: Item): EstimateItem {
  const item: EstimateItem = { description: i.description.trim() };
  if (i.carbs.trim()) item.carbs_g = Number(i.carbs);
  const kept = i.rows.filter((r) => !r.removed);
  if (!wordsMoved(i) && kept.length) {
    item.foods = kept.map((r) => ({ food: r.food, amount: r.amount }));
  }
  return item;
}

export function applyAnswer(i: Item, answer: MealEstimated | undefined, sent: Item): Item {
  const priced = { description: sent.description.trim(), carbs: sent.carbs.trim() };
  const dropped = sent.rows.some(edited) && wordsMoved(sent) && sent.rows.length > 0;
  // No foods back is a failure too, so a saved meal keeps its numbers.
  if (!answer || answer.foods.length === 0) return applyFailure(i, NONE_BACK, sent);
  return {
    ...i,
    rows: rowsFrom(answer.foods),
    priced,
    failed: null,
    pricing: false,
    replaced: dropped,
  };
}

/**
 * The estimate call failed. A saved meal whose words are the same keeps its last good foods, with
 * typed amounts back as they were priced, so what is saved is what is shown. Otherwise there are no
 * numbers, and the meal is estimated after saving.
 */
export function applyFailure(
  i: Item,
  message: string,
  sent: Item,
  code: string | null = null,
): Item {
  const priced = { description: sent.description.trim(), carbs: sent.carbs.trim() };
  const rows = i.existing ? keptRows(i, sent) : null;
  return {
    ...i,
    rows: rows ?? [],
    priced,
    failed: failureText(message, code, rows !== null),
    pricing: false,
    replaced: false,
  };
}

function keptRows(i: Item, sent: Item): FoodRow[] | null {
  if (sent.rows.some((r) => !r.removed)) {
    if (wordsMoved(sent)) return null;
    return sent.rows.map((r) =>
      r.priced ? r : { ...r.base, key: r.key, base: r.base, removed: r.removed, priced: true },
    );
  }
  if (sent.rows.length === 0 && i.fallback?.description === sent.description.trim()) {
    return rowsFrom(i.fallback.foods);
  }
  return null;
}

/** The body to save. Foods go with it only when the estimate is current, never stale numbers. */
export function bodyFor(i: Item): MealIn {
  const body: MealIn = {
    description: i.description.trim(),
    when: i.when,
    carbs_g: i.carbs.trim() ? Number(i.carbs) : null,
  };
  const kept = i.rows.filter((r) => !r.removed);
  // Rows that stay after a failure are the last good estimate, so they are sent too.
  if (!isStale(i) && kept.length) {
    body.foods = kept.map((r) => ({
      food: r.food,
      amount: r.amount,
      kcal: r.kcal,
      carbs_g: r.carbs_g,
      protein_g: r.protein_g,
      fat_g: r.fat_g,
      fiber_g: r.fiber_g,
    }));
  }
  if (body.foods && i.fromMeal !== undefined) body.from_meal = i.fromMeal;
  return body;
}
