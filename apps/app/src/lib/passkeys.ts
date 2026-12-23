import * as WebBrowser from 'expo-web-browser';
import { Platform } from 'react-native';

import { unwrap, type ApiClient } from '@/api/client';
import { PASSKEYS_RETURN_URL } from '@/config';

/**
 * Open the website's Passkeys page in the secure browser sheet and wait for it to close.
 *
 * The link is single use and lasts 2 minutes, so it is fetched here at the moment of the tap, never
 * kept and never logged. On iPhone the sheet is private (ephemeral), so the short session it starts
 * does not replace the person's Safari sign-in to the website. On Android it is a Custom Tab, as
 * sign-in uses. Returns 'done' when the page sent the person back with Back to the app, otherwise
 * 'closed'. A failed request throws an ApiError for the screen to show.
 */
export async function openPasskeysPage(api: ApiClient): Promise<'done' | 'closed'> {
  const { url } = await unwrap(api.POST('/api/v1/passkeys/session'));
  const result = await WebBrowser.openAuthSessionAsync(
    url,
    PASSKEYS_RETURN_URL,
    Platform.OS === 'ios' ? { preferEphemeralSession: true } : undefined,
  );
  return result.type === 'success' ? 'done' : 'closed';
}
