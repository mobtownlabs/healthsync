import { Link } from 'expo-router';
import { StyleSheet, View } from 'react-native';

import { COPYRIGHT } from '@/config';
import { space } from '@/theme';

import { AppText } from './AppText';

/** The copyright and the legal links, at the foot of every screen. */
export function Footer() {
  return (
    <View style={styles.footer} accessibilityRole="none">
      <AppText variant="caption" tone="secondary">
        {COPYRIGHT}
      </AppText>
      <AppText variant="caption" tone="secondary">
        No guarantee of data security or HIPAA compliance. Use at your own risk.
      </AppText>
      <View style={styles.links}>
        <Link href="/legal/terms">
          <AppText variant="caption" tone="link">
            Terms
          </AppText>
        </Link>
        <Link href="/legal/privacy">
          <AppText variant="caption" tone="link">
            Privacy
          </AppText>
        </Link>
        <Link href="/legal/disclaimer">
          <AppText variant="caption" tone="link">
            Disclaimer
          </AppText>
        </Link>
      </View>
    </View>
  );
}

const styles = StyleSheet.create({
  footer: { marginTop: space.xxl, gap: space.xs, paddingBottom: space.lg },
  links: { flexDirection: 'row', gap: space.lg, flexWrap: 'wrap' },
});
