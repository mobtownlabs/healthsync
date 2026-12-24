import { act, fireEvent, render, screen, waitFor } from '@testing-library/react-native';
import * as Clipboard from 'expo-clipboard';
import { router } from 'expo-router';
import { Platform, Text } from 'react-native';
import { SafeAreaProvider } from 'react-native-safe-area-context';

import { createApiClient } from '@/api/client';
import { AuthProvider, useAuth } from '@/auth/AuthProvider';
import { Session } from '@/auth/session';
import { memoryBackend, TokenStore } from '@/auth/tokenStore';
import { setHealthConnectDeps, type HealthConnectDeps } from '@/health/service';
import { clearIncomingFile, setIncomingFile } from '@/lib/incomingFile';
import { moreItems } from '@/screens/MoreScreen';
import SetupScreen from '@/screens/SetupScreen';

const params: { step?: string } = {};

jest.mock('expo-router', () => ({
  router: {
    push: jest.fn(),
    replace: jest.fn(),
    back: jest.fn(),
    canGoBack: jest.fn(() => false),
    dismissTo: jest.fn(),
  },
  useLocalSearchParams: () => params,
  Link: ({ children }: { children: unknown }) => children,
}));
const mockToTop = jest.fn();
jest.mock('@/components/ui/Screen', () => ({
  ...jest.requireActual('@/components/ui/Screen'),
  useScrollToTop: () => mockToTop,
}));
jest.mock('expo-clipboard', () => ({ setStringAsync: jest.fn(async () => true) }));
jest.mock('expo-web-browser', () => ({ openAuthSessionAsync: jest.fn() }));
jest.mock('@/screens/HealthConnectCard', () => {
  const { Text } = jest.requireActual('react-native');
  return { HealthConnectCard: () => <Text>Health Connect card</Text> };
});

type Call = { method: string; path: string; body: unknown };

const ME = {
  id: 7,
  email: 'testy@example.invalid',
  name: 'Testy',
  role: 'member',
  is_admin: false,
  sex: '',
  birth_date: '',
  height_cm: 0,
  timezone: 'America/Chicago',
  medications: '',
  drug_aliases: '',
  medication_list: [],
  age: null,
  has_api_key: false,
  terms_version: null,
  setup_done: false,
};

function connections(claude: boolean) {
  return {
    connected: { oura: false, garmin: false, garmin_bp: false, libre: false, strava: false },
    strava_available: true,
    health: {},
    status: {},
    claude: { connected: claude, clients: claude ? 1 : 0, assistants: claude ? ['ChatGPT'] : [] },
    libre_guide: {
      steps: ['Install LibreLinkUp from the App Store.', 'Come back here and sign in.'],
      notes: ['The LibreLinkUp account must follow only you.'],
    },
    assistant_guides: [
      { name: 'Claude', steps: ['Open Claude settings.'], note: 'Also in Claude Duet.' },
      { name: 'ChatGPT', steps: ['Open ChatGPT settings.', 'Choose Create.'], note: '' },
    ],
    garmin_bp_code_pending: false,
    next_sync: '2026-12-11T06:00:00+00:00',
    mcp_url: 'https://example.invalid/mcp',
  };
}

const os = Platform.OS;

/** The phone health store this device has, as the service reports it. */
function phoneStore(platform: 'apple_health' | 'health_connect', supported: boolean) {
  setHealthConnectDeps({
    native: {
      supported,
      platform,
      name: platform === 'apple_health' ? 'Apple Health' : 'Health Connect',
    },
  } as unknown as HealthConnectDeps);
}

/** What the root layout's gate reads. */
function SetupDoneProbe() {
  const { me } = useAuth();
  return <Text>{`app setup_done ${String(me?.setup_done)}`}</Text>;
}

