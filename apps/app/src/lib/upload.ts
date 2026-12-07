import { Platform } from 'react-native';

import { ApiError, OFFLINE_MESSAGE, SIGNED_OUT_MESSAGE, toApiError } from '@/api/client';
import type { components } from '@/api/schema';
import type { Session } from '@/auth/session';

export type UploadResult = components['schemas']['UploadResult'];
export type UploadKind = 'auto' | 'clarity_csv' | 'clarity_pdf' | 'labs_csv';

/** A file ready to send, from the picker, a drop on the web page or another app. */
export type UploadFile = {
  /** file:// or content:// on phones. On the web, a blob or data address (unused when `file` is set). */
  uri: string;
  name: string;
  mimeType?: string | null;
  size?: number | null;
  /** The browser's File, on the web. */
  file?: Blob | null;
};

/** The server's "same file again" summary starts like this (src/healthsync/uploads.py). */
export function isRepeatMessage(message: string | null | undefined): boolean {
  return !!message && message.startsWith('Same file as');
}

function mimeFor(file: UploadFile): string {
  if (file.mimeType) return file.mimeType;
  return /\.pdf$/i.test(file.name) ? 'application/pdf' : 'text/csv';
}

function formData(file: UploadFile, kind: UploadKind): FormData {
  const body = new FormData();
  body.append('kind', kind);
  if (Platform.OS === 'web' && file.file) {
    body.append('file', file.file, file.name);
  } else {
    // React Native reads the file from its address while sending.
    body.append('file', { uri: file.uri, name: file.name, type: mimeFor(file) } as unknown as Blob);
  }
  return body;
}

type Answer = { status: number; body: unknown };

function post(
  url: string,
  token: string | null,
  body: FormData,
  onProgress?: (fraction: number) => void,
): Promise<Answer> {
  return new Promise((resolve, reject) => {
    const xhr = new XMLHttpRequest();
    xhr.open('POST', url);
    xhr.setRequestHeader('Accept', 'application/json');
    if (token) xhr.setRequestHeader('Authorization', `Bearer ${token}`);
    if (onProgress && xhr.upload) {
      xhr.upload.onprogress = (e) => {
        if (e.lengthComputable && e.total > 0) onProgress(Math.min(1, e.loaded / e.total));
      };
    }
    xhr.onload = () => {
      let parsed: unknown = null;
      try {
        parsed = xhr.responseText ? JSON.parse(xhr.responseText) : null;
      } catch {
        parsed = null;
      }
      resolve({ status: xhr.status, body: parsed });
    };
    xhr.onerror = () => reject(new ApiError(OFFLINE_MESSAGE, 0, 'offline'));
    xhr.ontimeout = xhr.onerror;
    xhr.send(body);
  });
}

/**
 * POST /api/v1/uploads with upload progress (fetch has none, so this uses XMLHttpRequest). Like the
 * API client, a 401 refreshes the token once and retries; if that fails the session ends.
 *
 * Resolves with the server's answer, ok false included (an import that failed is still an answer
 * with a message to show). Rejects with an ApiError for refusals such as a file that is too large.
 */
export async function sendUpload({
  baseUrl,
  session,
  file,
  kind = 'auto',
  onProgress,
}: {
  baseUrl: string;
  session: Pick<Session, 'accessToken' | 'refresh' | 'expire'>;
  file: UploadFile;
  kind?: UploadKind;
  onProgress?: (fraction: number) => void;
}): Promise<UploadResult> {
  const url = `${baseUrl}/api/v1/uploads`;
  const token = await session.accessToken();
  let answer = await post(url, token, formData(file, kind), onProgress);
  if (answer.status === 401) {
    if (!token) {
      await session.expire();
      throw new ApiError(SIGNED_OUT_MESSAGE, 401, 'unauthorized');
    }
    const refreshed = await session.refresh();
    if (refreshed !== 'refreshed') throw toApiError(401, answer.body);
    answer = await post(url, await session.accessToken(), formData(file, kind), onProgress);
    if (answer.status === 401) await session.expire();
  }
  if (answer.status < 200 || answer.status >= 300) throw toApiError(answer.status, answer.body);
  const result = answer.body as UploadResult | null;
  if (!result || typeof result.ok !== 'boolean') {
    throw new ApiError('The server sent an answer the app could not read.', answer.status, 'bad');
  }
  return result;
}

/** Remove the copy iOS puts in the app's Inbox when a file is opened in healthsync. */
export async function discardInboxCopy(uri: string): Promise<void> {
  if (Platform.OS !== 'ios' || !uri.startsWith('file://') || !uri.includes('/Inbox/')) return;
  try {
    const { File } = await import('expo-file-system');
    const copy = new File(uri);
    if (copy.exists) copy.delete();
  } catch {
    // Leaving the copy behind is harmless; iOS removes it with the app.
  }
}
