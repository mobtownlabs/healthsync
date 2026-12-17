import { StyleSheet, View } from 'react-native';

import { radius, space, useTheme } from '@/theme';

import { AppText } from './AppText';
import { Button } from './Button';

export type Feedback = { ok: boolean; message: string } | null;

/** The outcome of an action, as a Notice or an ErrorBanner. */
export function FeedbackBanner({ value }: { value: Feedback }) {
  if (!value) return null;
  return value.ok ? <Notice message={value.message} /> : <ErrorBanner message={value.message} />;
}

/** An error the person can read, with a retry when one makes sense. */
export function ErrorBanner({ message, onRetry }: { message: string; onRetry?: () => void }) {
  const theme = useTheme();
  return (
    <View
      style={[styles.banner, { backgroundColor: theme.problemBackground }]}
      // The emulator test fails on any screen that shows one (scripts/android-e2e).
      testID="error-banner"
      accessibilityRole="alert"
      accessibilityLiveRegion="assertive"
    >
      <AppText variant="small">{message}</AppText>
      {onRetry ? <Button title="Try again" variant="link" onPress={onRetry} /> : null}
    </View>
  );
}

/** A confirmation, such as "Dose logged." */
export function Notice({ message }: { message: string }) {
  const theme = useTheme();
  return (
    <View
      style={[styles.banner, { backgroundColor: theme.noticeBackground }]}
      accessibilityLiveRegion="polite"
    >
      <AppText variant="small">{message}</AppText>
    </View>
  );
}

export function EmptyState({
  title,
  message,
  action,
}: {
  title: string;
  message?: string;
  action?: React.ReactNode;
}) {
  return (
    <View style={styles.empty}>
      <AppText variant="subheading">{title}</AppText>
      {message ? (
        <AppText variant="small" tone="secondary" style={styles.center}>
          {message}
        </AppText>
      ) : null}
      {action}
    </View>
  );
}

const styles = StyleSheet.create({
  banner: { borderRadius: radius.sm, padding: space.md, gap: space.xs },
  empty: { alignItems: 'center', gap: space.sm, paddingVertical: space.xl },
  center: { textAlign: 'center' },
});
