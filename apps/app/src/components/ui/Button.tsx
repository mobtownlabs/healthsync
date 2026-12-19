import { ActivityIndicator, Pressable, StyleSheet } from 'react-native';

import { radius, space, status, useTheme } from '@/theme';

import { AppText } from './AppText';

export type ButtonVariant = 'primary' | 'secondary' | 'danger' | 'confirm' | 'link';

export function Button({
  title,
  onPress,
  variant = 'primary',
  disabled,
  loading,
  loadingTitle,
  accessibilityHint,
  testID,
}: {
  title: string;
  onPress: () => void;
  variant?: ButtonVariant;
  disabled?: boolean;
  loading?: boolean;
  /** Shown beside the spinner, for work long enough to wonder about. */
  loadingTitle?: string;
  accessibilityHint?: string;
  testID?: string;
}) {
  const theme = useTheme();
  const inactive = disabled || loading;
  const background =
    variant === 'primary'
      ? theme.series
      : variant === 'danger'
        ? status.critical
        : variant === 'confirm'
          ? status.good
          : 'transparent';
  const border = variant === 'secondary' ? theme.inputBorder : background;
  const tone =
    variant === 'confirm'
      ? 'onGood'
      : variant === 'primary' || variant === 'danger'
        ? 'onAccent'
        : 'link';
  return (
    <Pressable
      testID={testID}
      onPress={onPress}
      disabled={inactive}
      accessibilityRole={variant === 'link' ? 'link' : 'button'}
      accessibilityState={{ disabled: !!inactive, busy: !!loading }}
      accessibilityLabel={loading ? (loadingTitle ?? title) : undefined}
      accessibilityHint={accessibilityHint}
      hitSlop={variant === 'link' ? 8 : undefined}
      style={({ pressed }) => [
        variant === 'link' ? styles.link : styles.button,
        variant !== 'link' && { backgroundColor: background, borderColor: border },
        (pressed || inactive) && { opacity: inactive ? 0.5 : 0.75 },
      ]}
    >
      {loading ? (
        <>
          <ActivityIndicator
            color={
              tone === 'onGood' ? '#191919' : tone === 'onAccent' ? theme.onAccent : theme.link
            }
          />
          {loadingTitle ? (
            <AppText tone={tone} bold>
              {loadingTitle}
            </AppText>
          ) : null}
        </>
      ) : (
        <AppText tone={tone} bold={variant !== 'link'} style={variant === 'link' && styles.under}>
          {title}
        </AppText>
      )}
    </Pressable>
  );
}

const styles = StyleSheet.create({
  button: {
    flexDirection: 'row',
    gap: space.sm,
    minHeight: 44,
    paddingHorizontal: space.lg,
    paddingVertical: space.sm,
    borderRadius: radius.sm,
    borderWidth: 1,
    alignItems: 'center',
    justifyContent: 'center',
  },
  link: { paddingVertical: space.xs },
  under: { textDecorationLine: 'underline' },
});
