import { fireEvent, render, screen, waitFor, within } from '@testing-library/react-native';
import { AccessibilityInfo, StyleSheet } from 'react-native';
import { SafeAreaProvider } from 'react-native-safe-area-context';

import { createApiClient } from '@/api/client';
import type { MealIn } from '@/api/types';
import { AuthProvider } from '@/auth/AuthProvider';
import { Session } from '@/auth/session';
import { memoryBackend, TokenStore } from '@/auth/tokenStore';
import { confirmAction } from '@/lib/confirm';
import { dateFromLocalIso, localNowIso } from '@/lib/format';
import { namesATime, sameTime } from '@/lib/mealText';
import { shiftDay } from '@/lib/nutrition';
import MealsScreen from '@/screens/MealsScreen';

jest.mock('@/lib/confirm', () => ({ confirmAction: jest.fn(async () => true) }));

jest.mock('@react-native-community/datetimepicker', () => {
  const { View } = jest.requireActual('react-native');
  return { __esModule: true, default: (props: object) => <View testID="picker" {...props} /> };
});

const NO_ESTIMATE = {
  est_kcal: null,
  est_carbs_g: null,
  est_protein_g: null,
  est_fat_g: null,
  est_fiber_g: null,
  est_foods: [],
};
const FOODS = [
  { food: 'Oatmeal', amount: '1 cup', kcal: 160, carbs_g: 27, protein_g: 6, fat_g: 3, fiber_g: 4 },
  { food: 'Berries', amount: '1 cup', kcal: 70, carbs_g: 18, protein_g: 1, fat_g: 0, fiber_g: 6 },
];
const NO_GLUCOSE = { pre_mg_dl: null, peak_mg_dl: null, rise_mg_dl: null, minutes_to_peak: null };
const IMPORTED = {
  id: 1,
  logged_here: false,
  ts: '2026-12-09T08:00',
  description: 'Oatmeal with berries',
  food_tags: ['oatmeal'],
  carbs_g: 45,
  est_kcal: 230,
  est_carbs_g: 45,
  est_protein_g: 7,
  est_fat_g: 3,
  est_fiber_g: 10,
  est_foods: FOODS,
  carbs_used_g: 45,
  pre_mg_dl: 95,
  peak_mg_dl: 133,
  rise_mg_dl: 38,
  minutes_to_peak: 45,
};
const LOGGED = {
  ...NO_GLUCOSE,
  ...NO_ESTIMATE,
  id: 2,
  logged_here: true,
  ts: '2026-12-10T12:30',
  description: 'Lentil soup',
  food_tags: [],
  carbs_g: 30,
};

const TODAY = localNowIso().slice(0, 10);
const YESTERDAY = shiftDay(TODAY, -1);
const total = (day: string, kcal: number, without_estimate = 0) => ({
  day,
  meals: 2,
  without_estimate,
  kcal,
  carbs_g: 110.4,
  protein_g: 60,
  fat_g: 40,
  fiber_g: 12,
});

type Call = { method: string; path: string; query: string; body: unknown };

type Options = {
  dayLogged?: boolean;
  read?: unknown;
  readFails?: string;
  refuseMeal?: string;
  saved?: SavedList;
};

type SavedList = { group_now: string; meals: SavedEntry[]; hidden: SavedEntry[] };
type SavedEntry = {
  key: string;
  meal_id: number;
  description: string;
  foods: typeof FOODS;
  kcal: number | null;
  count: number;
  last_logged: string;
  group: string;
};
const entry = (n: number, description: string, group: string, count: number): SavedEntry => ({
  key: String(n).repeat(64).slice(0, 64),
  meal_id: 40 + n,
  description,
  foods: FOODS,
  kcal: 230,
  count,
  last_logged: '2026-12-22T07:30',
  group,
});
const BOWL = entry(1, 'Yogurt bowl and cortado', 'breakfast', 21);
const OATS = entry(2, 'Oatmeal with berries', 'breakfast', 1);
const SOUP = entry(3, 'Lentil soup', 'lunch', 4);
const SAVED: SavedList = { group_now: 'breakfast', meals: [BOWL, OATS, SOUP], hidden: [] };

const READ_EGGS = {
  description: 'Eggs',
  when: `${TODAY}T08:00`,
  time_sure: true,
  day_said: false,
  carbs_g: null,
};
const PRICED = {
  foods: FOODS,
  totals: { kcal: 230, carbs_g: 45, protein_g: 7, fat_g: 3, fiber_g: 10 },
};

