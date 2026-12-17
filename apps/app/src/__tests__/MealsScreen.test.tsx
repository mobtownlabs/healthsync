import { fireEvent, render, screen, waitFor, within } from '@testing-library/react-native';
import { SafeAreaProvider } from 'react-native-safe-area-context';

import { createApiClient } from '@/api/client';
import { AuthProvider } from '@/auth/AuthProvider';
import { Session } from '@/auth/session';
import { memoryBackend, TokenStore } from '@/auth/tokenStore';
import { MealForm } from '@/components/meals/MealForm';
import { confirmAction } from '@/lib/confirm';
import MealsScreen from '@/screens/MealsScreen';

jest.mock('@/lib/confirm', () => ({ confirmAction: jest.fn(async () => true) }));

const NO_GLUCOSE = { pre_mg_dl: null, peak_mg_dl: null, rise_mg_dl: null, minutes_to_peak: null };
const IMPORTED = {
  id: 1,
  logged_here: false,
  ts: '2026-12-09T08:00',
  description: 'Oatmeal with berries',
  food_tags: ['oatmeal'],
  carbs_g: 45,
  pre_mg_dl: 95,
  peak_mg_dl: 133,
  rise_mg_dl: 38,
  minutes_to_peak: 45,
};
const LOGGED = {
  ...NO_GLUCOSE,
  id: 2,
  logged_here: true,
  ts: '2026-12-10T12:30',
  description: 'Lentil soup',
  food_tags: [],
  carbs_g: 30,
};

type Call = { method: string; path: string; query: string; body: unknown };

async function renderMeals(refuse?: string) {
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
    if (url.pathname === '/api/v1/charts/meals') return reply({ specs: [] });
    if (req.method !== 'GET' && refuse)
      return reply({ error: { code: 'invalid', message: refuse } }, 400);
    if (url.pathname === '/api/v1/meals' && req.method === 'POST')
      return reply({
        logged: true,
        duplicate: false,
        message: 'Meal logged for Dec 10 12:30.',
        meal: LOGGED,
      });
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
    await fireEvent.changeText(screen.getByLabelText('Carbs in grams (optional)'), '30');
    const before = calls.filter((c) => c.method === 'GET' && c.path === '/api/v1/meals').length;
    await fireEvent.press(screen.getByText('Log meal'));
    expect(await screen.findByText('Meal logged for Dec 10 12:30.')).toBeTruthy();
    const post = calls.find((c) => c.method === 'POST');
    expect(post).toMatchObject({
      path: '/api/v1/meals',
      body: { description: 'Lentil soup', carbs_g: 30 },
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
    await fireEvent.press(screen.getByText('Log meal'));
    expect(await screen.findByText('Describe the meal in a few words.')).toBeTruthy();
    await fireEvent.changeText(screen.getByLabelText('What you ate'), 'Soup');
    await fireEvent.changeText(screen.getByLabelText('Carbs in grams (optional)'), 'lots');
    await fireEvent.press(screen.getByText('Log meal'));
    expect(await screen.findByText(/Carbs must be a number/)).toBeTruthy();
    expect(calls.some((c) => c.method === 'POST')).toBe(false);
    await fireEvent.changeText(screen.getByLabelText('Carbs in grams (optional)'), '');
    await fireEvent.press(screen.getByText('Log meal'));
    expect(await screen.findByText('That time is in the future.')).toBeTruthy();
    expect(screen.getByLabelText('What you ate').props.value).toBe('Soup');
  });

  it('changes a meal logged here', async () => {
    const calls = await renderMeals();
    await fireEvent.press(screen.getByText('Change'));
    expect(screen.getByLabelText('What you ate').props.value).toBe('Lentil soup');
    await fireEvent.changeText(screen.getByLabelText('What you ate'), 'Tomato soup');
    await fireEvent.changeText(screen.getByLabelText('Carbs in grams (optional)'), '');
    await fireEvent.press(screen.getByText('Save changes'));
    expect(await screen.findByText('Meal changed.')).toBeTruthy();
    expect(calls.find((c) => c.method === 'PATCH')).toMatchObject({
      path: '/api/v1/meals/2',
      body: { description: 'Tomato soup', when: '2026-12-10T12:30', carbs_g: null },
    });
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

it('MealForm starts from a draft, so a photo can fill it later', async () => {
  const onSave = jest.fn(async () => undefined);
  await render(
    <MealForm
      initial={{ description: 'Rice bowl' }}
      saveLabel="Log meal"
      onSave={onSave}
      onCancel={jest.fn()}
    />,
  );
  await fireEvent.press(screen.getByText('Log meal'));
  expect(onSave).toHaveBeenCalledWith(
    expect.objectContaining({ description: 'Rice bowl', carbs_g: null }),
  );
});
