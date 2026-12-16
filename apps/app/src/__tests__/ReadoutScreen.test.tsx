import { fireEvent, render, screen, waitFor } from '@testing-library/react-native';
import * as Print from 'expo-print';
import { SafeAreaProvider } from 'react-native-safe-area-context';

import { createApiClient } from '@/api/client';
import { AuthProvider } from '@/auth/AuthProvider';
import { Session } from '@/auth/session';
import { memoryBackend, TokenStore } from '@/auth/tokenStore';
import fixture from '@/readout/__fixtures__/readout.json';
import ReadoutScreen from '@/screens/ReadoutScreen';

jest.mock('expo-print', () => ({ printAsync: jest.fn(async () => undefined) }));

async function renderReadout() {
  const days: (string | null)[] = [];
  const session = new Session(new TokenStore(memoryBackend()), 'http://test.invalid');
  const api = createApiClient('http://test.invalid', session, async (req: Request) => {
    const url = new URL(req.url);
    if (url.pathname === '/api/v1/readout') days.push(url.searchParams.get('days'));
    const body = url.pathname === '/api/v1/readout' ? fixture : {};
    return new Response(JSON.stringify(body), {
      headers: { 'Content-Type': 'application/json' },
    });
  });
  await render(
    <SafeAreaProvider
      initialMetrics={{
        frame: { x: 0, y: 0, width: 390, height: 844 },
        insets: { top: 0, left: 0, right: 0, bottom: 0 },
      }}
    >
      <AuthProvider session={session} api={api}>
        <ReadoutScreen />
      </AuthProvider>
    </SafeAreaProvider>,
  );
  return days;
}

it('shows the readout and loads another period', async () => {
  const days = await renderReadout();
  expect(await screen.findByText('Weight and body composition')).toBeTruthy();
  expect(screen.getByText('Mean glucose')).toBeTruthy();
  await fireEvent.press(screen.getByText('30 days'));
  await waitFor(() => expect(days).toEqual(['90', '30']));
});

it('prints the same sections, and treats closing the dialog as fine', async () => {
  await renderReadout();
  await fireEvent.press(await screen.findByText('Print'));
  await waitFor(() => expect(Print.printAsync).toHaveBeenCalledTimes(1));
  expect(jest.mocked(Print.printAsync).mock.calls[0]![0].html).toContain('<h2>Labs</h2>');

  jest.mocked(Print.printAsync).mockRejectedValueOnce(new Error('Printing did not complete'));
  await fireEvent.press(screen.getByText('Print'));
  await waitFor(() => expect(Print.printAsync).toHaveBeenCalledTimes(2));
  expect(screen.queryByText(/Could not print/)).toBeNull();

  jest.mocked(Print.printAsync).mockRejectedValueOnce(new Error('No printer service'));
  await fireEvent.press(screen.getByText('Print'));
  expect(await screen.findByText('Could not print the readout. Try again.')).toBeTruthy();
});