async function renderMeals(
  refuse?: string,
  { dayLogged, read, readFails, refuseMeal, saved = SAVED }: Options = {},
) {
  const calls: Call[] = [];
  const session = new Session(new TokenStore(memoryBackend()), 'http://test.invalid');
  const fetchFn = jest.fn(async (req: Request) => {
    const url = new URL(req.url);
    const text = await req.clone().text();
    calls.push({
      method: req.method,
      path: url.pathname,
      query: url.search,
      body: text ? JSON.parse(text) : null,
    });
    const reply = (payload: unknown, code = 200) =>
      new Response(JSON.stringify(payload), {
        status: code,
        headers: { 'Content-Type': 'application/json' },
      });
    if (url.pathname === '/api/v1/meals/saved') return reply(saved);
    if (url.pathname === '/api/v1/meals/saved/hide') {
      const key = JSON.parse(text).key as string;
      const gone = saved.meals.filter((m) => m.key === key);
      saved = { ...saved, meals: saved.meals.filter((m) => m.key !== key), hidden: gone };
      return reply(saved);
    }
    if (url.pathname === '/api/v1/meals/saved/unhide') {
      saved = { ...saved, meals: [...saved.hidden, ...saved.meals], hidden: [] };
      return reply(saved);
    }
    if (url.pathname === '/api/v1/meals/days')
      return reply([total(YESTERDAY, 1650, 1), total(TODAY, 1240)]);
    if (url.pathname === '/api/v1/meals/estimate')
      return reply({ meals: (JSON.parse(text).meals as unknown[]).map(() => PRICED) });
    if (url.pathname === '/api/v1/meals/read-text')
      return readFails
        ? reply({ error: { code: 'read_failed', message: readFails } }, 502)
        : reply({ meals: read });
    const sent = text ? JSON.parse(text) : {};
    if (refuseMeal && sent.description === refuseMeal)
      return reply({ error: { code: 'invalid', message: 'Refused.' } }, 400);
    if (url.pathname === '/api/v1/charts/meals') return reply({ specs: [] });
    if (req.method !== 'GET' && refuse)
      return reply({ error: { code: 'invalid', message: refuse } }, 400);
    if (url.pathname === '/api/v1/meals' && req.method === 'POST')
      return reply({
        logged: true,
        duplicate: false,
        message: 'Meal logged for Dec 10 12:30.',
        meal: LOGGED,
        day: total(TODAY, 1240),
      });
    if (url.pathname === '/api/v1/meals' && url.searchParams.get('start'))
      return reply([
        dayLogged
          ? { ...LOGGED, id: 3, description: 'Soup of the day' }
          : { ...IMPORTED, description: 'Oatmeal of the day' },
      ]);
    if (url.pathname === '/api/v1/meals') return reply([IMPORTED, LOGGED]);
    if (url.pathname === '/api/v1/meals/2' && req.method === 'PATCH') return reply(LOGGED);
    if (url.pathname === '/api/v1/meals/2' && req.method === 'DELETE')
      return reply({ message: 'Meal deleted.' });
    return reply({});
  });
  await render(
    <SafeAreaProvider
      initialMetrics={{
        frame: { x: 0, y: 0, width: 390, height: 844 },
        insets: { top: 0, left: 0, right: 0, bottom: 0 },
      }}
    >
      <AuthProvider
        session={session}
        api={createApiClient('http://test.invalid', session, fetchFn)}
      >
        <MealsScreen />
      </AuthProvider>
    </SafeAreaProvider>,
  );
  await screen.findByText('Lentil soup');
  return calls;
}

// The phone is abroad. New meals say so, and changes keep the time as the list shows it.
jest.mock('@/lib/phoneZone', () => ({ phoneTimeZone: () => 'Asia/Tokyo' }));

