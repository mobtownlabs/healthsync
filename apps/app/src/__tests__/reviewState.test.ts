import type { MealFood } from '@/api/types';
import { rowsFrom } from '@/components/meals/MealFoods';
import {
  applyAnswer,
  addFoods,
  applyFailure,
  bodyFor,
  isBlocked,
  isStale,
  openItem,
  requestFor,
  type Draft,
  type Item,
} from '@/components/meals/reviewState';

const f = (food: string, amount: string, kcal: number): MealFood => ({
  food,
  amount,
  kcal,
  carbs_g: 1,
  protein_g: 2,
  fat_g: 3,
  fiber_g: 4,
});
const FOODS = [f('Eggs', '2 large', 180), f('Toast', '1 slice', 160)];
const draft = (over: Partial<Draft> = {}): Draft => ({
  description: 'Eggs and toast',
  when: '2026-12-05T08:00',
  sure: true,
  carbs: '',
  foods: FOODS,
  ...over,
});
const open = (over: Partial<Draft> = {}) => openItem(draft(over), 0);

describe('requestFor', () => {
  it('sends only the words when they changed, dropping foods', () => {
    const i = { ...open(), description: 'Oatmeal' };
    expect(requestFor(i)).toEqual({ description: 'Oatmeal' });
  });

  it('keeps the foods and sends carbs when only carbs changed', () => {
    const i = { ...open(), carbs: '40' };
    expect(requestFor(i)).toEqual({
      description: 'Eggs and toast',
      carbs_g: 40,
      foods: [
        { food: 'Eggs', amount: '2 large' },
        { food: 'Toast', amount: '1 slice' },
      ],
    });
  });

  it('leaves out removed foods, and carbs when empty', () => {
    const i = open();
    const rows = i.rows.map((r) => (r.food === 'Toast' ? { ...r, removed: true } : r));
    expect(requestFor({ ...i, rows })).toEqual({
      description: 'Eggs and toast',
      foods: [{ food: 'Eggs', amount: '2 large' }],
    });
  });
});

describe('applyAnswer', () => {
  const answer = { foods: [f('Oatmeal', '1 cup', 150)], totals: null };

  it('says food edits were replaced only when the words changed', () => {
    const edited = (i: Item) => ({
      ...i,
      rows: i.rows.map((r) => (r.key === 0 ? { ...r, removed: true } : r)),
    });
    const words = edited({ ...open(), description: 'Oatmeal' });
    expect(applyAnswer(words, answer, words).replaced).toBe(true);
    const carbs = edited({ ...open(), carbs: '40' });
    const out = applyAnswer(carbs, answer, carbs);
    expect(out.replaced).toBe(false);
    expect(out.priced).toEqual({ description: 'Eggs and toast', carbs: '40' });
    expect(out.rows.every((r) => r.priced && !r.removed)).toBe(true);
  });

  it('keeps the foods of a saved meal when no foods come back for its same words', () => {
    const i = open({ existing: true });
    const rows = i.rows.map((r) => (r.key === 1 ? { ...r, amount: 'a lot', priced: false } : r));
    const sent = { ...i, rows };
    const out = applyAnswer(sent, { foods: [], totals: null }, sent);
    expect(out.failed).toBe('No estimate for this meal. The meal keeps the numbers shown.');
    expect(bodyFor(out).foods?.map((f) => [f.food, f.amount, f.kcal])).toEqual([
      ['Eggs', '2 large', 180],
      ['Toast', '1 slice', 160],
    ]);
  });

  it('treats an empty answer as no estimate', () => {
    const i = open();
    const out = applyAnswer(i, { foods: [], totals: null }, i);
    expect(out.failed).toMatch(/^No estimate for this meal\./);
    expect(out.rows).toEqual([]);
  });
});

describe('bodyFor', () => {
  it('strips the row extras and leaves removed foods out', () => {
    const i = open();
    const rows = i.rows.map((r) => (r.key === 1 ? { ...r, removed: true } : r));
    const body = bodyFor({ ...i, rows });
    expect(body.foods).toEqual([
      {
        food: 'Eggs',
        amount: '2 large',
        kcal: 180,
        carbs_g: 1,
        protein_g: 2,
        fat_g: 3,
        fiber_g: 4,
      },
    ]);
    expect(body.carbs_g).toBeNull();
  });

  it('leaves foods out after a failure', () => {
    const i = open();
    const body = bodyFor(applyFailure(i, 'Claude could not estimate this meal now.', i));
    expect(body).not.toHaveProperty('foods');
  });

  it('leaves foods out when stale', () => {
    expect(bodyFor({ ...open(), description: 'Oatmeal' })).not.toHaveProperty('foods');
  });
});

describe('isBlocked', () => {
  it('is true when every food of a current estimate is removed, and not after the words change', () => {
    const i = open();
    const rows = rowsFrom(FOODS).map((r) => ({ ...r, removed: true }));
    expect(isBlocked({ ...i, rows })).toBe(true);
    expect(isBlocked({ ...i, rows, description: 'Oatmeal' })).toBe(false);
    expect(isBlocked(i)).toBe(false);
  });

  it('stays true when only the carbs changed, and is false when the words changed too', () => {
    const i = open();
    const rows = rowsFrom(FOODS).map((r) => ({ ...r, removed: true }));
    expect(isBlocked({ ...i, rows, carbs: '30' })).toBe(true);
    expect(isBlocked({ ...i, rows, carbs: '30', description: 'Oatmeal' })).toBe(false);
  });

  it('is true when every kept food is removed after a failed estimate', () => {
    const i = open({ existing: true });
    const out = applyFailure(i, 'The daily limit is used up.', i, '429');
    expect(out.failed).toBe('The daily limit is used up. The meal keeps the numbers shown.');
    expect(isBlocked({ ...out, rows: out.rows.map((r) => ({ ...r, removed: true })) })).toBe(true);
  });
});

describe('addFoods', () => {
  it('gives new rows keys above the existing ones, joins the words and empties the box', () => {
    const i = { ...open(), more: ' and a banana ' };
    const out = addFoods(i, [f('Banana', '1 medium', 105)]);
    expect(out.rows.map((r) => [r.key, r.food])).toEqual([
      [0, 'Eggs'],
      [1, 'Toast'],
      [2, 'Banana'],
    ]);
    expect(out.description).toBe('Eggs and toast, and a banana');
    expect(out.more).toBe('');
    expect(isStale(out)).toBe(false);
  });

  it('typed words in the box make a meal stale and never blocked', () => {
    const i = open();
    const rows = rowsFrom(FOODS).map((r) => ({ ...r, removed: true }));
    expect(isBlocked({ ...i, rows, more: 'a banana' })).toBe(false);
    expect(isStale({ ...i, more: 'a banana' })).toBe(true);
    expect(isStale({ ...i, more: '  ' })).toBe(false);
  });
});
