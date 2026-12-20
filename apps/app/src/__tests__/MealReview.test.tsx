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

  it('there is no carbs box on the check', async () => {
    await open([draft()], async () => [answer(FOODS)]);
    await screen.findByText('Meal total');
    expect(screen.queryByLabelText('Carbs in grams (optional)')).toBeNull();
  });

  const BANANA = food('Banana', '1 medium', 105, 1, 27);
  const MORE = 'Anything else? (optional)';

  it('added words price only the new foods and append them', async () => {
    const estimate = jest
      .fn<Promise<MealEstimated[]>, [EstimateItem[]]>()
      .mockResolvedValueOnce([answer(FOODS)])
      .mockResolvedValueOnce([answer([BANANA])]);
    const onSave = jest.fn(async (_b: MealIn[], saved: () => void) => saved());
    await open([draft()], estimate, onSave);
    await screen.findByText('Meal total');
    await fireEvent.changeText(screen.getByLabelText(MORE), 'and a banana');
    expect(screen.queryByText('✓ Save meal')).toBeNull();
    await fireEvent.press(screen.getByText('Update estimate'));
    await screen.findByText('✓ Save meal');
    expect(estimate.mock.calls[1]?.[0]).toEqual([{ description: 'and a banana' }]);
    expect(estimate).toHaveBeenCalledTimes(2);
    expect(screen.getByLabelText(MORE).props.value).toBe('');
    await fireEvent.press(screen.getByText('✓ Save meal'));
    const body = onSave.mock.calls[0]?.[0][0];
    expect(body?.description).toBe('Eggs and toast, and a banana');
    expect(body?.foods?.map((f) => f.food)).toEqual([
      'Scrambled eggs',
      'Sourdough toast',
      'Butter',
      'Banana',
    ]);
  });

  it('added words keep earlier row changes', async () => {
    const estimate = jest
      .fn<Promise<MealEstimated[]>, [EstimateItem[]]>()
      .mockResolvedValueOnce([answer(FOODS)])
      .mockResolvedValueOnce([answer([BANANA])]);
    const onSave = jest.fn(async (_b: MealIn[], saved: () => void) => saved());
    await open([draft()], estimate, onSave);
    await screen.findByText('Meal total');
    await fireEvent.press(screen.getByLabelText('Remove Butter'));
    await fireEvent.changeText(screen.getByLabelText(MORE), 'and a banana');
    await fireEvent.press(screen.getByText('Update estimate'));
    await fireEvent.press(await screen.findByText('✓ Save meal'));
    expect(onSave.mock.calls[0]?.[0][0]?.foods?.map((f) => f.food)).toEqual([
      'Scrambled eggs',
      'Sourdough toast',
      'Banana',
    ]);
    expect(screen.queryByText('Your food changes were replaced by the new estimate.')).toBeNull();
  });

  it('added words with a typed amount add first, then re-price the foods', async () => {
    const estimate = jest
      .fn<Promise<MealEstimated[]>, [EstimateItem[]]>()
      .mockResolvedValueOnce([answer(FOODS)])
      .mockResolvedValueOnce([answer([BANANA])])
      .mockResolvedValueOnce([
        answer([...FOODS.slice(0, 2), food('Butter', '2 tbsp', 200, 0, 0), BANANA]),
      ]);
    await open([draft()], estimate);
    await screen.findByText('Meal total');
    await fireEvent.changeText(screen.getByLabelText('Amount of Butter'), '2 tbsp');
    await fireEvent.changeText(screen.getByLabelText(MORE), 'and a banana');
    await fireEvent.press(screen.getByText('Update estimate'));
    await screen.findByText('✓ Save meal');
    expect(estimate.mock.calls[1]?.[0]).toEqual([{ description: 'and a banana' }]);
    expect(estimate.mock.calls[2]?.[0][0]?.foods?.map((f) => f.food)).toEqual([
      'Scrambled eggs',
      'Sourdough toast',
      'Butter',
      'Banana',
    ]);
    expect(screen.queryByText('Your food changes were replaced by the new estimate.')).toBeNull();
  });

  it('added words unblock a meal with every food removed', async () => {
    await open([draft()], async () => [answer(FOODS)]);
    await screen.findByText('Meal total');
    for (const name of ['Scrambled eggs', 'Sourdough toast', 'Butter'])
      await fireEvent.press(screen.getByLabelText(`Remove ${name}`));
    expect(screen.queryByText('Update estimate')).toBeNull();
    await fireEvent.changeText(screen.getByLabelText(MORE), 'and a banana');
    expect(screen.getByText('Update estimate')).toBeTruthy();
  });

  it('added words with changed description price the whole meal once', async () => {
    const estimate = jest
      .fn<Promise<MealEstimated[]>, [EstimateItem[]]>()
      .mockResolvedValueOnce([answer(FOODS)])
      .mockResolvedValueOnce([answer([...FOODS, BANANA])]);
    await open([draft()], estimate);
    await screen.findByText('Meal total');
    await fireEvent.changeText(screen.getByLabelText('What you ate'), 'Eggs, toast and jam');
    await fireEvent.changeText(screen.getByLabelText(MORE), 'and a banana');
    await fireEvent.press(screen.getByText('Update estimate'));
    await screen.findByText('✓ Save meal');
    expect(estimate.mock.calls[1]?.[0]).toEqual([
      { description: 'Eggs, toast and jam, and a banana' },
    ]);
    expect(estimate).toHaveBeenCalledTimes(2);
  });

  it('two meals, only the one with added words is priced again', async () => {
    const estimate = jest
      .fn<Promise<MealEstimated[]>, [EstimateItem[]]>()
      .mockResolvedValueOnce([answer(FOODS), answer([food('Soup', '1 bowl', 200, 8, 20)])])
      .mockResolvedValueOnce([answer([BANANA])]);
    await open([draft(), draft({ description: 'Soup', when: '2026-12-05T12:00' })], estimate);
    await screen.findAllByText('Meal total');
    await fireEvent.changeText(screen.getAllByLabelText(MORE)[0]!, 'and a banana');
    await fireEvent.press(screen.getByText('Update estimate'));
    await screen.findByText('✓ Save 2 meals');
    expect(estimate).toHaveBeenCalledTimes(2);
    expect(estimate.mock.calls[1]?.[0]).toEqual([{ description: 'and a banana' }]);
  });

  it('when the added foods cannot be estimated, the box keeps its words', async () => {
    const estimate = jest
      .fn<Promise<MealEstimated[]>, [EstimateItem[]]>()
      .mockResolvedValueOnce([answer(FOODS)])
      .mockRejectedValueOnce(new ApiError('Claude could not estimate now.', 502, 'bad_gateway'));
    await open([draft()], estimate);
    await screen.findByText('Meal total');
    await fireEvent.changeText(screen.getByLabelText(MORE), 'and a banana');
    await fireEvent.press(screen.getByText('Update estimate'));
    await screen.findByText(
      'Those foods could not be estimated. Try again, or clear the box to save without them.',
    );
    expect(screen.getByLabelText(MORE).props.value).toBe('and a banana');
    expect(screen.queryByText('✓ Save meal')).toBeNull();
  });

  it('added words after a failed estimate price the whole meal', async () => {
    const estimate = jest
      .fn<Promise<MealEstimated[]>, [EstimateItem[]]>()
      .mockRejectedValueOnce(new ApiError('Claude could not estimate now.', 502, 'bad_gateway'))
      .mockResolvedValueOnce([answer([...FOODS, BANANA])]);
    const onSave = jest.fn(async (_b: MealIn[], saved: () => void) => saved());
    await open([draft()], estimate, onSave);
    await screen.findByText(/Claude could not estimate now/);
    await fireEvent.changeText(screen.getByLabelText(MORE), 'and a banana');
    await fireEvent.press(screen.getByText('Update estimate'));
    await fireEvent.press(await screen.findByText('✓ Save meal'));
    expect(estimate.mock.calls[1]?.[0]).toEqual([{ description: 'Eggs and toast, and a banana' }]);
    expect(onSave.mock.calls[0]?.[0][0]?.foods).toHaveLength(4);
  });

  it('words typed while the added foods are priced stay to be estimated', async () => {
    let finish: (v: MealEstimated[]) => void = () => undefined;
    const estimate = jest
      .fn<Promise<MealEstimated[]>, [EstimateItem[]]>()
      .mockResolvedValueOnce([answer(FOODS)])
      .mockImplementationOnce(() => new Promise((done) => (finish = done)));
    await open([draft()], estimate);
    await screen.findByText('Meal total');
    await fireEvent.changeText(screen.getByLabelText(MORE), 'and a banana');
    await fireEvent.press(screen.getByText('Update estimate'));
    await fireEvent.changeText(screen.getByLabelText('What you ate'), 'Eggs and a steak');
    await fireEvent.changeText(screen.getByLabelText(MORE), 'and jam');
    finish([answer([BANANA])]);
    await screen.findByText('Update estimate');
    expect(screen.queryByText('✓ Save meal')).toBeNull();
    expect(screen.getByLabelText('What you ate').props.value).toBe('Eggs and a steak');
    expect(screen.getByLabelText(MORE).props.value).toBe('and jam');
  });

  it('counted carbs from a sentence are still saved', async () => {
    const onSave = jest.fn(async (_b: MealIn[], saved: () => void) => saved());
    await open([draft({ carbs: '40' })], async () => [answer(FOODS)], onSave);
    await fireEvent.press(await screen.findByText('✓ Save meal'));
    expect(onSave.mock.calls[0]?.[0][0]?.carbs_g).toBe(40);
  });
});