describe('saved meals in the meal form', () => {
  it('opens on the meal time it is now, with the others a tap away', async () => {
    await renderMeals();
    await fireEvent.press(screen.getByText('Log a meal'));
    const list = await screen.findByTestId('saved-meals');
    expect(within(list).getByText('Your breakfasts')).toBeTruthy();
    expect(within(list).getByText('Yogurt bowl and cortado · 21×')).toBeTruthy();
    expect(within(list).getByText('Oatmeal with berries')).toBeTruthy();
    expect(within(list).queryByText(/Lentil soup/)).toBeNull();
    await fireEvent.press(within(list).getByText('Show lunches, snacks, dinners'));
    expect(within(list).getByText('Your lunches')).toBeTruthy();
    expect(within(list).getByText('Lentil soup · 4×')).toBeTruthy();
  });

  it('a saved meal opens the check already priced, and saving sends from_meal', async () => {
    const calls = await renderMeals();
    await fireEvent.press(screen.getByText('Log a meal'));
    await fireEvent.press(await screen.findByText('Yogurt bowl and cortado · 21×'));
    await fireEvent.press(await screen.findByText('✓ Save meal'));
    await screen.findByText('Meal logged for Dec 10 12:30.');
    expect(calls.some((c) => c.path === '/api/v1/meals/estimate')).toBe(false);
    const post = calls.find((c) => c.method === 'POST' && c.path === '/api/v1/meals');
    expect(post?.body).toMatchObject({
      description: 'Yogurt bowl and cortado',
      from_meal: 41,
      foods: FOODS,
      timezone: 'Asia/Tokyo',
    });
    expect((post?.body as { when: string }).when).toMatch(/^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}$/);
  });

  it("Don't suggest hides a meal, and Suggest again brings it back", async () => {
    const calls = await renderMeals();
    await fireEvent.press(screen.getByText('Log a meal'));
    const list = await screen.findByTestId('saved-meals');
    await fireEvent.press(within(list).getByLabelText("Don't suggest Yogurt bowl and cortado"));
    await waitFor(() =>
      expect(within(list).queryByText('Yogurt bowl and cortado · 21×')).toBeNull(),
    );
    expect(calls.find((c) => c.path === '/api/v1/meals/saved/hide')?.body).toEqual({
      key: BOWL.key,
    });
    await fireEvent.press(within(list).getByText('Hidden meals'));
    await fireEvent.press(within(list).getByLabelText('Suggest again Yogurt bowl and cortado'));
    expect(await within(list).findByText('Yogurt bowl and cortado · 21×')).toBeTruthy();
  });

  it('shows no list when nothing was logged before', async () => {
    await renderMeals(undefined, { saved: { group_now: 'lunch', meals: [], hidden: [] } });
    await fireEvent.press(screen.getByText('Log a meal'));
    await screen.findByTestId('meal-form');
    expect(screen.queryByTestId('saved-meals')).toBeNull();
  });
});

