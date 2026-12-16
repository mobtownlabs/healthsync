import { useState } from 'react';
import { StyleSheet, View } from 'react-native';
import Svg, { Path } from 'react-native-svg';

import { useAuth } from '@/auth/AuthProvider';
import { AppText, Button, ErrorBanner, Screen } from '@/components/ui';
import { brand, space } from '@/theme';

function Logo() {
  return (
    <View aria-hidden>
      <Svg width={56} height={56} viewBox="0 0 100 100">
        <Path
          fill={brand}
          d="M33.5 10a5 5 0 0 1 5-5h23a5 5 0 0 1 5 5v23.5H90a5 5 0 0 1 5 5v23a5 5 0 0 1-5 5H66.5V90a5 5 0 0 1-5 5h-23a5 5 0 0 1-5-5V66.5H10a5 5 0 0 1-5-5v-23a5 5 0 0 1 5-5h23.5z"
        />
      </Svg>
    </View>
  );
}

/** What a signed-out person sees. The footer carries the copyright and the legal links. */
export default function WelcomeScreen() {
  const { signIn } = useAuth();
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  async function start() {
    setError(null);
    setBusy(true);
    try {
      const result = await signIn();
      if (!result.ok && !result.cancelled) setError(result.message);
    } finally {
      setBusy(false);
    }
  }

  return (
    <Screen>
      <View style={styles.narrow}>
        <View style={styles.hero}>
          <Logo />
          <AppText variant="title">healthsync</AppText>
          <AppText tone="secondary" style={styles.center}>
            Your Oura, Garmin and glucose data in one place, and in Claude.
          </AppText>
        </View>
        {error ? <ErrorBanner message={error} /> : null}
        <Button title="Sign in" onPress={start} loading={busy} testID="sign-in" />
        <AppText variant="small" tone="secondary" style={styles.center}>
          Sign in with your healthsync email and password. New accounts start from an invite link.
        </AppText>
      </View>
    </Screen>
  );
}

const styles = StyleSheet.create({
  // A sign-in column, not a full-width banner, on large screens.
  narrow: { width: '100%', maxWidth: 480, alignSelf: 'center', gap: space.md },
  hero: { alignItems: 'center', gap: space.md, marginTop: space.xxl, marginBottom: space.lg },
  center: { textAlign: 'center' },
});
