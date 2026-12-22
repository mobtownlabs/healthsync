import { StyleSheet, View } from 'react-native';

import { AppText } from '@/components/ui';
import { space } from '@/theme';

export type LegendItem = {
  name: string;
  color: string;
  /** A line (the default), a shaded area or a dot marker. */
  kind?: 'line' | 'area' | 'dot';
  /** For an area, how strongly it is shaded. */
  opacity?: number;
};

/** Series names with their line colour. Text stays in the text colour; the swatch carries identity. */
export function Legend({ items, testID }: { items: LegendItem[]; testID?: string }) {
  return (
    <View
      style={styles.row}
      testID={testID}
      accessibilityLabel={`Legend: ${items.map((i) => i.name).join(', ')}`}
    >
      {items.map((it) => (
        <View key={it.name} style={styles.key}>
          <View
            style={[
              styles[it.kind ?? 'line'],
              { backgroundColor: it.color, opacity: it.kind === 'area' ? (it.opacity ?? 0.3) : 1 },
            ]}
          />
          <AppText variant="caption" tone="secondary">
            {it.name}
          </AppText>
        </View>
      ))}
    </View>
  );
}

const styles = StyleSheet.create({
  row: { flexDirection: 'row', flexWrap: 'wrap', columnGap: 14, rowGap: space.xs },
  key: { flexDirection: 'row', alignItems: 'center', gap: 6 },
  line: { width: 14, height: 3, borderRadius: 2 },
  area: { width: 12, height: 12, borderRadius: 2 },
  dot: { width: 10, height: 10, borderRadius: 5 },
});
