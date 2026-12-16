/**
 * The web build has no dose reminders: a browser tab cannot be counted on to be open when a dose
 * is due. The screens say reminders are not available on this device.
 */
import type { PermissionState, ReminderRequest } from './notifier';

export type { PermissionState, ReminderRequest };

export const CHANNEL_ID = 'dose-reminders';
export const CHANNEL_NAME = 'Dose reminders';
export const available = false;

export async function getPermission(): Promise<PermissionState> {
  return 'unavailable';
}

export async function requestPermission(): Promise<PermissionState> {
  return 'unavailable';
}

export async function ensureChannel(): Promise<void> {}

export async function scheduledIds(): Promise<string[]> {
  return [];
}

export async function cancel(_identifier: string): Promise<void> {}

export async function schedule(_req: ReminderRequest): Promise<void> {}

export function showWhileOpen(): void {}

export function onReminderTapped(_open: (url: string) => void): () => void {
  return () => undefined;
}

export function openSystemSettings(): void {}
