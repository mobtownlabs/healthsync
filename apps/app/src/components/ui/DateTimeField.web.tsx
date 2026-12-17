import { useId } from 'react';
import { StyleSheet, View } from 'react-native';

import { radius, space, type, useTheme } from '@/theme';

import { AppText } from './AppText';
import type { DateTimeFieldProps } from './DateTimeField';

/** A date and time chosen with the browser's own picker. */
export function DateTimeField({ label, value, onChange, dateOnly }: DateTimeFieldProps) {
  const theme = useTheme();
  const id = useId();
  return (
    <View style={styles.wrap}>
      <AppText variant="small" bold nativeID={id}>
        {label}
      </AppText>
      <input
        type={dateOnly ? 'date' : 'datetime-local'}
        aria-labelledby={id}
        value={value}
        // A browser may add seconds, which POST /doses does not need.
        onChange={(e) => onChange(e.target.value.slice(0, 16))}
        style={{
          boxSizing: 'border-box',
          width: '100%',
          minHeight: 44,
          padding: `${space.sm}px ${space.md}px`,
          border: `1px solid ${theme.inputBorder}`,
          borderRadius: radius.sm,
          font: 'inherit',
          fontFamily: 'system-ui, sans-serif',
          fontSize: type.body,
          color: theme.text,
          backgroundColor: theme.inputBackground,
          colorScheme: theme.scheme,
        }}
      />
    </View>
  );
}

const styles = StyleSheet.create({ wrap: { gap: space.xs } });
