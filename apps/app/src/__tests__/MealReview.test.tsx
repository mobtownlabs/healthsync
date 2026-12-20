import { fireEvent, render, screen, waitFor } from '@testing-library/react-native';

import { ApiError } from '@/api/client';
import type { EstimateItem, MealEstimated, MealFood, MealIn } from '@/api/types';
import { MealReview, type Draft } from '@/components/meals/MealReview';

const food = (name: string, amount: string, kcal: number, p: number, c: number): MealFood => ({
  food: name,
  amount,
  kcal,
  protein_g: p,
  carbs_g: c,
  fat_g: 0,
  fiber_g: 0,
});

const FOODS = [
  food('Scrambled eggs', '2 large', 180, 12, 1),
  food('Sourdough toast', '1 slice', 160, 5, 33),
  food('Butter', '1 tbsp', 100, 0, 0),
];

const answer = (foods: MealFood[]): MealEstimated => ({
  foods,
  totals: {
    kcal: foods.reduce((a, f) => a + f.kcal, 0),
    carbs_g: 0,
    protein_g: 0,
    fat_g: 0,
    fiber_g: 0,
  },
});

const draft = (over: Partial<Draft> = {}): Draft => ({
  description: 'Eggs and toast',
  when: '2026-12-05T08:00',
  sure: true,
  carbs: '',
  foods: null,
  ...over,
});

async function open(
  meals: Draft[],
  estimate: (items: EstimateItem[]) => Promise<MealEstimated[]>,
  onSave: (bodies: MealIn[], saved: () => void) => Promise<void> = async (_b, saved) => saved(),
) {
  await render(<MealReview meals={meals} estimate={estimate} onSave={onSave} onBack={jest.fn()} />);
}

