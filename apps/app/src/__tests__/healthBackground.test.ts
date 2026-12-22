import * as BackgroundTask from 'expo-background-task';
import * as TaskManager from 'expo-task-manager';

import { runsInBackground } from '@/health/background.android';
import { backgroundSyncEvery, registerBackgroundSync } from '@/health/backgroundTask';

jest.mock('expo-background-task', () => ({
  BackgroundTaskStatus: { Restricted: 1, Available: 2 },
  getStatusAsync: jest.fn(async () => 2),
  registerTaskAsync: jest.fn(),
  unregisterTaskAsync: jest.fn(),
}));
jest.mock('expo-task-manager', () => ({
  isTaskRegisteredAsync: jest.fn(),
  getTaskOptionsAsync: jest.fn(),
}));

const register = jest.mocked(BackgroundTask.registerTaskAsync);
const unregister = jest.mocked(BackgroundTask.unregisterTaskAsync);

function registeredEvery(minutes: number | null) {
  jest.mocked(TaskManager.isTaskRegisteredAsync).mockResolvedValue(minutes !== null);
  jest.mocked(TaskManager.getTaskOptionsAsync).mockResolvedValue({ minimumInterval: minutes });
}

beforeEach(() => jest.clearAllMocks());

it('registers the background task once', async () => {
  registeredEvery(null);
  expect(await backgroundSyncEvery()).toBeNull();
  await registerBackgroundSync(180);
  expect(register).toHaveBeenCalledWith(expect.any(String), { minimumInterval: 180 });
  expect(unregister).not.toHaveBeenCalled();

  jest.clearAllMocks();
  registeredEvery(180);
  await registerBackgroundSync(180);
  expect(register).not.toHaveBeenCalled();
});

it('takes the task away before giving it a new interval', async () => {
  registeredEvery(180);
  await registerBackgroundSync(15);
  expect(register).toHaveBeenCalledWith(expect.any(String), { minimumInterval: 15 });
  expect(unregister.mock.invocationCallOrder[0]!).toBeLessThan(
    register.mock.invocationCallOrder[0]!,
  );
});

it('on Android a run is limited when it starts in the background, as before', () => {
  expect(runsInBackground('background')).toBe(true);
  expect(runsInBackground('manual')).toBe(false);
  expect(runsInBackground('open')).toBe(false);
});
