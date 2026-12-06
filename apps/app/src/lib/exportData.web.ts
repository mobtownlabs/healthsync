import type { Session } from '@/auth/session';
import { apiBaseUrl } from '@/config';

import { localNowIso } from './format';

/** Fetch GET /api/v1/me/export and hand it to the browser as a download. */
export async function exportMyData(session: Session): Promise<string> {
  const token = await session.accessToken();
  if (!token) throw new Error('Sign in again to export your data.');
  const res = await fetch(`${apiBaseUrl()}/api/v1/me/export`, {
    headers: { Authorization: `Bearer ${token}` },
  });
  if (!res.ok) throw new Error(`The export failed (${res.status}). Try again.`);
  const blob = await res.blob();
  const url = URL.createObjectURL(blob);
  const a = document.createElement('a');
  a.href = url;
  a.download = `healthsync-export-${localNowIso().slice(0, 10)}.zip`;
  document.body.appendChild(a);
  a.click();
  a.remove();
  URL.revokeObjectURL(url);
  return 'Your export has downloaded.';
}
