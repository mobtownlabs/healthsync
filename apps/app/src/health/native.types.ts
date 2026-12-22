import type { HcRecordType } from './catalog';
import type { HealthConnectReader } from './engine';

/**
 * available: ready. needs_update: Health Connect is installed but too old (Android 13 and
 * earlier, where it is an app from Google Play). unavailable: not on this device.
 * unsupported: not Android at all (iPhone, the web).
 */
export type HcAvailability = 'available' | 'needs_update' | 'unavailable' | 'unsupported';

export type HcGrants = {
  /** Record types the person allowed healthsync to read. */
  types: HcRecordType[];
  /** Reading while the app is in the background. */
  background: boolean;
  /**
   * Reading data from before the 30 days Health Connect allows by default. null when the library
   * cannot tell (react-native-health-connect 5.0 never reports it).
   */
  history: boolean | null;
};

/** Which phone health store a native module reads. The server knows these as the ingest platform. */
export type PhonePlatform = 'apple_health' | 'health_connect';

export const NO_GRANTS: HcGrants = { types: [], background: false, history: false };

/** Health Connect on this device. native.android.ts is the real one; native.ts stands in elsewhere. */
export interface HealthConnectNative {
  supported: boolean;
  /** The ingest platform the samples are sent as. */
  platform: PhonePlatform;
  /** What to call the store in text for the person. */
  name: 'Apple Health' | 'Health Connect';
  availability(): Promise<HcAvailability>;
  /**
   * Bring what is kept on the phone up to date before anything reads it. Apple Health uses it to
   * forget the last install's state (see native.ios.ts). Safe to call often, it runs once.
   */
  prepare?(): Promise<void>;
  /** Must succeed before anything else is called. */
  initialize(): Promise<boolean>;
  /** Show Health Connect's permission screen for every type healthsync reads. */
  requestPermissions(): Promise<HcGrants>;
  grants(): Promise<HcGrants>;
  /** Health Connect's own settings, where the person can see or take back access. */
  openSettings(): void;
  reader: HealthConnectReader;
}