async function renderSetup(
  over: {
    me?: Partial<typeof ME>;
    claude?: boolean;
    step?: string;
    /** GET /api/v1/me fails once setup has been posted. */
    meFailsAfterPost?: boolean;
    /** POST /api/v1/setup answers only once this settles. */
    holdPost?: Promise<void>;
  } = {},
) {
  params.step = over.step;
  const calls: Call[] = [];
  let me = { ...ME, ...over.me };
  let posted = false;
  const session = new Session(new TokenStore(memoryBackend()), 'http://test.invalid');
  const fetchFn = jest.fn(async (req: Request) => {
    const path = new URL(req.url).pathname;
    const body =
      req.method === 'GET'
        ? null
        : await req
            .clone()
            .json()
            .catch(() => null);
    calls.push({ method: req.method, path, body });
    const reply = (payload: unknown) =>
      new Response(JSON.stringify(payload), {
        status: 200,
        headers: { 'Content-Type': 'application/json' },
      });
    if (path === '/api/v1/me' && req.method === 'PATCH') {
      me = { ...me, ...(body as object) };
      return reply(me);
    }
    if (path === '/api/v1/me' && posted && over.meFailsAfterPost)
      return new Response('{}', { status: 502, headers: { 'Content-Type': 'application/json' } });
    if (path === '/api/v1/me') return reply(me);
    if (path === '/api/v1/setup' && req.method === 'POST') {
      await over.holdPost;
      posted = true;
      me = { ...me, setup_done: true };
      return reply({ done: true, card_hidden: false, items: [] });
    }
    if (path === '/api/v1/connections') return reply(connections(over.claude ?? false));
    if (path === '/api/v1/timezones')
      return reply({ common: ['America/Chicago', 'Europe/Paris'], all: ['Europe/Paris'] });
    return reply({});
  });
  const api = createApiClient('http://test.invalid', session, fetchFn);
  // The session starts signed in, so AuthProvider loads GET /api/v1/me.
  jest.spyOn(session, 'getState').mockReturnValue('signedIn');
  // A new element each time, so a rerender reaches the screen.
  const tree = () => (
    <SafeAreaProvider
      initialMetrics={{
        frame: { x: 0, y: 0, width: 390, height: 844 },
        insets: { top: 0, left: 0, right: 0, bottom: 0 },
      }}
    >
      <AuthProvider session={session} api={api}>
        <SetupScreen />
        <SetupDoneProbe />
      </AuthProvider>
    </SafeAreaProvider>
  );
  await render(tree());
  return { calls, current: () => me, rerender: () => screen.rerender(tree()) };
}

async function press(text: string) {
  await act(async () => {
    await fireEvent.press(screen.getByText(text));
  });
}

