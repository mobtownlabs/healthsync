import { StyleSheet, View } from 'react-native';

import { AppText } from '@/components/ui/AppText';
import { TextField } from '@/components/ui/TextField';
import type { FeetInches } from '@/lib/height';
import { space } from '@/theme';

/** Height in two boxes, feet and inches. */
export function HeightField({
  value,
  onChange,
}: {
  value: FeetInches;
  onChange: (value: FeetInches) => void;
}) {
  return (
    <View style={styles.wrap}>
      <AppText variant="small" bold>
        Height
      </AppText>
      <View style={styles.row}>
        <View style={styles.box}>
          <TextField
            label="Feet"
            value={value.feet}
            onChangeText={(feet) => onChange({ ...value, feet })}
            keyboardType="number-pad"
          />
        </View>
        <View style={styles.box}>
          <TextField
            label="Inches"
            value={value.inches}
            onChangeText={(inches) => onChange({ ...value, inches })}
            keyboardType="decimal-pad"
          />
        </View>
      </View>
    </View>
  );
}

const styles = StyleSheet.create({
  wrap: { gap: space.xs },
  row: { flexDirection: 'row', gap: space.md },
  box: { flex: 1, maxWidth: 140 },
});
