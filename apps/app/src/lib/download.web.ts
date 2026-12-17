import type { Session } from '@/auth/session';
import { apiBaseUrl } from '@/config';

import type { Download } from './download';

/** Fetch a file with the session's token and hand it to the browser as a download. */
export async function downloadFile(session: Session, file: Download): Promise<boolean> {
  const token = await session.accessToken();
  if (!token) throw new Error('Sign in again to download this.');
  const res = await fetch(`${apiBaseUrl()}${file.path}`, {
    headers: { Authorization: `Bearer ${token}` },
  });
  if (!res.ok) throw new Error(`The download failed (${res.status}). Try again.`);
  const url = URL.createObjectURL(await res.blob());
  const a = document.createElement('a');
  a.href = url;
  a.download = file.name;
  document.body.appendChild(a);
  a.click();
  a.remove();
  URL.revokeObjectURL(url);
  return true;
}
