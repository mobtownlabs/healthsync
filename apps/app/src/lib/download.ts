import { File, Paths } from 'expo-file-system';
import * as Sharing from 'expo-sharing';

import type { Session } from '@/auth/session';
import { apiBaseUrl } from '@/config';

export type Download = {
  /** Path under the API's base URL, for example /api/v1/me/export. */
  path: string;
  /** The file's name in the cache. A new download of the same name replaces the last one. */
  name: string;
  mimeType: string;
  /** Apple's type identifier, for the share sheet on iPhone. */
  uti: string;
  dialogTitle: string;
};

/**
 * Download a file to the cache and open the share sheet to save or send it. Returns true when the
 * share sheet opened. The web version (download.web.ts) hands the file to the browser.
 */
export async function downloadFile(session: Session, file: Download): Promise<boolean> {
  const token = await session.accessToken();
  if (!token) throw new Error('Sign in again to download this.');
  const dest = new File(Paths.cache, file.name);
  if (dest.exists) dest.delete();
  const saved = await File.downloadFileAsync(`${apiBaseUrl()}${file.path}`, dest, {
    headers: { Authorization: `Bearer ${token}` },
  });
  if (!(await Sharing.isAvailableAsync())) return false;
  await Sharing.shareAsync(saved.uri, {
    mimeType: file.mimeType,
    UTI: file.uti,
    dialogTitle: file.dialogTitle,
  });
  return true;
}
