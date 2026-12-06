import * as SecureStore from 'expo-secure-store';

import type { KeyValueBackend } from './tokenStore';

/** iOS keychain or Android keystore, readable only after the device is first unlocked. */
export function persistentBackend(): KeyValueBackend {
  const options: SecureStore.SecureStoreOptions = {
    keychainAccessible: SecureStore.AFTER_FIRST_UNLOCK_THIS_DEVICE_ONLY,
  };
  return {
    getItem: (key) => SecureStore.getItemAsync(key, options),
    setItem: (key, value) => SecureStore.setItemAsync(key, value, options),
    removeItem: (key) => SecureStore.deleteItemAsync(key, options),
  };
}
