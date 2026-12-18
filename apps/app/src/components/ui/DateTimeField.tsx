import DateTimePicker, { DateTimePickerAndroid } from '@react-native-community/datetimepicker';
import { Platform, Pressable, StyleSheet, View } from 'react-native';

import { dateFromLocalIso, formatDate, formatTime, localNowIso } from '@/lib/format';
import { radius, space, useTheme } from '@/theme';

import { AppText } from './AppText';

export type DateTimeFieldProps = {
  label: string;
  /** Local time as YYYY-MM-DDTHH:MM. On the web it is empty while the date is incomplete. */
  value: string;
  onChange: (value: string) => void;
  /** Ask for a date alone. `value` is then YYYY-MM-DD. */
  dateOnly?: boolean;
};

/** A date and time chosen with the phone's own picker. The web version is DateTimeField.web.tsx. */
export function DateTimeField({ label, value, onChange, dateOnly }: DateTimeFieldProps) {
  const theme = useTheme();
  const date = dateFromLocalIso(dateOnly ? `${value}T12:00` : value);
  const changed = (iso: string) => onChange(dateOnly ? iso.slice(0, 10) : iso);

  /** Android has separate date and time dialogs. Each keeps the half it does not show. */
  function open(mode: 'date' | 'time') {
    DateTimePickerAndroid.open({
      value: date,
      mode,
      is24Hour: false,
      onValueChange: (_event, picked) => {
        const iso = localNowIso(picked);
        const now = localNowIso(date);
        changed(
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
            mode={dateOnly ? 'date' : 'datetime'}
            display="compact"
            value={date}
            accessibilityLabel={label}
            accentColor={theme.series}
            themeVariant={theme.scheme}
            onValueChange={(_event, picked) => changed(localNowIso(picked))}
          />
        ) : (
          <>
            {part('date', formatDate(localNowIso(date)))}
            {dateOnly ? null : part('time', formatTime(localNowIso(date).slice(11)))}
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
