import { CallbackReturn } from '@/components/connections/CallbackReturn';

/**
 * healthsync://passkeys/done. The Passkeys page's Back to the app link. The auth session closes on
 * it, and when the system also opens the link in the app, go back to Profile.
 */
export default function PasskeysDone() {
  return <CallbackReturn fallback="/profile" />;
}
