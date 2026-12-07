import { useSyncExternalStore } from 'react';

/**
 * A file another app sent to healthsync ("Open in healthsync" on iOS, Open with or Share on
 * Android). It waits here until the person uploads it or puts it aside on the Upload screen, so it
 * also survives signing in first. Nothing is uploaded without the person confirming.
 */
export type IncomingFile = {
  /** file:// on iOS (a copy in the app's Inbox), content:// or file:// on Android. */
  uri: string;
  /** A best guess from the address. The server checks the content, not the name. */
  name: string;
};

let pending: IncomingFile | null = null;
const listeners = new Set<() => void>();

function emit() {
  for (const listener of listeners) listener();
}

export function setIncomingFile(file: IncomingFile | null) {
  pending = file;
  emit();
}

export function getIncomingFile(): IncomingFile | null {
  return pending;
}

export function clearIncomingFile() {
  setIncomingFile(null);
}

function subscribe(listener: () => void) {
  listeners.add(listener);
  return () => {
    listeners.delete(listener);
  };
}

/** The file waiting to be confirmed, or null. */
export function useIncomingFile(): IncomingFile | null {
  return useSyncExternalStore(subscribe, getIncomingFile, getIncomingFile);
}

const FILE_SCHEMES = /^(file|content):\/\//i;

/** A readable name from a file or content address, such as "export.csv". */
export function nameFromUri(uri: string): string {
  const path = uri.split(/[?#]/)[0] ?? '';
  let last = path.split('/').pop() ?? '';
  try {
    last = decodeURIComponent(last);
  } catch {
    // Keep it as it is when it is not valid percent encoding.
  }
  // Android document ids look like "primary:Download/export.csv" once decoded.
  last = last.split(/[/:]/).pop() ?? '';
  return last.trim() || 'Shared file';
}

/** The incoming file a system URL names, or null when it is an ordinary link. */
export function fileFromUrl(url: string | null | undefined): IncomingFile | null {
  if (!url || !FILE_SCHEMES.test(url)) return null;
  return { uri: url, name: nameFromUri(url) };
}

/**
 * Where the app goes when the system opens it with a URL. File addresses wait for confirmation on
 * the Upload screen; every other link (sign-in and Oura callbacks, deep links) goes on unchanged.
 * Used by src/app/+native-intent.tsx.
 */
export function routeSystemPath(path: string): string {
  const file = fileFromUrl(path);
  if (!file) return path;
  setIncomingFile(file);
  return '/upload';
}
