import type { MealFood as Food } from '../api/types';

export type Totals = {
  kcal: number;
  carbs_g: number;
  protein_g: number;
  fat_g: number;
  fiber_g: number;
};

const NO_PLURAL = ['oz', 'g', 'ml', 'tbsp', 'tsp', 'lb', 'large', 'medium', 'small'];

const round1 = (n: number) => Math.round(n * 10) / 10;

export function totals(foods: Food[]): Totals {
  const sum = (key: keyof Totals) => round1(foods.reduce((acc, f) => acc + (f[key] || 0), 0));
  return {
    kcal: sum('kcal'),
    carbs_g: sum('carbs_g'),
    protein_g: sum('protein_g'),
    fat_g: sum('fat_g'),
    fiber_g: sum('fiber_g'),
  };
}

// The leading number of an amount, and where it ends.
const LEADING = /^\s*(?:(\d+)\s+(\d+)\/(\d+)|(\d+)\s*½|(\d+)\/(\d+)|(\d+(?:\.\d+)?|\.\d+)|½)/;

function parse(amount: string): { n: number; end: number } | null {
  const m = LEADING.exec(amount);
  if (!m) return null;
  let n: number;
  if (m[1] !== undefined) {
    if (Number(m[3]) === 0) return null;
    n = Number(m[1]) + Number(m[2]) / Number(m[3]);
  } else if (m[4] !== undefined) {
    n = Number(m[4]) + 0.5;
  } else if (m[5] !== undefined) {
    if (Number(m[6]) === 0) return null;
    n = Number(m[5]) / Number(m[6]);
  } else if (m[7] !== undefined) {
    n = Number(m[7]);
  } else {
    n = 0.5;
  }
  if (!Number.isFinite(n)) return null;
  return { n, end: m[0].length };
}

export function amountNumber(amount: string): number | null {
  const p = parse(amount);
  return p && p.n > 0 ? p.n : null;
}

function write(n: number): string {
  if (n === 0.5) return '½';
  return String(round1(n));
}

function pluralize(rest: string, from: number, to: number): string {
  const m = /^(\s*)([A-Za-z]+)(?![A-Za-z/])/.exec(rest);
  if (!m) return rest;
  const word = m[2] ?? '';
  if (NO_PLURAL.includes(word.toLowerCase())) return rest;
  let next = word;
  if (from <= 1 && to > 1 && !word.endsWith('s')) next = `${word}s`;
  else if (from > 1 && to <= 1 && word.endsWith('s') && !word.endsWith('ss')) {
    next = word.slice(0, -1);
  }
  return (m[1] ?? '') + next + rest.slice(m[0].length);
}

export function stepAmount(amount: string, dir: 1 | -1): string | null {
  const p = parse(amount);
  if (!p || p.n <= 0) return null;
  let next: number;
  if (dir === 1) next = p.n < 1 ? 1 : p.n + 1;
  else if (p.n <= 0.5) return null;
  else next = p.n <= 1 ? 0.5 : p.n - 1;
  const rest = pluralize(amount.slice(p.end), p.n, next);
  return `${write(next)}${rest.startsWith(' ') || rest === '' ? '' : ' '}${rest}`;
}

export function scaleFood(food: Food, amount: string): Food {
  const from = amountNumber(food.amount);
  const to = amountNumber(amount);
  if (from === null || to === null) return { ...food, amount };
  const k = to / from;
  return {
    ...food,
    amount,
    kcal: round1(food.kcal * k),
    carbs_g: round1(food.carbs_g * k),
    protein_g: round1(food.protein_g * k),
    fat_g: round1(food.fat_g * k),
    fiber_g: round1(food.fiber_g * k),
  };
}