describe('MealsScreen', () => {
  it('lists every meal, newest first, and only offers changes to those logged here', async () => {
    const calls = await renderMeals();
    expect(calls.find((c) => c.path === '/api/v1/meals')?.query).toContain('without_glucose=true');
    expect(screen.getAllByTestId(/^meal-\d/).map((c) => c.props.testID)).toEqual([
      'meal-2',
      'meal-1',
    ]);
    expect(within(screen.getByTestId('meal-2')).getByText(/No glucose readings/)).toBeTruthy();
    expect(within(screen.getByTestId('meal-1')).getByText(/rise 38 mg\/dL/)).toBeTruthy();
    expect(within(screen.getByTestId('meal-2')).getByText('Change')).toBeTruthy();
    expect(within(screen.getByTestId('meal-1')).queryByText('Change')).toBeNull();
    expect(within(screen.getByTestId('meal-1')).queryByText('Delete')).toBeNull();
  });

  it('logs a meal, then shows the message and loads the list again', async () => {
    const calls = await renderMeals();
    await fireEvent.press(screen.getByText('Log a meal'));
    await fireEvent.changeText(screen.getByLabelText('What you ate'), '  Lentil soup ');
    expect(screen.queryByLabelText('Carbs in grams (optional)')).toBeNull();
    const before = calls.filter((c) => c.method === 'GET' && c.path === '/api/v1/meals').length;
    await fireEvent.press(screen.getByText('Read meal'));
    await fireEvent.press(await screen.findByText('✓ Save meal'));
    expect(await screen.findByText('Meal logged for Dec 10 12:30.')).toBeTruthy();
    const post = calls.find((c) => c.method === 'POST' && c.path === '/api/v1/meals');
    expect(post).toMatchObject({
      body: { description: 'Lentil soup', carbs_g: null, timezone: 'Asia/Tokyo' },
    });
    expect((post?.body as { when: string }).when).toMatch(/^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}$/);
    expect(screen.queryByTestId('meal-form')).toBeNull();
    await waitFor(() =>
      expect(
        calls.filter((c) => c.method === 'GET' && c.path === '/api/v1/meals').length,
      ).toBeGreaterThan(before),
    );
  });

  it('checks the form, and keeps it open with the reason when the server refuses', async () => {
    const calls = await renderMeals('That time is in the future.');
    await fireEvent.press(screen.getByText('Log a meal'));
    await fireEvent.press(screen.getByText('Read meal'));
    expect(await screen.findByText('Describe the meal in a few words.')).toBeTruthy();
    await fireEvent.changeText(screen.getByLabelText('What you ate'), 'Soup');
    expect(calls.some((c) => c.method === 'POST')).toBe(false);
    await fireEvent.press(screen.getByText('Read meal'));
    await fireEvent.press(await screen.findByText('✓ Save meal'));
    expect(await screen.findByText('That time is in the future.')).toBeTruthy();
    expect(screen.getByLabelText('What you ate').props.value).toBe('Soup');
  });

  it('changes a meal logged here in the check, from the list', async () => {
    const calls = await renderMeals();
    await fireEvent.press(screen.getByText('Change'));
    expect(screen.getByText('Check and save')).toBeTruthy();
    expect(screen.getByLabelText('What you ate').props.value).toBe('Lentil soup');
    await fireEvent.changeText(screen.getByLabelText('What you ate'), 'Tomato soup');
    await fireEvent.press(screen.getByText('Update estimate'));
    await fireEvent.press(await screen.findByText('✓ Save meal'));
    expect(await screen.findByText('Meal changed.')).toBeTruthy();
    const patch = calls.find((c) => c.method === 'PATCH');
    expect(patch).toMatchObject({
      path: '/api/v1/meals/2',
      body: { description: 'Tomato soup', when: '2026-12-10T12:30', carbs_g: 30, timezone: null },
    });
    expect((patch?.body as { foods: unknown[] }).foods).toHaveLength(2);
  });

  it("opening Edit on the day card closes the list's check", async () => {
    await renderMeals(undefined, { dayLogged: true });
    await fireEvent.press(within(screen.getByTestId('meal-2')).getByText('Change'));
    expect(screen.getAllByTestId('meal-review')).toHaveLength(1);
    await fireEvent.press(await within(await screen.findByTestId('day-meal-3')).findByText('Edit'));
    expect(within(screen.getByTestId('meal-2')).queryByTestId('meal-review')).toBeNull();
    expect(screen.getAllByTestId('meal-review')).toHaveLength(1);
    expect(within(screen.getByTestId('meal-2')).getByText('Change')).toBeTruthy();
  });

  it('a meal with no time words is checked before saving', async () => {
    const calls = await renderMeals();
    await fireEvent.press(screen.getByText('Log a meal'));
    await fireEvent.changeText(screen.getByLabelText('What you ate'), 'chicken salad');
    await fireEvent.press(screen.getByText('Read meal'));
    expect(await screen.findByText('Step 2 of 2: check and save')).toBeTruthy();
    expect(screen.queryByText(/This time is a guess/)).toBeNull();
    expect(calls.some((c) => c.path === '/api/v1/meals/read-text')).toBe(false);
    expect(calls.some((c) => c.method === 'POST' && c.path === '/api/v1/meals')).toBe(false);
    await fireEvent.press(screen.getByText('✓ Save meal'));
    await screen.findByText('Meal logged for Dec 10 12:30.');
    const post = calls.find((c) => c.method === 'POST' && c.path === '/api/v1/meals');
    expect(post?.body).toMatchObject({
      description: 'chicken salad',
      timezone: 'Asia/Tokyo',
      foods: [{ food: 'Oatmeal' }, { food: 'Berries' }],
    });
  });

  it('words with a time are read, then priced', async () => {
    const calls = await renderMeals(undefined, { read: [{ ...READ_EGGS }] });
    await fireEvent.press(screen.getByText('Log a meal'));
    await fireEvent.changeText(screen.getByLabelText('What you ate'), 'eggs at 8');
    await fireEvent.press(screen.getByText('Read meal'));
    await screen.findByText('✓ Save meal');
    const order = calls.map((c) => c.path).filter((p) => /read-text|estimate/.test(p));
    expect(order).toEqual(['/api/v1/meals/read-text', '/api/v1/meals/estimate']);
  });

  it('deletes a meal only after it is confirmed', async () => {
    const calls = await renderMeals();
    jest.mocked(confirmAction).mockResolvedValueOnce(false);
    await fireEvent.press(screen.getByText('Delete'));
    expect(calls.some((c) => c.method === 'DELETE')).toBe(false);
    await fireEvent.press(screen.getByText('Delete'));
    expect(await screen.findByText('Meal deleted.')).toBeTruthy();
    expect(calls.find((c) => c.method === 'DELETE')?.path).toBe('/api/v1/meals/2');
  });
});

