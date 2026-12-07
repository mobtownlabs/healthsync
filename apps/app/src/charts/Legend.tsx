import { StyleSheet, View } from 'react-native';

import { AppText } from '@/components/ui';
import { space } from '@/theme';

/** Series names with their line colour. Text stays in the text colour; the swatch carries identity. */
export function Legend({ items }: { items: { name: string; color: string }[] }) {
  return (
    <View style={styles.row} accessibilityLabel={`Legend: ${items.map((i) => i.name).join(', ')}`}>
      {items.map((it) => (
        <View key={it.name} style={styles.key}>
          <View style={[styles.swatch, { backgroundColor: it.color }]} />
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
  swatch: { width: 14, height: 3, borderRadius: 2 },
});
