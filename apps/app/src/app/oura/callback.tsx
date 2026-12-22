import { CallbackReturn } from '@/components/connections/CallbackReturn';

/**
 * healthsync://oura/callback. The connect card's auth session receives the code and state and
 * finishes the connection, so when the system also opens this link, go back to where it started.
 */
export default function OuraCallback() {
  return <CallbackReturn />;
}