describe('calories and nutrients', () => {
  it('shows the estimate of a meal, and each food when asked', async () => {
    await renderMeals();
    const card = within(screen.getByTestId('meal-1'));
    expect(
      card.getByText('Estimate: 230 calories, 45 g carbs, 7 g protein, 3 g fat, 10 g fiber'),
    ).toBeTruthy();
    expect(card.queryByText(/Berries, 1 cup/)).toBeNull();
    await fireEvent.press(card.getByText('Show each food'));
    expect(
      card.getByText('Berries, 1 cup: 70 calories, 18 g carbs, 1 g protein, 0 g fat, 6 g fiber'),
    ).toBeTruthy();
    expect(within(screen.getByTestId('meal-2')).queryByText(/Estimate/)).toBeNull();
  });

  it('adds up today, and looks back at earlier days', async () => {
    const calls = await renderMeals();
    const card = within(await screen.findByTestId('meal-day'));
    expect(card.getByText('Today')).toBeTruthy();
    expect(card.getByLabelText('Calories, 1240')).toBeTruthy();
    expect(card.getByLabelText('Carbs, 110 g')).toBeTruthy();
    expect(card.getByLabelText('Fiber, 12 g')).toBeTruthy();
    expect(
      await card.findByText(
        /Oatmeal of the day\. From Clarity, not changeable here\. 230 calories/,
      ),
    ).toBeTruthy();
    await fireEvent.press(card.getByText('Previous day'));
    expect(await card.findByLabelText('Calories, 1650')).toBeTruthy();
    expect(card.getByText(/1 meal has no estimate yet, so the totals are low/)).toBeTruthy();
    expect(calls.some((c) => c.query.includes(`start=${YESTERDAY}&end=${YESTERDAY}`))).toBe(true);
    await fireEvent.press(card.getByText('Previous day'));
    expect(await card.findByText('No meals logged this day.')).toBeTruthy();
    await fireEvent.press(card.getAllByText('Today')[0]!);
    expect(await card.findByLabelText('Calories, 1240')).toBeTruthy();
  });
});