describe('MealReview', () => {
  it('opens, prices every meal in one call, and shows foods and totals', async () => {
    const estimate = jest.fn(async (items: EstimateItem[]) => items.map(() => answer(FOODS)));
    await open([draft(), draft({ description: 'Latte', when: '2026-12-05T10:00' })], estimate);
    await screen.findAllByText('Meal total');
    expect(estimate).toHaveBeenCalledTimes(1);
    expect(estimate.mock.calls[0]?.[0]).toEqual([
      { description: 'Eggs and toast' },
      { description: 'Latte' },
    ]);
    expect(screen.getAllByText('Butter')).toHaveLength(2);
  });

  it('saves exactly the foods shown', async () => {
    const onSave = jest.fn(async (_b: MealIn[], saved: () => void) => saved());
    await open([draft()], async () => [answer(FOODS)], onSave);
    await screen.findByText('Meal total');
    await fireEvent.press(screen.getByLabelText('Remove Butter'));
    await fireEvent.press(screen.getByLabelText('More Sourdough toast'));
    await fireEvent.press(screen.getByText('✓ Save meal'));
    await waitFor(() => expect(onSave).toHaveBeenCalled());
    const body = onSave.mock.calls[0]?.[0][0] as MealIn;
    expect(body.carbs_g).toBeNull();
    expect(body.foods).toEqual([
      expect.objectContaining({ food: 'Scrambled eggs', amount: '2 large', kcal: 180 }),
      expect.objectContaining({ food: 'Sourdough toast', amount: '2 slices', kcal: 320 }),
    ]);
    expect(Object.keys(body.foods?.[0] ?? {}).sort()).toEqual(
      ['amount', 'carbs_g', 'fat_g', 'fiber_g', 'food', 'kcal', 'protein_g'].sort(),
    );
  });

  it('changed words turn Save into Update estimate, which prices the new words and drops food edits', async () => {
    const estimate = jest
      .fn<Promise<MealEstimated[]>, [EstimateItem[]]>()
      .mockResolvedValueOnce([answer(FOODS)])
      .mockResolvedValueOnce([answer([food('Oatmeal', '1 cup', 150, 5, 27)])]);
    await open([draft()], estimate);
    await screen.findByText('Meal total');
    await fireEvent.press(screen.getByLabelText('Remove Butter'));
    await fireEvent.changeText(screen.getByLabelText('What you ate'), 'Oatmeal');
    expect(screen.queryByText('✓ Save meal')).toBeNull();
    await fireEvent.press(screen.getByText('Update estimate'));
    await screen.findByText('Oatmeal');
    expect(estimate.mock.calls[1]?.[0]).toEqual([{ description: 'Oatmeal' }]);
    expect(screen.getByText('Your food changes were replaced by the new estimate.')).toBeTruthy();
    expect(screen.getByText('✓ Save meal')).toBeTruthy();
  });

  it('a typed amount turns Save into Update estimate, which prices the edited foods', async () => {
    const estimate = jest
      .fn<Promise<MealEstimated[]>, [EstimateItem[]]>()
      .mockResolvedValueOnce([answer(FOODS)])
      .mockResolvedValueOnce([answer(FOODS)]);
    await open([draft({ carbs: '40' })], estimate);
    await screen.findByText('Meal total');
    await fireEvent.changeText(screen.getByLabelText('Amount of Butter'), 'a handful');
    expect(screen.getByText('not priced')).toBeTruthy();
    expect(screen.queryByText('✓ Save meal')).toBeNull();
    await fireEvent.press(screen.getByText('Update estimate'));
    await waitFor(() => expect(estimate).toHaveBeenCalledTimes(2));
    expect(estimate.mock.calls[1]?.[0]).toEqual([
      {
        description: 'Eggs and toast',
        carbs_g: 40,
        foods: [
          { food: 'Scrambled eggs', amount: '2 large' },
          { food: 'Sourdough toast', amount: '1 slice' },
          { food: 'Butter', amount: 'a handful' },
        ],
      },
    ]);
    expect(await screen.findByText('✓ Save meal')).toBeTruthy();
  });

  it('when the estimate fails, the check says why and saves without foods', async () => {
    const onSave = jest.fn(async (_b: MealIn[], saved: () => void) => saved());
    const estimate = async (): Promise<MealEstimated[]> => {
      throw new ApiError('Claude could not estimate this meal now.', 502, 'bad_gateway');
    };
    await open([draft()], estimate, onSave);
    expect(
      await screen.findByText(
        'Claude could not estimate this meal now. It will be estimated after saving.',
      ),
    ).toBeTruthy();
    await fireEvent.press(screen.getByText('✓ Save meal'));
    await waitFor(() => expect(onSave).toHaveBeenCalled());
    expect(onSave.mock.calls[0]?.[0][0]).not.toHaveProperty('foods');
  });

  it('with no key, the check shows the server message alone', async () => {
    const message =
      'Estimating calories needs your own Anthropic API key. Add one on the Profile page, or save it without an estimate.';
    const estimate = async (): Promise<MealEstimated[]> => {
      throw new ApiError(message, 400, 'no_api_key');
    };
    await open([draft()], estimate);
    expect(await screen.findByText(message)).toBeTruthy();
    expect(screen.getByText('✓ Save meal')).toBeTruthy();
  });

  it('counted carbs show in the meal total', async () => {
    await open([draft({ carbs: '40', foods: FOODS })], jest.fn());
    expect(await screen.findByText(/^440 calories, 40 g carbs \(counted\)/)).toBeTruthy();
  });

  it('a meal with no foods back is saved without foods', async () => {
    await open([draft()], async () => [{ foods: [], totals: null }]);
    expect(
      await screen.findByText('No estimate for this meal. It will be estimated after saving.'),
    ).toBeTruthy();
    expect(screen.getByText('✓ Save meal')).toBeTruthy();
  });

  it('two meals, the second refused, keeps the first saved and the second in the check', async () => {
    const onSave = jest.fn(async (bodies: MealIn[], saved: () => void) => {
      saved();
      expect(bodies).toHaveLength(2);
      throw new ApiError('That meal is already logged.', 400, 'duplicate');
    });
    await open(
      [draft(), draft({ description: 'Latte', when: '2026-12-05T10:00' })],
      async (items) => items.map(() => answer(FOODS)),
      onSave,
    );
    await screen.findAllByText('Meal total');
    await fireEvent.press(screen.getByText('✓ Save 2 meals'));
    expect(await screen.findByText('That meal is already logged.')).toBeTruthy();
    expect(screen.queryByDisplayValue('Eggs and toast')).toBeNull();
    expect(screen.getByDisplayValue('Latte')).toBeTruthy();
    expect(screen.getByText('✓ Save meal')).toBeTruthy();
  });

  it('Redo shows Was next to the new total', async () => {
    await open(
      [draft({ was: { kcal: 700, carbs_g: 60, protein_g: 20, fat_g: 10, fiber_g: 3 } })],
      async () => [answer(FOODS)],
    );
    expect(await screen.findByText(/^Was 700 calories, 60 g carbs/)).toBeTruthy();
  });

  it('opens current with no call when foods are given, and stale with none to price', async () => {
    const estimate = jest.fn(async (items: EstimateItem[]) => items.map(() => answer(FOODS)));
    await open([draft({ foods: FOODS })], estimate);
    expect(screen.getByText('✓ Save meal')).toBeTruthy();
    expect(estimate).not.toHaveBeenCalled();
  });

  it('an older meal with no saved foods opens stale with Update estimate and no call', async () => {
    const estimate = jest.fn(async (items: EstimateItem[]) => items.map(() => answer(FOODS)));
    await open([draft({ foods: [], needsEstimate: true })], estimate);
    expect(screen.getByText('Update estimate')).toBeTruthy();
    expect(screen.queryByText('✓ Save meal')).toBeNull();
    expect(estimate).not.toHaveBeenCalled();
    await fireEvent.press(screen.getByText('Update estimate'));
    await screen.findByText('Meal total');
    expect(estimate.mock.calls[0]?.[0]).toEqual([{ description: 'Eggs and toast' }]);
  });

  it('with every food removed, Save is hidden and a line says why', async () => {
    const onSave = jest.fn(async (_b: MealIn[], saved: () => void) => saved());
    await open([draft()], async () => [answer(FOODS)], onSave);
    await screen.findByText('Meal total');
    for (const name of ['Scrambled eggs', 'Sourdough toast', 'Butter'])
      await fireEvent.press(screen.getByLabelText(`Remove ${name}`));
    expect(
      screen.getByText(
        'Every food is removed. Undo one, or change the words and update the estimate.',
      ),
    ).toBeTruthy();
    expect(screen.queryByText('✓ Save meal')).toBeNull();
    expect(onSave).not.toHaveBeenCalled();
    await fireEvent.changeText(screen.getByLabelText('What you ate'), 'Oatmeal');
    expect(screen.getByText('Update estimate')).toBeTruthy();
  });

  it('with every food removed, a carbs change does not unblock Save or Update estimate', async () => {
    await open([draft()], async () => [answer(FOODS)]);
    await screen.findByText('Meal total');
    for (const name of ['Scrambled eggs', 'Sourdough toast', 'Butter'])
      await fireEvent.press(screen.getByLabelText(`Remove ${name}`));
    await fireEvent.changeText(screen.getByLabelText('Carbs in grams (optional)'), '40');
    expect(
      screen.getByText(
        'Every food is removed. Undo one, or change the words and update the estimate.',
      ),
    ).toBeTruthy();
    expect(screen.queryByText('✓ Save meal')).toBeNull();
    expect(screen.queryByText('Update estimate')).toBeNull();
  });

  it('changing only the carbs re-prices the foods and does not claim they were replaced', async () => {
    const estimate = jest
      .fn<Promise<MealEstimated[]>, [EstimateItem[]]>()
      .mockResolvedValueOnce([answer(FOODS)])
      .mockResolvedValueOnce([answer(FOODS)]);
    await open([draft()], estimate);
    await screen.findByText('Meal total');
    await fireEvent.press(screen.getByLabelText('Remove Butter'));
    await fireEvent.changeText(screen.getByLabelText('Carbs in grams (optional)'), '40');
    await fireEvent.press(screen.getByText('Update estimate'));
    await screen.findByText('✓ Save meal');
    expect(estimate.mock.calls[1]?.[0][0]?.foods).toEqual([
      { food: 'Scrambled eggs', amount: '2 large' },
      { food: 'Sourdough toast', amount: '1 slice' },
    ]);
    expect(screen.queryByText('Your food changes were replaced by the new estimate.')).toBeNull();
  });
});
