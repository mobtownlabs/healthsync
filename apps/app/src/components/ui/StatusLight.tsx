import { StyleSheet, View } from 'react-native';

import { space, statusColor } from '@/theme';

import { AppText } from './AppText';

/**
 * A traffic light with its text label. The colour is never the only signal: the label is always
 * shown and read out, as on the website.
 */
export function StatusLight({
  level,
  label,
  prefix,
}: {
  /** ok, stale, error or off (the API's Light levels), or good, warning, critical. */
  level: string | null | undefined;
  label: string;
  /** Read before the label by screen readers, for example the source name. */
  prefix?: string;
}) {
  const color = statusColor(level);
  return (
    <View
      style={styles.row}
      accessible
      accessibilityRole="text"
      accessibilityLabel={prefix ? `${prefix}, ${label}` : label}
    >
      <View style={[styles.halo, { backgroundColor: `${color}33` }]}>
        <View style={[styles.dot, { backgroundColor: color }]} />
      </View>
      <AppText variant="small" bold style={styles.label}>
        {label}
      </AppText>
    </View>
  );
}

const styles = StyleSheet.create({
  row: { flexDirection: 'row', alignItems: 'center', gap: space.sm, flexShrink: 1 },
  // Long labels wrap beside the dot instead of pushing past the edge.
  label: { flexShrink: 1 },
  halo: {
    width: 17,
    height: 17,
    borderRadius: 9,
    alignItems: 'center',
    justifyContent: 'center',
  },
  dot: { width: 11, height: 11, borderRadius: 6 },
});
