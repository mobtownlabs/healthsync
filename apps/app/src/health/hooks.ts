import { useCallback, useEffect, useState, useSyncExternalStore } from 'react';
import { AppState } from 'react-native';

import type { HcRecordType } from './catalog';
import {
  ensureBackgroundSync,
  getHealthConnectState,
  getLiveState,
  phoneHealth,
  subscribeHealthConnect,
  syncHealthConnect,
  type HealthConnectState,
} from './service';

/** Whether a sync is running, and a number that changes whenever the state may have. */
export function useHealthConnectLive() {
  return useSyncExternalStore(subscribeHealthConnect, getLiveState, getLiveState);
}

/** Health Connect's state for the Connections card, reloaded after every sync or change. */
export function useHealthConnectState(): {
  state: HealthConnectState | null;
  running: boolean;
  /** Samples sent so far by the sync that is running. */
  sent: number;
  /** The type it is sending, null before the first batch. */
  sending: HcRecordType | null;
  reload: () => Promise<void>;
} {
  const live = useHealthConnectLive();
  const [state, setState] = useState<HealthConnectState | null>(null);
  const reload = useCallback(async () => {
    setState(await getHealthConnectState());
  }, []);
  useEffect(() => {
    let current = true;
    void getHealthConnectState().then((s) => current && setState(s));
    return () => {
      current = false;
    };
  }, [live.version]);
  return { state, running: live.running, sent: live.sent, sending: live.sending, reload };
}

/**
 * While signed in on a phone with Apple Health or Health Connect: sync when the app opens and each time it comes back to the
 * foreground (at most every 15 minutes, or at once when there is more to send), and keep the background task registered.
 */
export function useHealthConnectAutoSync(signedIn: boolean) {
  useEffect(() => {
    if (!phoneHealth().supported || !signedIn) return;
    void ensureBackgroundSync();
    void syncHealthConnect('open');
    const sub = AppState.addEventListener('change', (next) => {
      if (next === 'active') void syncHealthConnect('open');
    });
    return () => sub.remove();
  }, [signedIn]);
}
