import { Redirect } from 'expo-router';
import { ActivityIndicator, View } from 'react-native';

import { useAuth } from '@/auth/AuthProvider';

/**
 * Where sign-in returns. The auth session (or, on web, the popup and maybeCompleteAuthSession in
 * the root layout) reads the code, so this screen only has to move on.
 */
export default function AuthCallback() {
  const { state } = useAuth();
  if (state === 'signedIn') return <Redirect href="/" />;
  if (state === 'signedOut') return <Redirect href="/welcome" />;
  return (
    <View style={{ flex: 1, alignItems: 'center', justifyContent: 'center' }}>
      <ActivityIndicator accessibilityLabel="Signing in" />
    </View>
  );
}
