import {
  NATIVE_AUTH_REDIRECT,
  OURA_RETURN_URL,
  PASSKEYS_RETURN_URL,
  STRAVA_RETURN_URL,
} from '@/config';

/* eslint-disable @typescript-eslint/no-require-imports */
const { existsSync, readFileSync } = require('fs');
const LAYOUT = (require as unknown as { resolve: (p: string) => string }).resolve('../app/_layout');
/* eslint-enable @typescript-eslint/no-require-imports */

const APP = LAYOUT.replace(/_layout\.tsx$/, '');

/**
 * The system also opens each sign-in return link in the app itself. Without a screen for it,
 * Expo Router shows "Unmatched Route" over the app, even though the sign-in worked.
 */
describe('return links', () => {
  it.each([NATIVE_AUTH_REDIRECT, OURA_RETURN_URL, STRAVA_RETURN_URL, PASSKEYS_RETURN_URL])(
    '%s has a screen and is in the stack',
    (url) => {
      const path = url.replace(/^healthsync:\/\//, '');
      expect(existsSync(`${APP}${path}.tsx`)).toBe(true);
      expect(readFileSync(LAYOUT, 'utf8')).toContain(`name="${path}"`);
    },
  );
});