describe('SetupScreen', () => {
  beforeEach(() => jest.clearAllMocks());
  afterEach(() => {
    Platform.OS = os;
    setHealthConnectDeps(null);
  });

  it('walks the four screens with Next and shows 1 of 4 to 4 of 4', async () => {
    const { calls } = await renderSetup();
    await screen.findByText('1 of 4');
    expect(screen.getByText('Welcome to healthsync')).toBeTruthy();
    await press('Next');
    await screen.findByText('2 of 4');
    expect(screen.getByText('About you')).toBeTruthy();
    await press('Next');
    await screen.findByText('3 of 4');
    expect(screen.getByText('Connect your data')).toBeTruthy();
    await press('Next');
    await screen.findByText('4 of 4');
    expect(screen.getByText('Use it with your AI assistant')).toBeTruthy();
    expect(screen.getByText('Finish')).toBeTruthy();
    // Nothing was filled in, so nothing was saved and nothing is done yet.
    expect(calls.filter((c) => c.method !== 'GET')).toEqual([]);
  });

  it('Skip setup on the welcome screen marks done and goes Home', async () => {
    const { calls, current } = await renderSetup();
    await screen.findByText('Skip setup');
    await press('Skip setup');
    await waitFor(() => expect(router.replace).toHaveBeenCalledWith('/'));
    expect(calls).toContainEqual({ method: 'POST', path: '/api/v1/setup', body: { done: true } });
    // GET /api/v1/me ran again after the POST, so the gate sees setup_done true.
    const post = calls.findIndex((c) => c.method === 'POST');
    expect(calls.slice(post).some((c) => c.method === 'GET' && c.path === '/api/v1/me')).toBe(true);
    expect(current().setup_done).toBe(true);
  });

  it('Finish marks done and goes Home and stays', async () => {
    const { calls } = await renderSetup({ step: 'claude' });
    await screen.findByText('4 of 4');
    await press('Finish');
    await waitFor(() => expect(router.replace).toHaveBeenCalledWith('/'));
    expect(calls.filter((c) => c.method === 'POST')).toEqual([
      { method: 'POST', path: '/api/v1/setup', body: { done: true } },
    ]);
    // The account was read again before leaving, and the screen sends nobody back.
    const post = calls.findIndex((c) => c.method === 'POST');
    const reread = calls.findIndex((c, i) => i > post && c.path === '/api/v1/me');
    expect(reread).toBeGreaterThan(post);
    await act(async () => {
      await new Promise((resolve) => setTimeout(resolve, 20));
    });
    expect(router.replace).toHaveBeenCalledTimes(1);
    expect(router.push).not.toHaveBeenCalled();
  });

  it('Skip on the last screen also marks done', async () => {
    const { calls } = await renderSetup({ step: 'claude' });
    await screen.findByText('4 of 4');
    await press('Skip');
    await waitFor(() => expect(router.replace).toHaveBeenCalledWith('/'));
    expect(calls).toContainEqual({ method: 'POST', path: '/api/v1/setup', body: { done: true } });
  });

  it('Skip on a middle screen moves on without saving', async () => {
    const { calls } = await renderSetup({ step: 'profile' });
    await screen.findByText('2 of 4');
    await fireEvent.changeText(screen.getByLabelText('Feet'), '6');
    await press('Skip');
    await screen.findByText('3 of 4');
    expect(calls.filter((c) => c.method !== 'GET')).toEqual([]);
  });

  it('About you saves only what was filled', async () => {
    const { calls } = await renderSetup({ step: 'profile' });
    await screen.findByText('2 of 4');
    await press('Female');
    await fireEvent.changeText(screen.getByLabelText('Feet'), '5');
    await fireEvent.changeText(screen.getByLabelText('Inches'), '7');
    await press('Next');
    await screen.findByText('3 of 4');
    expect(calls.filter((c) => c.method === 'PATCH')).toEqual([
      { method: 'PATCH', path: '/api/v1/me', body: { sex: 'female', height_cm: 170.2 } },
    ]);
  });

  it('About you shows a saved height in feet and inches and leaves it alone', async () => {
    const { calls } = await renderSetup({ step: 'profile', me: { height_cm: 167.6 } });
    await screen.findByText('2 of 4');
    expect(screen.getByLabelText('Feet').props.value).toBe('5');
    expect(screen.getByLabelText('Inches').props.value).toBe('6');
    expect(screen.queryByLabelText('Height in cm')).toBeNull();
    await press('Next');
    await screen.findByText('3 of 4');
    expect(calls.filter((c) => c.method === 'PATCH')).toEqual([]);
  });

  it('About you fills the time zone from the phone while the profile is still UTC', async () => {
    jest
      .spyOn(Intl.DateTimeFormat.prototype, 'resolvedOptions')
      .mockReturnValue({ timeZone: 'Europe/Paris' } as Intl.ResolvedDateTimeFormatOptions);
    const { calls } = await renderSetup({ step: 'profile', me: { timezone: 'UTC' } });
    await screen.findByText('2 of 4');
    expect(screen.getByText('Now Europe/Paris.')).toBeTruthy();
    await press('Next');
    await screen.findByText('3 of 4');
    expect(calls.filter((c) => c.method === 'PATCH')).toEqual([
      { method: 'PATCH', path: '/api/v1/me', body: { timezone: 'Europe/Paris' } },
    ]);
    jest.restoreAllMocks();
  });

  it('About you keeps a time zone that was already chosen', async () => {
    jest
      .spyOn(Intl.DateTimeFormat.prototype, 'resolvedOptions')
      .mockReturnValue({ timeZone: 'Europe/Paris' } as Intl.ResolvedDateTimeFormatOptions);
    await renderSetup({ step: 'profile' });
    await screen.findByText('2 of 4');
    expect(screen.getByText('Now America/Chicago.')).toBeTruthy();
    jest.restoreAllMocks();
  });

  it('About you shows a height that is not a number and stays', async () => {
    const { calls } = await renderSetup({ step: 'profile' });
    await screen.findByText('2 of 4');
    await fireEvent.changeText(screen.getByLabelText('Feet'), 'tall');
    await press('Next');
    expect(screen.getByText('Height must be feet and inches, such as 5 and 9.')).toBeTruthy();
    expect(screen.getByText('2 of 4')).toBeTruthy();
    expect(calls.filter((c) => c.method === 'PATCH')).toEqual([]);
  });

  it('Connect your data puts Health Connect first on Android', async () => {
    Platform.OS = 'android';
    phoneStore('health_connect', true);
    await renderSetup({ step: 'source' });
    await screen.findByText('Health Connect card');
    const order = [
      'Health Connect card',
      'Oura',
      'Garmin',
      'FreeStyle Libre',
      'Upload a Clarity file',
    ];
    for (const t of order) expect(screen.getByText(t)).toBeTruthy();
    const json = JSON.stringify(screen.toJSON());
    const at = order.map((t) => json.indexOf(t));
    expect([...at].sort((a, b) => a - b)).toEqual(at);
    expect(screen.getByLabelText('Connect with Strava')).toBeTruthy();
  });

  it('Connect your data hides the phone health card where there is no phone store', async () => {
    Platform.OS = 'web';
    phoneStore('health_connect', false);
    await renderSetup({ step: 'source' });
    await screen.findByText('Oura');
    expect(screen.queryByText('Health Connect card')).toBeNull();
  });

  it('offers Apple Health in the source step on iPhone', async () => {
    Platform.OS = 'ios';
    phoneStore('apple_health', true);
    await renderSetup({ step: 'source' });
    expect(await screen.findByText('Health Connect card')).toBeTruthy();
    expect(screen.getByText('Oura')).toBeTruthy();
  });

  it('opens the source step for the phone item', async () => {
    Platform.OS = 'android';
    phoneStore('health_connect', true);
    await renderSetup({ step: 'phone' });
    await screen.findByText('3 of 4');
    expect(await screen.findByText('Health Connect card')).toBeTruthy();
  });

  it('Upload a Clarity file opens the upload page', async () => {
    await renderSetup({ step: 'source' });
    await screen.findByText('Upload a Clarity file');
    await press('Upload a Clarity file');
    expect(router.push).toHaveBeenCalledWith('/setup-upload');
  });

  it('Use it with your AI assistant shows the address, a copy button and a guide for each assistant', async () => {
    await renderSetup({ step: 'claude' });
    await screen.findByText('https://example.invalid/mcp');
    expect(screen.getByLabelText('AI assistants, Not connected')).toBeTruthy();
    expect(screen.getByText(/works with Claude, ChatGPT, Gemini, Grok, Meta Muse/)).toBeTruthy();
    await press('Copy address');
    expect(Clipboard.setStringAsync).toHaveBeenCalledWith('https://example.invalid/mcp');
    expect(screen.getByText('Copied')).toBeTruthy();
    // The first guide starts open, the others open when tapped.
    expect(screen.getByText('1. Open Claude settings.')).toBeTruthy();
    expect(screen.getByText('Also in Claude Duet.')).toBeTruthy();
    expect(screen.queryByText('2. Choose Create.')).toBeNull();
    await press('ChatGPT');
    expect(screen.getByText('2. Choose Create.')).toBeTruthy();
  });

  it('Use it with your AI assistant names the assistant that signed in', async () => {
    await renderSetup({ step: 'claude', claude: true });
    expect(await screen.findByLabelText('AI assistants, Connected, ChatGPT')).toBeTruthy();
  });

  it('Finish still goes Home when the account cannot be read again', async () => {
    const { calls } = await renderSetup({ step: 'claude', meFailsAfterPost: true });
    await screen.findByText('4 of 4');
    expect(screen.getByText('app setup_done false')).toBeTruthy();
    await press('Finish');
    await waitFor(() => expect(router.replace).toHaveBeenCalledWith('/'));
    expect(calls).toContainEqual({ method: 'POST', path: '/api/v1/setup', body: { done: true } });
    // The server is marked done, so the app says so too and the gate does not send it back.
    expect(screen.getByText('app setup_done true')).toBeTruthy();
  });

  it('follows a new step in the link while it is open', async () => {
    const { rerender } = await renderSetup({ step: 'profile' });
    await screen.findByText('2 of 4');
    params.step = 'claude';
    await rerender();
    expect(await screen.findByText('4 of 4')).toBeTruthy();
    params.step = 'phone';
    await rerender();
    expect(await screen.findByText('3 of 4')).toBeTruthy();
  });

  it('sends a file shared during first-run setup to the upload page', async () => {
    setIncomingFile({ uri: 'file:///inbox/export.csv', name: 'export.csv' });
    await renderSetup();
    await waitFor(() => expect(router.push).toHaveBeenCalledWith('/setup-upload'));
    clearIncomingFile();
  });

  it('leaves a shared file to the tabs when setup is already done', async () => {
    setIncomingFile({ uri: 'file:///inbox/export.csv', name: 'export.csv' });
    await renderSetup({ me: { setup_done: true } });
    await screen.findByText('1 of 4');
    await act(async () => {
      await new Promise((resolve) => setTimeout(resolve, 20));
    });
    expect(router.push).not.toHaveBeenCalled();
    clearIncomingFile();
  });

  it('setup from More runs it again without changing done', async () => {
    const { calls } = await renderSetup({ me: { setup_done: true }, step: 'claude' });
    await screen.findByText('4 of 4');
    await press('Finish');
    await waitFor(() => expect(router.replace).toHaveBeenCalledWith('/'));
    expect(calls.filter((c) => c.method === 'POST')).toEqual([]);
  });

  it('Finish returns to the Home below it when opened from More or the Home card', async () => {
    jest.mocked(router.canGoBack).mockReturnValueOnce(true);
    await renderSetup({ me: { setup_done: true }, step: 'claude' });
    await screen.findByText('4 of 4');
    await press('Finish');
    await waitFor(() => expect(router.dismissTo).toHaveBeenCalledWith('/'));
    // Replacing would put a second set of tabs on top of the first.
    expect(router.replace).not.toHaveBeenCalled();
  });

  it('opens each step at the top of the page', async () => {
    await renderSetup();
    await screen.findByText('1 of 4');
    expect(mockToTop).not.toHaveBeenCalled();
    await press('Next');
    await screen.findByText('2 of 4');
    expect(mockToTop).toHaveBeenCalledTimes(1);
    await press('Skip');
    await screen.findByText('3 of 4');
    // The cards push Skip below the fold, so the next step would otherwise open part way down.
    expect(mockToTop).toHaveBeenCalledTimes(2);
  });

  it('Next on the welcome screen waits while Skip setup runs', async () => {
    let release = () => undefined as void;
    const holdPost = new Promise<void>((resolve) => {
      release = resolve;
    });
    await renderSetup({ holdPost });
    await screen.findByText('Skip setup');
    await press('Skip setup');
    // The POST is still on its way.
    expect(screen.getByRole('button', { name: 'Next' })).toBeDisabled();
    await act(async () => release());
    await waitFor(() => expect(router.replace).toHaveBeenCalledWith('/'));
  });
});

describe('More', () => {
  it('lists Set up healthsync, which opens the walkthrough', () => {
    const item = moreItems(false).find((i) => i.title === 'Set up healthsync');
    expect(item?.href).toBe('/setup');
  });
});
