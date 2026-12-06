import { File, Paths } from 'expo-file-system';
import * as Sharing from 'expo-sharing';

import type { Session } from '@/auth/session';
import { apiBaseUrl } from '@/config';

import { localNowIso } from './format';

/** Download GET /api/v1/me/export to the cache and open the share sheet to save it. */
export async function exportMyData(session: Session): Promise<string> {
  const token = await session.accessToken();
  if (!token) throw new Error('Sign in again to export your data.');
  const name = `healthsync-export-${localNowIso().slice(0, 10)}.zip`;
  const dest = new File(Paths.cache, name);
  if (dest.exists) dest.delete();
  const file = await File.downloadFileAsync(`${apiBaseUrl()}/api/v1/me/export`, dest, {
    headers: { Authorization: `Bearer ${token}` },
  });
  if (await Sharing.isAvailableAsync()) {
    await Sharing.shareAsync(file.uri, {
      mimeType: 'application/zip',
      UTI: 'public.zip-archive',
      dialogTitle: 'Save your healthsync export',
    });
    return 'Your export is ready. Choose where to save it.';
  }
  return `Your export was saved as ${name}.`;
}
