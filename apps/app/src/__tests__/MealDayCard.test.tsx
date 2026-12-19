import { fireEvent, render, screen, within } from '@testing-library/react-native';
import { SafeAreaProvider } from 'react-native-safe-area-context';

import { createApiClient, unwrap } from '@/api/client';
import type { MealIn } from '@/api/types';
import { AuthProvider } from '@/auth/AuthProvider';
import { Session } from '@/auth/session';
import { memoryBackend, TokenStore } from '@/auth/tokenStore';
import { MealDayCard } from '@/components/meals/MealDayCard';

jest.mock('@react-native-community/datetimepicker', () => {
  const { View } = jest.requireActual('react-native');
  return { __esModule: true, default: (props: object) => <View testID="picker" {...props} /> };
});

const OATMEAL = {
  food: 'Oatmeal',
  amount: '1 cup',
  kcal: 160,
  carbs_g: 27,
  protein_g: 6,
  fat_g: 3,
  fiber_g: 4,
};
const BERRIES = {
  food: 'Berries',
  amount: '1 cup',
  kcal: 70,
  carbs_g: 18,
  protein_g: 1,
  fat_g: 0,
  fiber_g: 6,
};
const BANANA = {
  food: 'Banana',
  amount: '1',
  kcal: 105,
  carbs_g: 27,
  protein_g: 1,
  fat_g: 0,
  fiber_g: 3,
};
const NONE = {
  est_kcal: null,
  est_carbs_g: null,
  est_protein_g: null,
  est_fat_g: null,
  est_fiber_g: null,
  est_foods: [],
};
const GLUCOSE = { pre_mg_dl: null, peak_mg_dl: null, rise_mg_dl: null, minutes_to_peak: null };
const PRICED_MEAL = {
  ...GLUCOSE,
  id: 5,
  logged_here: true,
  ts: '2026-12-10T08:00',
  description: 'Oatmeal with berries',
  food_tags: [],
  carbs_g: null,
  carbs_used_g: 45,
  est_kcal: 230,
  est_carbs_g: 45,
  est_protein_g: 7,
  est_fat_g: 3,
  est_fiber_g: 10,
  est_foods: [OATMEAL, BERRIES],
};
const OLD_MEAL = {
  ...GLUCOSE,
  ...NONE,
  id: 6,
  logged_here: true,
  ts: '2026-12-10T12:30',
  description: 'Lentil soup',
  food_tags: [],
  carbs_g: 30,
  carbs_used_g: 30,
};
const IMPORTED = { ...PRICED_MEAL, id: 7, logged_here: false, description: 'Toast' };
const TOTAL = {
  day: '2026-12-10',
  meals: 3,
  without_estimate: 1,
  kcal: 500,
  carbs_g: 100,
  protein_g: 10,
  fat_g: 10,
  fiber_g: 10,
};

type Call = { method: string; path: string; body: any };

async function renderCard({ priced = [OATMEAL, BERRIES, BANANA], failEstimate = '' } = {}) {
  const calls: Call[] = [];
  const onChange = jest.fn(async (_id: number, _body: MealIn) => ({
    est_kcal: 335 as number | null,
  }));
  const onDelete = jest.fn(async () => null);
  const session = new Session(new TokenStore(memoryBackend()), 'http://test.invalid');
  const fetchFn = jest.fn(async (req: Request) => {
    const url = new URL(req.url);
    const text = await req.clone().text();
    calls.push({ method: req.method, path: url.pathname, body: text ? JSON.parse(text) : null });
    const reply = (payload: unknown, code = 200) =>
      new Response(JSON.stringify(payload), {
        status: code,
        headers: { 'Content-Type': 'application/json' },
      });
    if (url.pathname === '/api/v1/meals/estimate') {
      if (failEstimate) return reply({ error: { code: 'x', message: failEstimate } }, 429);
      const meals = (JSON.parse(text).meals as unknown[]).map(() => ({
        foods: priced,
        totals: { kcal: 335, carbs_g: 72, protein_g: 8, fat_g: 3, fiber_g: 13 },
      }));
      return reply({ meals });
    }
    return reply([PRICED_MEAL, OLD_MEAL, IMPORTED]);
  });
  const api = createApiClient('http://test.invalid', session, fetchFn);
  const estimate = async (items: unknown[]) =>
    (await unwrap(api.POST('/api/v1/meals/estimate', { body: { meals: items as never } }))).meals;
  await render(
    <SafeAreaProvider
      initialMetrics={{
        frame: { x: 0, y: 0, width: 390, height: 844 },
        insets: { top: 0, left: 0, right: 0, bottom: 0 },
      }}
    >
      <AuthProvider session={session} api={api}>
        <MealDayCard
          day="2026-12-10"
          today="2026-12-10"
          total={TOTAL}
          version={0}
          onDay={jest.fn()}
          estimate={estimate}
          onChange={onChange}
          onDelete={onDelete}
        />
      </AuthProvider>
    </SafeAreaProvider>,
  );
  await screen.findByTestId('day-meal-5');
  return { calls, onChange, onDelete };
}

const meal = (id: number) => within(screen.getByTestId(`day-meal-${id}`));
const estimates = (calls: Call[]) => calls.filter((c) => c.path === '/api/v1/meals/estimate');

