import { memoryBackend, type KeyValueBackend } from './tokenStore';

/**
 * Web keeps tokens in memory plus sessionStorage, so a reload stays signed in but closing the tab
 * signs out. Once the server serves the web build from its own origin this can move to an
 * HttpOnly cookie session, and this file is the only place to change.
 */
export function persistentBackend(): KeyValueBackend {
  const storage = typeof window !== 'undefined' ? window.sessionStorage : undefined;
  if (!storage) return memoryBackend();
  return {
    async getItem(key) {
      return storage.getItem(key);
    },
    async setItem(key, value) {
      storage.setItem(key, value);
    },
    async removeItem(key) {
      storage.removeItem(key);
    },
  };
}
