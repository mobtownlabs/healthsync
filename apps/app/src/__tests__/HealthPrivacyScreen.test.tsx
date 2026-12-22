import { render, screen } from '@testing-library/react-native';
import { Platform } from 'react-native';

import { setHealthConnectDeps, type HealthConnectDeps } from '@/health/service';
import HealthConnectPrivacyScreen from '@/screens/HealthConnectPrivacyScreen';

jest.mock('expo-router', () => ({
  router: { push: jest.fn() },
  Link: ({ children }: { children: unknown }) => children,
}));

const os = Platform.OS;

function phone(iphone: boolean) {
  Platform.OS = iphone ? 'ios' : 'android';
  setHealthConnectDeps({
    native: {
      supported: true,
      platform: iphone ? 'apple_health' : 'health_connect',
      name: iphone ? 'Apple Health' : 'Health Connect',
    },
  } as unknown as HealthConnectDeps);
}

afterEach(() => {
  Platform.OS = os;
  setHealthConnectDeps(null);
});

it('names Apple Health on an iPhone, with the HRV SDNN reason and no Android items', async () => {
  phone(true);
  await render(<HealthConnectPrivacyScreen />);
  expect(screen.getByText('Apple Health and your privacy')).toBeTruthy();
  expect(
    screen.getByText(
      'healthsync only reads from Apple Health. It never writes, changes or deletes anything there.',
    ),
  ).toBeTruthy();
  expect(screen.getByText(/Heart rate variability \(SDNN, as Apple measures it\)/)).toBeTruthy();
  expect(screen.queryByText('Past data')).toBeNull();
  expect(screen.queryByText('Background access')).toBeNull();
  expect(
    screen.getByText(/Settings, then Health, then Data Access and Devices, then healthsync/),
  ).toBeTruthy();
  expect(screen.queryByText(/Health Connect/)).toBeNull();
});

it('names Health Connect on Android, with past data and background access', async () => {
  phone(false);
  await render(<HealthConnectPrivacyScreen />);
  expect(screen.getByText('Health Connect and your privacy')).toBeTruthy();
  expect(screen.getByText('Past data')).toBeTruthy();
  expect(screen.getByText('Background access')).toBeTruthy();
});
