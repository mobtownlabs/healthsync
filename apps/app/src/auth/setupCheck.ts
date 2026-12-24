import { getHealthConnectState, phoneHealth } from '@/health/service';

/**
 * Whether this phone could read Apple Health or Health Connect and has not been connected. After a
 * sign-in to an account that finished setup, this alone reopens the walkthrough, as on a new phone.
 * Optional connections such as Oura, Garmin or an AI assistant do not; the Home card offers them. Phone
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