describe('MealDayCard actions', () => {
  it('meals logged here show Edit, Add to this meal, Redo estimate and Delete, imported ones none', async () => {
    await renderCard();
    for (const id of [5, 6]) {
      for (const label of ['Edit', 'Add to this meal', 'Redo estimate', 'Delete'])
        expect(meal(id).getByText(label)).toBeTruthy();
    }
    expect(meal(7).queryByText('Edit')).toBeNull();
    expect(meal(7).queryByText('Delete')).toBeNull();
    expect(
      meal(7).getByText(/Toast\. From Clarity, not changeable here\. 230 calories/),
    ).toBeTruthy();
  });

  it('Edit opens the check with saved foods and no estimate call', async () => {
    const { calls } = await renderCard();
    await fireEvent.press(meal(5).getByText('Edit'));
    expect(await screen.findByText('Check and save')).toBeTruthy();
    expect(screen.getByLabelText('What you ate').props.value).toBe('Oatmeal with berries');
    expect(screen.getByText('Oatmeal')).toBeTruthy();
    expect(screen.getByText('Berries')).toBeTruthy();
    expect(screen.getByText('✓ Save meal')).toBeTruthy();
    expect(estimates(calls)).toHaveLength(0);
    // Only one meal has something open.
    expect(meal(6).getByText('Edit')).toBeTruthy();
  });

  it('opening one meal closes the one before', async () => {
    await renderCard();
    await fireEvent.press(meal(5).getByText('Edit'));
    await fireEvent.press(meal(6).getByText('Add to this meal'));
    expect(screen.queryByTestId('meal-review')).toBeNull();
    expect(screen.getByText('What else did you have?')).toBeTruthy();
    expect(meal(5).getByText('Edit')).toBeTruthy();
  });

  it('Edit of an older meal with no foods offers Update estimate', async () => {
    const { calls } = await renderCard();
    await fireEvent.press(meal(6).getByText('Edit'));
    expect(await screen.findByText('Update estimate')).toBeTruthy();
    expect(screen.queryByText('✓ Save meal')).toBeNull();
    expect(estimates(calls)).toHaveLength(0);
  });

  it('Add to this meal prices the new words and appends their foods', async () => {
    const { calls, onChange } = await renderCard({ priced: [BANANA] });
    await fireEvent.press(meal(5).getByText('Add to this meal'));
    await fireEvent.changeText(screen.getByLabelText('What else did you have?'), ' a banana ');
    await fireEvent.press(screen.getByText('Read meal'));
    expect(await screen.findByText('Banana')).toBeTruthy();
    expect(estimates(calls)).toHaveLength(1);
    expect(estimates(calls)[0]?.body.meals).toMatchObject([{ description: 'a banana' }]);
    expect(screen.getByText('Oatmeal')).toBeTruthy();
    expect(screen.getByText(/Was 230 calories/)).toBeTruthy();
    await fireEvent.press(screen.getByText('✓ Save meal'));
    expect(await screen.findByText('Meal changed. 335 calories.')).toBeTruthy();
    expect(onChange).toHaveBeenCalledTimes(1);
    const [id, body] = onChange.mock.calls[0] as [number, MealIn];
    expect(id).toBe(5);
    expect(body.description).toBe('Oatmeal with berries, a banana');
    expect(body.foods?.map((f) => f.food)).toEqual(['Oatmeal', 'Berries', 'Banana']);
  });

  it('Add to this meal shows why when the new words cannot be priced, and opens no check', async () => {
    await renderCard({ failEstimate: 'The daily limit is used up.' });
    await fireEvent.press(meal(5).getByText('Add to this meal'));
    await fireEvent.changeText(screen.getByLabelText('What else did you have?'), 'a banana');
    await fireEvent.press(screen.getByText('Read meal'));
    expect(await screen.findByText('The daily limit is used up.')).toBeTruthy();
    expect(screen.queryByTestId('meal-review')).toBeNull();
  });

  it('Add to a meal with no saved foods prices the combined words', async () => {
    const { calls } = await renderCard();
    await fireEvent.press(meal(6).getByText('Add to this meal'));
    await fireEvent.changeText(screen.getByLabelText('What else did you have?'), 'bread');
    await fireEvent.press(screen.getByText('Read meal'));
    expect(await screen.findByText('Banana')).toBeTruthy();
    expect(estimates(calls)).toHaveLength(1);
    expect(estimates(calls)[0]?.body.meals).toMatchObject([
      { description: 'Lentil soup, bread', carbs_g: 30 },
    ]);
    expect(screen.queryByText(/^Was /)).toBeNull();
  });

  it('Redo estimate prices the words and shows Was', async () => {
    const { calls } = await renderCard();
    await fireEvent.press(meal(5).getByText('Redo estimate'));
    expect(await screen.findByText('Banana')).toBeTruthy();
    expect(estimates(calls)[0]?.body.meals).toMatchObject([
      { description: 'Oatmeal with berries' },
    ]);
    expect(screen.getByText(/Was 230 calories/)).toBeTruthy();
  });

  it('Redo estimate of a meal with no total shows no Was line', async () => {
    await renderCard();
    await fireEvent.press(meal(6).getByText('Redo estimate'));
    expect(await screen.findByText('Banana')).toBeTruthy();
    expect(screen.queryByText(/^Was /)).toBeNull();
  });

  it('Delete is handed to the screen, which asks first', async () => {
    const { onDelete } = await renderCard();
    await fireEvent.press(meal(5).getByText('Delete'));
    expect(onDelete).toHaveBeenCalledWith(expect.objectContaining({ id: 5 }));
  });
});
