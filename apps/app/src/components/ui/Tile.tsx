import { Pressable, StyleSheet, View } from 'react-native';

import { radius, space, useTheme } from '@/theme';

import { AppText } from './AppText';

/** A small card with a label, a large value and optional detail lines. Pressable when it links. */
export function Tile({
  label,
  value,
  children,
  onPress,
  accessibilityLabel,
  testID,
}: {
  label: string;
  value: string;
  children?: React.ReactNode;
  onPress?: () => void;
  accessibilityLabel?: string;
  testID?: string;
}) {
  const theme = useTheme();
  const body = (
    <>
      <AppText variant="small" tone="secondary" numberOfLines={2}>
        {label}
      </AppText>
      <AppText variant="heading" numberOfLines={1} adjustsFontSizeToFit>
        {value}
      </AppText>
      {children ? <View style={styles.detail}>{children}</View> : null}
    </>
  );
  const style = [styles.tile, { backgroundColor: theme.surface, borderColor: theme.border }];
  if (!onPress) {
    return (
      <View style={style} testID={testID} accessible accessibilityLabel={accessibilityLabel}>
        {body}
      </View>
    );
  }
  return (
    <Pressable
      testID={testID}
      onPress={onPress}
      accessibilityRole="button"
      accessibilityLabel={accessibilityLabel}
      style={({ pressed }) => [style, pressed && { opacity: 0.75 }]}
    >
      {body}
    </Pressable>
  );
}

const styles = StyleSheet.create({
  tile: {
    flexGrow: 1,
    flexBasis: 150,
    minWidth: 130,
    // Tiles on a short last row keep their size instead of stretching across the screen.
    maxWidth: 280,
    borderWidth: StyleSheet.hairlineWidth * 2,
    borderRadius: radius.md,
    padding: space.md,
    gap: space.xs,
  },
  detail: { gap: space.xs },
});
