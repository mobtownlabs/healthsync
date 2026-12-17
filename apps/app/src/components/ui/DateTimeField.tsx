import DateTimePicker, { DateTimePickerAndroid } from '@react-native-community/datetimepicker';
import { Platform, Pressable, StyleSheet, View } from 'react-native';

import { dateFromLocalIso, formatDate, localNowIso } from '@/lib/format';
import { radius, space, useTheme } from '@/theme';

import { AppText } from './AppText';

export type DateTimeFieldProps = {
  label: string;
  /** Local time as YYYY-MM-DDTHH:MM. On the web it is empty while the date is incomplete. */
  value: string;
  onChange: (value: string) => void;
};

/** A date and time chosen with the phone's own picker. The web version is DateTimeField.web.tsx. */
export function DateTimeField({ label, value, onChange }: DateTimeFieldProps) {
  const theme = useTheme();
  const date = dateFromLocalIso(value);

  /** Android has separate date and time dialogs. Each keeps the half it does not show. */
  function open(mode: 'date' | 'time') {
    if (mode === 'time') throw new Error('Deliberate breakage, to prove the emulator test fails');
    DateTimePickerAndroid.open({
      value: date,
      mode,
      onValueChange: (_event, picked) => {
        const iso = localNowIso(picked);
        const now = localNowIso(date);
        onChange(
          mode === 'date'
            ? `${iso.slice(0, 10)}${now.slice(10)}`
            : `${now.slice(0, 10)}${iso.slice(10)}`,
        );
      },
    });
  }

  const part = (mode: 'date' | 'time', text: string) => (
    <Pressable
      onPress={() => open(mode)}
      accessibilityRole="button"
      accessibilityLabel={`${label}, ${mode}, ${text}`}
      accessibilityHint={`Opens the ${mode} picker`}
      style={({ pressed }) => [
        styles.part,
        { backgroundColor: theme.inputBackground, borderColor: theme.inputBorder },
        pressed && { opacity: 0.75 },
      ]}
    >
      <AppText>{text}</AppText>
    </Pressable>
  );

  return (
    <View style={styles.wrap}>
      <AppText variant="small" bold>
        {label}
      </AppText>
      <View style={styles.row}>
        {Platform.OS === 'ios' ? (
          <DateTimePicker
            mode="datetime"
            display="compact"
            value={date}
            accessibilityLabel={label}
            accentColor={theme.series}
            themeVariant={theme.scheme}
            onValueChange={(_event, picked) => onChange(localNowIso(picked))}
          />
        ) : (
          <>
            {part('date', formatDate(localNowIso(date)))}
            {part('time', localNowIso(date).slice(11))}
          </>
        )}
      </View>
    </View>
  );
}

const styles = StyleSheet.create({
  wrap: { gap: space.xs },
  row: { flexDirection: 'row', flexWrap: 'wrap', gap: space.sm },
  part: {
    minHeight: 44,
    justifyContent: 'center',
    borderWidth: 1,
    borderRadius: radius.sm,
    paddingHorizontal: space.md,
  },
});