describe('saying several meals at once', () => {
  const TEXT = 'eggs and toast at 8, then a latte at 10';
  const EGGS = {
    description: 'Eggs and toast',
    when: `${TODAY}T08:00`,
    time_sure: true,
    day_said: false,
    carbs_g: null,
  };
  const LATTE = {
    description: 'Latte',
    when: `${TODAY}T10:00`,
    time_sure: false,
    day_said: false,
    carbs_g: 15,
  };

  async function say(text: string) {
    await fireEvent.press(screen.getByText('Log a meal'));
    await fireEvent.changeText(screen.getByLabelText('What you ate'), text);
    await fireEvent.press(screen.getByText('Read meal'));
  }
  /** Picks a time the way the phone's picker reports it. */
  async function setWhen(iso: string) {
    await fireEvent(screen.getByTestId('picker'), 'valueChange', {}, dateFromLocalIso(iso));
  }
  const saved = (calls: Call[]) =>
    calls.filter((c) => c.method === 'POST' && c.path === '/api/v1/meals').map((c) => c.body);

  it('shows what was understood, and saves only after it is checked', async () => {
    const calls = await renderMeals(undefined, { read: [EGGS, LATTE] });
    await say(TEXT);
    const review = within(await screen.findByTestId('meal-review'));
    expect(calls.find((c) => c.path === '/api/v1/meals/read-text')?.body).toEqual({
      text: TEXT,
      timezone: 'Asia/Tokyo',
    });
    expect(saved(calls)).toEqual([]);
    expect(review.getAllByText(/This time is a guess/)).toHaveLength(1);
    await fireEvent.press(review.getByText('✓ Save 2 meals'));
    expect(await screen.findByText(/^2 meals logged\./)).toBeTruthy();
    expect(saved(calls)).toEqual([
      {
        description: 'Eggs and toast',
        when: EGGS.when,
        carbs_g: null,
        foods: FOODS,
        more_to_come: true,
        from_meal: null,
        timezone: 'Asia/Tokyo',
      },
      {
        description: 'Latte',
        when: LATTE.when,
        carbs_g: 15,
        foods: FOODS,
        more_to_come: false,
        from_meal: null,
        timezone: 'Asia/Tokyo',
      },
    ]);
    expect(screen.queryByTestId('meal-review')).toBeNull();
  });

  it('shows the review as step 2, announced, with a green save button', async () => {
    const announce = jest.spyOn(AccessibilityInfo, 'announceForAccessibility');
    await renderMeals(undefined, { read: [EGGS, LATTE] });
    await say(TEXT);
    const title = await screen.findByText('Step 2 of 2: check and save');
    expect(title.props.accessibilityRole).toBe('header');
    expect(title.props.accessibilityLiveRegion).toBe('polite');
    expect(title.props['aria-live']).toBe('polite');
    await waitFor(() => expect(announce).toHaveBeenCalledWith('Step 2 of 2: check and save'));
    announce.mockRestore();
    const save = screen.getByRole('button', { name: '✓ Save 2 meals' });
    expect(StyleSheet.flatten(save.props.style)).toMatchObject({ backgroundColor: '#0aac23' });
    await fireEvent.press(screen.getAllByText('Remove this meal')[1]!);
    expect(screen.getByRole('button', { name: '✓ Save meal' })).toBeTruthy();
  });

  it('shows the step title again after Back and a second read', async () => {
    await renderMeals(undefined, { read: [EGGS, LATTE] });
    await say(TEXT);
    await screen.findByText('Step 2 of 2: check and save');
    await fireEvent.press(screen.getByText('Back'));
    expect(screen.queryByText('Step 2 of 2: check and save')).toBeNull();
    await fireEvent.press(screen.getByText('Read meal'));
    expect(await screen.findByText('Step 2 of 2: check and save')).toBeTruthy();
  });

  it('does not save a meal twice after one of them is refused', async () => {
    const calls = await renderMeals(undefined, { read: [EGGS, LATTE], refuseMeal: 'Latte' });
    await say(TEXT);
    await fireEvent.press(await screen.findByText('✓ Save 2 meals'));
    expect(await screen.findByText('Refused.')).toBeTruthy();
    expect(screen.getAllByLabelText('What you ate').map((f) => f.props.value)).toEqual(['Latte']);
    await fireEvent.press(screen.getByText('✓ Save meal'));
    await waitFor(() => expect(saved(calls)).toHaveLength(3));
    expect(saved(calls).filter((b) => (b as MealIn).description === 'Eggs and toast')).toHaveLength(
      1,
    );
  });

  it('asks for different times when two meals have the same one', async () => {
    const calls = await renderMeals(undefined, { read: [EGGS, { ...LATTE, when: EGGS.when }] });
    await say(TEXT);
    await fireEvent.press(await screen.findByText('✓ Save 2 meals'));
    expect(await screen.findByText(/have the same time/)).toBeTruthy();
    expect(saved(calls)).toEqual([]);
    await fireEvent.press(screen.getAllByText('Remove this meal')[1]!);
    await fireEvent.press(screen.getByText('✓ Save meal'));
    await waitFor(() => expect(saved(calls)).toHaveLength(1));
  });

  it('can still be checked as typed when the text cannot be read', async () => {
    const calls = await renderMeals(undefined, { readFails: 'Claude is away.' });
    await say(TEXT);
    expect(await screen.findByText(/Claude is away\. To save it as one meal/)).toBeTruthy();
    await fireEvent.press(screen.getByText('Read meal'));
    expect(await screen.findByText('Step 2 of 2: check and save')).toBeTruthy();
    expect(saved(calls)).toEqual([]);
    expect(calls.filter((c) => c.path === '/api/v1/meals/read-text')).toHaveLength(1);
    await fireEvent.press(screen.getByText('✓ Save meal'));
    await waitFor(() => expect(saved(calls)).toHaveLength(1));
    expect(saved(calls)[0]).toMatchObject({ description: TEXT, foods: expect.any(Array) });
  });

  it('reads the sentence even when the time was set by hand', async () => {
    const calls = await renderMeals(undefined, {
      read: [{ ...EGGS, when: `${YESTERDAY}T09:00`, day_said: true }],
    });
    await fireEvent.press(screen.getByText('Log a meal'));
    await fireEvent.changeText(
      screen.getByLabelText('What you ate'),
      'eggs and toast at 9 am, December 16th',
    );
    await setWhen(`${TODAY}T09:09`);
    await fireEvent.press(screen.getByText('Read meal'));
    await fireEvent.press(await screen.findByText('✓ Save meal'));
    await waitFor(() => expect(saved(calls)).toHaveLength(1));
    expect(saved(calls)[0]).toMatchObject({
      description: 'Eggs and toast',
      when: `${YESTERDAY}T09:00`,
    });
  });

  it('keeps the time set by hand when the sentence gives none or only a guess', async () => {
    const calls = await renderMeals(undefined, { read: [{ ...EGGS, time_sure: false }] });
    await fireEvent.press(screen.getByText('Log a meal'));
    await fireEvent.changeText(screen.getByLabelText('What you ate'), 'eggs for breakfast');
    await setWhen(`${TODAY}T07:20`);
    await fireEvent.press(screen.getByText('Read meal'));
    await fireEvent.press(await screen.findByText('✓ Save meal'));
    await waitFor(() => expect(saved(calls)).toHaveLength(1));
    expect(saved(calls)[0]).toMatchObject({ when: `${TODAY}T07:20` });
  });

  it('keeps the date set by hand when the sentence names only a time', async () => {
    const calls = await renderMeals(undefined, { read: [EGGS, LATTE] });
    await fireEvent.press(screen.getByText('Log a meal'));
    await fireEvent.changeText(screen.getByLabelText('What you ate'), TEXT);
    await setWhen(`${YESTERDAY}T13:00`);
    await fireEvent.press(screen.getByText('Read meal'));
    await fireEvent.press(await screen.findByText('✓ Save 2 meals'));
    await waitFor(() => expect(saved(calls)).toHaveLength(2));
    expect(saved(calls).map((b) => (b as MealIn).when)).toEqual([
      `${YESTERDAY}T08:00`,
      `${YESTERDAY}T10:00`,
    ]);
  });

  it('always says Read meal, with or without a time in the words', async () => {
    await renderMeals(undefined, { read: [EGGS] });
    await fireEvent.press(screen.getByText('Log a meal'));
    await fireEvent.changeText(screen.getByLabelText('What you ate'), 'eggs at 8');
    expect(screen.getByText('Read meal')).toBeTruthy();
    await fireEvent.changeText(screen.getByLabelText('What you ate'), 'eggs');
    expect(screen.getByText('Read meal')).toBeTruthy();
    expect(screen.queryByText('Log meal')).toBeNull();
  });

  it('checks a lone meal with no time in the form time, without a save first', async () => {
    const calls = await renderMeals(undefined, {
      read: [{ ...EGGS, description: 'Leftover lunch', when: null }],
    });
    await say('leftover lunch');
    expect(await screen.findByTestId('meal-review')).toBeTruthy();
    expect(saved(calls)).toEqual([]);
    await fireEvent.press(screen.getByText('✓ Save meal'));
    await waitFor(() => expect(saved(calls)).toHaveLength(1));
    expect(saved(calls)[0]).toMatchObject({
      description: 'Leftover lunch',
      foods: expect.any(Array),
    });
  });
});

it.each([
  ['eggs at 8', true],
  ['eggs 8:15', true],
  ['eggs 8am', true],
  ['soup for lunch', true],
  ['coffee, then a bagel', true],
  ['eggs on December 16th', true],
  ['eggs on the 16th', true],
  ['eggs 12/16', true],
  ['1/2 cup of oats', false],
  ['two eggs and 1 slice of toast', false],
  ['7up and a 12 inch pizza', false],
  ['Test porridge', false],
])('%s names a time: %s', (text, yes) => {
  expect(namesATime(text)).toBe(yes);
});

it('takes meals within two minutes as the same time', () => {
  expect(sameTime(['2026-12-10T08:00', '2026-12-10T10:00', '2026-12-10T08:02'])).toBe(true);
  expect(sameTime(['2026-12-10T08:00', '2026-12-10T08:03'])).toBe(false);
});
