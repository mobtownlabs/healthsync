import { unwrap, type ApiClient } from '@/api/client';
import type { SetupStatus } from '@/api/types';
import { getHealthConnectState, phoneHealth } from '@/health/service';

/**
 * Whether this phone could read Apple Health or Health Connect and has not been connected. Phone
 * health is per phone, so the account's own setup status cannot say. False on the web, and when
 * the phone cannot tell.
 */
export async function phoneHealthMissing(): Promise<boolean> {
  if (!phoneHealth().supported) return false;
  try {
    const state = await getHealthConnectState();
    return state.availability === 'available' && !state.enabled;
  } catch {
    return false;
  }
}

/**
 * After a sign-in, whether the walkthrough should open: a step of the account's setup is missing,
 * or this phone has not connected its health data. When the server cannot be asked, no.
 */
export async function setupWantedAfterSignIn(
  api: ApiClient,
  phoneMissing: () => Promise<boolean> = phoneHealthMissing,
): Promise<boolean> {
  const [status, phone] = await Promise.all([
    (unwrap(api.GET('/api/v1/setup')) as Promise<SetupStatus>).catch(() => null),
    phoneMissing(),
  ]);
  if (!status) return phone;
  return phone || status.items.some((item) => !item.done);
}
