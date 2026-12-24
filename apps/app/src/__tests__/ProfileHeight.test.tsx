import { fireEvent, render, screen, waitFor } from '@testing-library/react-native';
import { SafeAreaProvider } from 'react-native-safe-area-context';

import { createApiClient } from '@/api/client';
import { AuthProvider } from '@/auth/AuthProvider';
import { Session } from '@/auth/session';
import { memoryBackend, TokenStore } from '@/auth/tokenStore';
import ProfileScreen from '@/screens/ProfileScreen';

jest.mock('expo-router', () => ({
  router: { push: jest.fn(), back: jest.fn() },
  Redirect: () => null,
  useCanGoBack: () => false,
  Link: ({ children }: { children: unknown }) => children,
}));
jest.mock('@/components/TimezonePicker', () => ({ TimezonePicker: () => null }));

const ME = {
  email: 'a@example.test',
  role: 'user',
  name: 'Testy',
  sex: '',
  birth_date: '',
  height_cm: 176.4,
  timezone: 'UTC',
  medications: '',
  drug_aliases: '',
  has_api_key: true,
  setup_done: true,
};

async function renderProfile() {
  const patches: Record<string, unknown>[] = [];
  const session = new Session(new TokenStore(memoryBackend()), 'http://test.invalid');
  const fetchFn = jest.fn(async (req: Request) => {
    const path = new URL(req.url).pathname;
    if (req.method === 'PATCH') patches.push(await req.json());
    const body = path === '/api/v1/me' ? ME : {};
    return new Response(JSON.stringify(body), {
      status: 200,
      headers: { 'Content-Type': 'application/json' },
    });
  });
  const api = createApiClient('http://test.invalid', session, fetchFn);
  await session.signedIn({ access_token: 'a1' });
  await render(
    <SafeAreaProvider
      initialMetrics={{
        frame: { x: 0, y: 0, width: 390, height: 844 },
        insets: { top: 0, left: 0, right: 0, bottom: 0 },
      }}
    >
      <AuthProvider session={session} api={api}>
        <ProfileScreen />
      </AuthProvider>
    </SafeAreaProvider>,
  );
  await screen.findByLabelText('Feet');
  return patches;
}

describe('Profile height', () => {
  it('shows the height in feet and inches and keeps it exactly when left alone', async () => {
    const patches = await renderProfile();
    expect(screen.getByLabelText('Feet').props.value).toBe('5');
    expect(screen.getByLabelText('Inches').props.value).toBe('9.5');
    expect(screen.queryByLabelText('Height in cm')).toBeNull();
    await fireEvent.press(screen.getByText('Save profile'));
    await waitFor(() => expect(patches).toHaveLength(1));
    expect(patches[0]?.height_cm).toBe(176.4);
  });

  it('saves a new height given in feet and inches as centimetres', async () => {
    const patches = await renderProfile();
    await fireEvent.changeText(screen.getByLabelText('Feet'), '6');
    await fireEvent.changeText(screen.getByLabelText('Inches'), '1');
    await fireEvent.press(screen.getByText('Save profile'));
    await waitFor(() => expect(patches).toHaveLength(1));
    expect(patches[0]?.height_cm).toBe(185.4);
  });

  it('refuses a height that is not a number', async () => {
    const patches = await renderProfile();
    await fireEvent.changeText(screen.getByLabelText('Inches'), 'tall');
    await fireEvent.press(screen.getByText('Save profile'));
    expect(
      await screen.findByText('Height must be feet and inches, such as 5 and 9.'),
    ).toBeTruthy();
    expect(patches).toEqual([]);
  });
});
