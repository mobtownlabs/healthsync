import { routeSystemPath } from '@/lib/incomingFile';

/**
 * Expo Router calls this with every URL the system opens the app with. A CSV or PDF sent from
 * Files, Mail or Drive arrives as a file:// or content:// address; it goes to the Upload screen to
 * be confirmed there. Everything else is unchanged.
 */
export function redirectSystemPath({ path }: { path: string; initial: boolean }): string {
  try {
    return routeSystemPath(path);
  } catch {
    return path;
  }
}
