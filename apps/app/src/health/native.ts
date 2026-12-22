import type { HealthConnectNative } from './native.types';
import { NO_GRANTS } from './native.types';

/**
 * Health Connect is Android only. On iPhone and the web this stands in for native.android.ts, so
 * the Connections screen can say so and nothing tries to load the Android module.
 */
const notHere = () => Promise.reject(new Error('Health Connect is only on Android.'));

export const healthConnect: HealthConnectNative = {
  supported: false,
  platform: 'health_connect',
  name: 'Health Connect',
  availability: async () => 'unsupported',
  initialize: async () => false,
  requestPermissions: async () => NO_GRANTS,
  grants: async () => NO_GRANTS,
  openSettings: () => undefined,
  reader: {
    readRecords: notHere,
    getChanges: notHere,
    workoutTotals: notHere,
  },
};
