import { act, fireEvent, render, screen } from '@testing-library/react-native';
import { router } from 'expo-router';
import { useLayoutEffect, useState } from 'react';
import { SafeAreaProvider } from 'react-native-safe-area-context';

import SetupScreen from '@/screens/SetupScreen';

// The root layout shows Home only while setupWanted is false. Navigating before that renders is
// cancelled by the layout's guard, so the screen must wait for it.
const mockSeen: { wantedAtNavigation: boolean[]; wanted: boolean } = {
  wantedAtNavigation: [],
  wanted: true,
};

jest.mock('expo-router', () => {
  const record = jest.fn(() => {
    mockSeen.wantedAtNavigation.push(mockSeen.wanted);
  });
  return {
    router: {
      push: jest.fn(),
      replace: record,
      back: jest.fn(),
      canGoBack: () => false,
      dismissTo: record,
    },
    useLocalSearchParams: () => ({ step: 'claude' }),
    Link: ({ children }: { children: unknown }) => children,
  };
});
jest.mock('expo-clipboard', () => ({ setStringAsync: jest.fn(async () => true) }));
jest.mock('expo-web-browser', () => ({ openAuthSessionAsync: jest.fn() }));
jest.mock('@/screens/HealthConnectCard', () => {
  const { Text } = jest.requireActual('react-native');
  return { HealthConnectCard: () => <Text>Health Connect card</Text> };
});

const mockApi = {
  GET: jest.fn(async () => ({
    data: {
      claude: { connected: true, clients: 1, assistants: ['Claude'] },
      assistant_guides: [],
      mcp_url: 'https://health.test/mcp',
    },
    response: new Response(null, { status: 200 }),
  })),
  POST: jest.fn(),
};

jest.mock('@/auth/AuthProvider', () => {
  const holder: { useAuth?: () => unknown } = {};
  return {
    useAuth: () => holder.useAuth?.(),
    useApiClient: () => mockApi,
    __setUseAuth: (fn: () => unknown) => {
      holder.useAuth = fn;
    },
  };
});

function Host() {
  const [wanted, setWanted] = useState(true);
  // A layout effect runs before the screen's own effects, so navigation sees this render's value.
  useLayoutEffect(() => {
    mockSeen.wanted = wanted;
  }, [wanted]);
  // eslint-disable-next-line @typescript-eslint/no-require-imports
  require('@/auth/AuthProvider').__setUseAuth(() => ({
    api: mockApi,
    me: { setup_done: true, timezone: 'UTC' },
    reloadMe: async () => undefined,
    setupWanted: wanted,
    noteSetupDone: () => setWanted(false),
  }));
  return <SetupScreen />;
}

describe('finishing a walkthrough that a sign-in opened', () => {
  it('goes Home only once the walkthrough has closed, so one tap is enough', async () => {
    await render(
      <SafeAreaProvider
        initialMetrics={{
          frame: { x: 0, y: 0, width: 390, height: 844 },
          insets: { top: 0, left: 0, right: 0, bottom: 0 },
        }}
      >
        <Host />
      </SafeAreaProvider>,
    );
    await screen.findByText('4 of 4');
    await act(async () => {
      fireEvent.press(screen.getByText('Finish'));
    });
    expect(router.replace).toHaveBeenCalledTimes(1);
    expect(mockSeen.wantedAtNavigation).toEqual([false]);
  });
});
