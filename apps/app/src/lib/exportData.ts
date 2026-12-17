import { Platform } from 'react-native';

import type { Session } from '@/auth/session';

import { downloadFile } from './download';
import { localNowIso } from './format';

/** Download everything stored for the account as a zip, to save or share. */
export async function exportMyData(session: Session): Promise<string> {
  const name = `healthsync-export-${localNowIso().slice(0, 10)}.zip`;
  const shared = await downloadFile(session, {
    path: '/api/v1/me/export',
    name,
    mimeType: 'application/zip',
    uti: 'public.zip-archive',
    dialogTitle: 'Save your healthsync export',
  });
  if (Platform.OS === 'web') return 'Your export has downloaded.';
  return shared
    ? 'Your export is ready. Choose where to save it.'
    : `Your export was saved as ${name}.`;
}
