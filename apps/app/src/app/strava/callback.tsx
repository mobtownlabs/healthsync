import { Redirect } from 'expo-router';

/**
 * healthsync://strava/callback. The Connections screen's auth session receives the code and state
 * and finishes the connection, so when the system also opens this link, go back there.
 */
export default function StravaCallback() {
  return <Redirect href="/connections" />;
}
