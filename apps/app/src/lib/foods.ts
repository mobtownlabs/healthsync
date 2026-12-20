import type { MealFood as Food } from '../api/types';

export type Totals = {
  kcal: number;
  carbs_g: number;
  protein_g: number;
  fat_g: number;
  fiber_g: number;
};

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
const LEADING =
  /^\s*(?:(\d+)\s+(\d+)\/(\d+)|(\d+)\s*([¼½¾⅓⅔])|(\d+)\/(\d+)|(\d+(?:\.\d+)?|\.\d+)|([¼½¾⅓⅔]))/;

const VULGAR: Record<string, number> = { '¼': 0.25, '½': 0.5, '¾': 0.75, '⅓': 1 / 3, '⅔': 2 / 3 };

function parse(amount: string): { n: number; end: number } | null {
  const m = LEADING.exec(amount);
  if (!m) return null;
  let n: number;
  if (m[1] !== undefined) {
    if (Number(m[3]) === 0) return null;
    n = Number(m[1]) + Number(m[2]) / Number(m[3]);
  } else if (m[4] !== undefined) {
    n = Number(m[4]) + (VULGAR[m[5] ?? ''] ?? 0);
  } else if (m[6] !== undefined) {
    if (Number(m[7]) === 0) return null;
    n = Number(m[6]) / Number(m[7]);
  } else if (m[8] !== undefined) {
    n = Number(m[8]);
  } else {
    n = VULGAR[m[9] ?? ''] ?? 0;
  }
  if (!Number.isFinite(n)) return null;
  return { n, end: m[0].length };
}

export function amountNumber(amount: string): number | null {
  const p = parse(amount);
  return p && p.n > 0 ? p.n : null;
}

const WRITTEN: [string, number][] = [
  ['¼', 0.25],
  ['¾', 0.75],
  ['⅓', 1 / 3],
  ['⅔', 2 / 3],
];

function write(n: number): string {
  if (n === 0.5) return '½';
  const whole = Math.floor(n + 1e-9);
  const part = WRITTEN.find(([, v]) => Math.abs(n - whole - v) < 1e-6);
  if (part) return `${whole > 0 ? whole : ''}${part[0]}`;
  return String(round1(n));
}

const SIZES = ['large', 'medium', 'small'];
const NO_PLURAL = ['oz', 'g', 'ml', 'tbsp', 'tsp', 'lb'];
const PLAIN_S_O = ['taco', 'burrito', 'avocado', 'photo', 'kilo', 'piano'];
const VES_WORDS = ['loaf', 'half']; // loaf, loaves; half, halves
const E_WORDS = ['shoes']; // the e is part of the word, not an es ending
const IE_WORDS = ['cookies', 'brownies', 'smoothies', 'pies', 'veggies', 'calories'];

function pluralWord(word: string): string {
  const w = word.toLowerCase();
  if (VES_WORDS.includes(w)) return `${word.slice(0, -1)}ves`;
  if (/(ch|sh|x|ss|z)$/.test(w)) return `${word}es`;
  if (w.endsWith('s')) return word; // oats, fries: cannot tell, leave it
  if (w.endsWith('o') && !PLAIN_S_O.includes(w)) return `${word}es`;
  if (/[^aeiou]y$/.test(w)) return `${word.slice(0, -1)}ies`;
  return `${word}s`;
}

function singularWord(word: string): string {
  const w = word.toLowerCase();
  if (VES_WORDS.map((v) => `${v.slice(0, -1)}ves`).includes(w)) return `${word.slice(0, -3)}f`;
  if (E_WORDS.includes(w)) return word.slice(0, -1);
  if (w.endsWith('ies') && !IE_WORDS.includes(w) && w.length > 4) {
    return `${word.slice(0, -3)}y`;
  }
  if (/(ch|sh|x|ss)es$/.test(w) || /[^aeiou]oes$/.test(w)) return word.slice(0, -2);
  // hummus, asparagus, glass: the s is part of the word.
  if (w.endsWith('s') && !/(ss|us)$/.test(w)) return word.slice(0, -1);
  return word;
}

// Applies the plural rule to the noun after the number, skipping a size word.
function pluralize(rest: string, from: number, to: number): string {
  const goUp = from <= 1 && to > 1;
  const goDown = from > 1 && to <= 1;
  if (!goUp && !goDown) return rest;
  if (/^\s*[x×]\s*\d/i.test(rest)) return rest; // "2 x 8 oz": only the count steps
  const re = /(\s*)([A-Za-z]+)(?![A-Za-z/])/y;
  let at = 0;
  re.lastIndex = at;
  let m = re.exec(rest);
  if (!m) return rest;
  if (SIZES.includes((m[2] ?? '').toLowerCase())) {
    at = m[0].length;
    re.lastIndex = at;
    m = re.exec(rest);
    if (!m) return rest;
  } else if (NO_PLURAL.includes((m[2] ?? '').toLowerCase())) {
    return rest;
  }
  const word = m[2] ?? '';
  // "1 half cup": half is an amount word here, not the thing counted.
  if (/^(half|halves)$/i.test(word) && /^\s+[A-Za-z]/.test(rest.slice(at + m[0].length)))
    return rest;
  const next = goUp ? pluralWord(word) : singularWord(word);
  return rest.slice(0, at) + (m[1] ?? '') + next + rest.slice(at + m[0].length);
}

export function stepAmount(amount: string, dir: 1 | -1): string | null {
  const p = parse(amount);
  if (!p || p.n <= 0) return null;
  let next: number;
  if (dir === 1) next = p.n < 1 ? 1 : p.n + 1;
  else if (p.n <= 0.5) return null;
  else next = Math.max(0.5, p.n - 1);
  const rest = pluralize(amount.slice(p.end), p.n, next);
  return `${write(next)}${rest.startsWith(' ') || rest === '' || /^[x×]\s*\d/i.test(rest) ? '' : ' '}${rest}`;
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
