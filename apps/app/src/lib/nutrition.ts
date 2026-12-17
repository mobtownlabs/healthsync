import { formatNumber } from './format';

type Amounts = {
  kcal: number | null;
  carbs_g: number | null;
  protein_g: number | null;
  fat_g: number | null;
  fiber_g: number | null;
};

const round = (v: number) => formatNumber(Math.round(v));

/** "420 calories, 35 g carbs, 20 g protein, 18 g fat, 4 g fiber", without the ones not known. */
export function nutritionLine(a: Amounts): string {
  const part = (v: number | null, what: string) => (v === null ? [] : [`${round(v)} ${what}`]);
  return [
    ...part(a.kcal, 'calories'),
    ...part(a.carbs_g, 'g carbs'),
    ...part(a.protein_g, 'g protein'),
    ...part(a.fat_g, 'g fat'),
    ...part(a.fiber_g, 'g fiber'),
  ].join(', ');
}

/** The day `by` days after a YYYY-MM-DD day. */
export function shiftDay(day: string, by: number): string {
  return new Date(Date.parse(`${day}T00:00:00Z`) + by * 86_400_000).toISOString().slice(0, 10);
}
