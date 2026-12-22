// Native modules the tests never reach for real.
jest.mock('expo-secure-store', () => {
  const store = new Map<string, string>();
  return {
    AFTER_FIRST_UNLOCK_THIS_DEVICE_ONLY: 0,
    getItemAsync: jest.fn(async (k: string) => store.get(k) ?? null),
    setItemAsync: jest.fn(async (k: string, v: string) => {
      store.set(k, v);
    }),
    deleteItemAsync: jest.fn(async (k: string) => {
      store.delete(k);
    }),
  };
});

// Apple Health. Every export is a mock that resolves to something harmless, so a test that
// reaches the iPhone reader without faking it does not throw. Tests override with jest.mocked.
jest.mock('@kingstinct/react-native-healthkit', () => ({
  UpdateFrequency: { immediate: 1, hourly: 2, daily: 3, weekly: 4 },
  AuthorizationRequestStatus: { unknown: 0, shouldRequest: 1, unnecessary: 2 },
  isHealthDataAvailable: jest.fn(() => false),
  isHealthDataAvailableAsync: jest.fn(async () => false),
  isProtectedDataAvailable: jest.fn(() => true),
  isProtectedDataAvailableAsync: jest.fn(async () => true),
  getRequestStatusForAuthorization: jest.fn(async () => 1),
  requestAuthorization: jest.fn(async () => true),
  configureBackgroundTypes: jest.fn(async () => true),
  clearBackgroundTypes: jest.fn(async () => true),
  enableBackgroundDelivery: jest.fn(async () => true),
  disableBackgroundDelivery: jest.fn(async () => true),
  disableAllBackgroundDelivery: jest.fn(async () => true),
  subscribeToChanges: jest.fn(() => ({ remove: jest.fn() })),
  querySources: jest.fn(async () => []),
  queryQuantitySamples: jest.fn(async () => []),
  queryCategorySamples: jest.fn(async () => []),
  queryQuantitySamplesWithAnchor: jest.fn(async () => ({
    samples: [],
    deletedSamples: [],
    newAnchor: 'a0',
  })),
  queryCategorySamplesWithAnchor: jest.fn(async () => ({
    samples: [],
    deletedSamples: [],
    newAnchor: 'a0',
  })),
  queryWorkoutSamplesWithAnchor: jest.fn(async () => ({
    workouts: [],
    deletedSamples: [],
    newAnchor: 'a0',
  })),
  queryCorrelationSamplesWithAnchor: jest.fn(async () => ({
    correlations: [],
    deletedSamples: [],
    newAnchor: 'a0',
  })),
}));

jest.mock('expo-background-task', () => ({
  BackgroundTaskStatus: { Restricted: 1, Available: 2 },
  BackgroundTaskResult: { Success: 1, Failed: 2 },
  getStatusAsync: jest.fn(async () => 2),
  registerTaskAsync: jest.fn(async () => undefined),
  unregisterTaskAsync: jest.fn(async () => undefined),
  triggerTaskWorkerForTestingAsync: jest.fn(async () => true),
  addExpirationListener: jest.fn(() => ({ remove: jest.fn() })),
}));

jest.mock('expo-task-manager', () => ({
  defineTask: jest.fn(),
  isTaskDefined: jest.fn(() => false),
  isTaskRegisteredAsync: jest.fn(async () => false),
  getTaskOptionsAsync: jest.fn(async () => ({})),
  getRegisteredTasksAsync: jest.fn(async () => []),
  unregisterTaskAsync: jest.fn(async () => undefined),
  unregisterAllTasksAsync: jest.fn(async () => undefined),
  isAvailableAsync: jest.fn(async () => true),
}));
