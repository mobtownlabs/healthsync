import Constants from 'expo-constants';
import { Platform } from 'react-native';

export const COPYRIGHT = '© 2026 Green Mountain Systems AI Inc.';
export const PUBLISHER = 'Green Mountain Systems AI Inc.';

/** Where native sign-in and the Oura connection return to. Both depend on the `healthsync` scheme. */
export const NATIVE_AUTH_REDIRECT = 'healthsync://auth/callback';
export const OURA_RETURN_URL = 'healthsync://oura/callback';
export const STRAVA_RETURN_URL = 'healthsync://strava/callback';
/** Where the website's Passkeys page sends the person back (Back to the app). */
export const PASSKEYS_RETURN_URL = 'healthsync://passkeys/done';

export const OFFLINE_LEGAL =
  'Could not load this page from the server. Check your connection, or read it on the healthsync website.';

const DEV_DEFAULT = 'http://localhost:8080';

function trimSlash(url: string): string {
  return url.replace(/\/+$/, '');
}

/**
 * The healthsync server's base URL, without a trailing slash.
 *
 * Order: EXPO_PUBLIC_API_URL, then app.config.ts `extra.apiUrl`, then, for a production web build,
 * the page's own origin (the server will serve the web build itself), then http://localhost:8080.
 */
export function apiBaseUrl(): string {
  const fromEnv = process.env.EXPO_PUBLIC_API_URL;
  if (fromEnv) return trimSlash(fromEnv);
  const extra = Constants.expoConfig?.extra as { apiUrl?: string } | undefined;
  if (extra?.apiUrl) return trimSlash(extra.apiUrl);
  if (Platform.OS === 'web' && !__DEV__ && typeof window !== 'undefined') {
    return window.location.origin;
  }
  return DEV_DEFAULT;
}
