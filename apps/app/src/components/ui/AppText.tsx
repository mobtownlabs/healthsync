import { StyleSheet, Text, type TextProps } from 'react-native';

import { type, useTheme } from '@/theme';

export type TextVariant = keyof typeof type;
export type TextTone = 'default' | 'secondary' | 'link' | 'danger' | 'onAccent' | 'onGood';

export function AppText({
  variant = 'body',
  tone = 'default',
  bold,
  style,
  ...rest
}: TextProps & { variant?: TextVariant; tone?: TextTone; bold?: boolean }) {
  const theme = useTheme();
  const color = {
    default: theme.text,
    secondary: theme.textSecondary,
    link: theme.link,
    danger: theme.danger,
    onAccent: theme.onAccent,
    // Dark text on the status green, about 6:1 in both modes.
    onGood: '#191919',
  }[tone];
  const isHeading = variant === 'title' || variant === 'heading' || variant === 'subheading';
  return (
    <Text
      accessibilityRole={variant === 'title' || variant === 'heading' ? 'header' : undefined}
      {...rest}
      style={[
        styles.base,
        {
          color,
          fontSize: type[variant],
          lineHeight: Math.round(type[variant] * 1.35),
          fontWeight: bold || isHeading ? '600' : '400',
        },
        style,
      ]}
    />
  );
}

const styles = StyleSheet.create({
  base: {},
});
