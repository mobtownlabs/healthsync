import { amountNumber, scaleFood, stepAmount, totals } from '../lib/foods';

const food = {
  food: 'Toast',
  amount: '1 slice',
  kcal: 160,
  carbs_g: 33,
  protein_g: 5,
  fat_g: 2,
  fiber_g: 3,
};

describe('stepAmount', () => {
  const cases: [string, 1 | -1, string | null][] = [
    ['1 slice', 1, '2 slices'],
    ['1¾ cups', -1, '¾ cup'],
    ['1¼ cups', 1, '2¼ cups'],
    ['1⅓ cups', 1, '2⅓ cups'],
    ['1 ⅔ cups', -1, '⅔ cup'],
    ['¼ cup', 1, '1 cup'],
    ['1x8 oz', 1, '2x8 oz'],
    ['2x8 oz', -1, '1x8 oz'],
    ['1 half cup', 1, '2 half cup'],
    ['1 half', 1, '2 halves'],
    ['2 slices', -1, '1 slice'],
    ['1 slice', -1, '½ slice'],
    ['½ cup', -1, null],
    ['½ cup', 1, '1 cup'],
    ['1 tbsp', 1, '2 tbsp'],
    ['12 oz', 1, '13 oz'],
    ['1.5 cups', 1, '2.5 cups'],
    ['1/2 cup', 1, '1 cup'],
    ['1 1/2 cups', 1, '2.5 cups'],
    ['1 1/2 cups', -1, '½ cup'],
    ['2 large', 1, '3 large'],
    ['2 large eggs', 1, '3 large eggs'],
    ['0.5 oz', 1, '1 oz'],
    ['0.5 oz', -1, null],
    ['1 glass', -1, '½ glass'],
    ['a handful', 1, null],
    ['a handful', -1, null],
    ['', 1, null],
    ['0 cups', 1, null],
    ['1/0 cup', 1, null],
    ['1 sandwich', 1, '2 sandwiches'],
    ['2 sandwiches', -1, '1 sandwich'],
    ['1 peach', 1, '2 peaches'],
    ['2 peaches', -1, '1 peach'],
    ['1 tomato', 1, '2 tomatoes'],
    ['2 tomatoes', -1, '1 tomato'],
    ['1 glass', 1, '2 glasses'],
    ['2 glasses', -1, '1 glass'],
    ['1 berry', 1, '2 berries'],
    ['2 berries', -1, '1 berry'],
    ['1 slice', 1, '2 slices'],
    ['2 slices', -1, '1 slice'],
    ['1 taco', 1, '2 tacos'],
    ['2 tacos', -1, '1 taco'],
    ['2 cookies', -1, '1 cookie'],
    ['1 tray', 1, '2 trays'],
    ['1 large egg', 1, '2 large eggs'],
    ['2 large eggs', -1, '1 large egg'],
    ['1 medium banana', 1, '2 medium bananas'],
    ['1.2 cups', -1, '½ cup'],
    ['1.1 oz', -1, '½ oz'],
    ['1.5 oz', -1, '½ oz'],
    ['2 hummus', -1, '1 hummus'],
    ['2 asparagus', -1, '1 asparagus'],
    ['2 x 8 oz', 1, '3 x 8 oz'],
    ['1 x 8 oz', -1, '½ x 8 oz'],
    ['1 x 8 oz', 1, '2 x 8 oz'],
    ['2 x 8 oz', -1, '1 x 8 oz'],
    ['1 shoe', 1, '2 shoes'],
    ['2 shoes', -1, '1 shoe'],
    ['1 loaf', 1, '2 loaves'],
    ['2 loaves', -1, '1 loaf'],
    ['1 half', 1, '2 halves'],
    ['2 halves', -1, '1 half'],
    ['¼ cup', 1, '1 cup'],
    ['¾ cup', -1, '½ cup'],
  ];
  it.each(cases)('%s %i gives %s', (amount, dir, want) => {
    expect(stepAmount(amount, dir)).toBe(want);
  });

  it('never gives NaN or a zero amount', () => {
    for (const a of ['½ cup', '1 slice', '1.5 cups', '1/2 cup', '3', '0.3 oz']) {
      for (const d of [1, -1] as const) {
        const r = stepAmount(a, d);
        if (r !== null) {
          expect(r).not.toMatch(/NaN/);
          expect(r).not.toMatch(/^0(\.0)?\b/);
        }
      }
    }
  });
});

describe('amountNumber', () => {
  it('reads numbers and fractions', () => {
    expect(amountNumber('2')).toBe(2);
    expect(amountNumber('1.5 cups')).toBe(1.5);
    expect(amountNumber('½ cup')).toBe(0.5);
    expect(amountNumber('1/2 cup')).toBe(0.5);
    expect(amountNumber('1 1/2 cups')).toBe(1.5);
    expect(amountNumber('a handful')).toBeNull();
    expect(amountNumber('¼ cup')).toBe(0.25);
    expect(amountNumber('¾ cup')).toBe(0.75);
    expect(amountNumber('1 ⅓ cups')).toBeCloseTo(1.333, 3);
    expect(amountNumber('⅔ cup')).toBeCloseTo(0.667, 3);
    expect(amountNumber('2 x 8 oz')).toBe(2);
  });
});

describe('scaleFood', () => {
  it('prices a quarter step from the exact value', () => {
    const amount = stepAmount('1¾ cups', -1) ?? '';
    expect(scaleFood({ ...food, amount: '1¾ cups' }, amount).kcal).toBe(68.6);
  });
  it('scales every nutrient', () => {
    const f = scaleFood(food, '2 slices');
    expect(f.amount).toBe('2 slices');
    expect(f.kcal).toBe(320);
    expect(f.carbs_g).toBe(66);
    expect(f.protein_g).toBe(10);
  });
  it('keeps numbers when an amount has no number', () => {
    const f = scaleFood(food, 'a handful');
    expect(f.kcal).toBe(160);
    expect(f.amount).toBe('a handful');
  });
});

describe('totals', () => {
  it('sums and rounds to 0.1', () => {
    const t = totals([food, { ...food, kcal: 100.04, carbs_g: 0.1, fiber_g: 0.2 }]);
    expect(t.kcal).toBe(260);
    expect(t.carbs_g).toBe(33.1);
    expect(t.fiber_g).toBe(3.2);
  });
  it('is zero for no foods', () => {
    expect(totals([]).kcal).toBe(0);
  });
});
