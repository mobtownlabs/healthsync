import { useState } from 'react';
import { Pressable, StyleSheet, Switch, View } from 'react-native';

import type { Schedule, ScheduleIn, ScheduleSuggestion } from '@/api/types';
import { AppText, Button, ChoiceChips, ErrorBanner, TextField } from '@/components/ui';
import { radius, space, useTheme } from '@/theme';

type Pattern = ScheduleIn['pattern'];

export const WEEKDAYS = [
  'Monday',
  'Tuesday',
  'Wednesday',
  'Thursday',
  'Friday',
  'Saturday',
  'Sunday',
];

const PATTERNS: { value: Pattern; label: string }[] = [
  { value: 'daily', label: 'Every day' },
  { value: 'every_n_days', label: 'Every N days' },
  { value: 'weekly', label: 'Every week' },
];

export const HEADS_UP: { minutes: number; label: string }[] = [
  { minutes: 15, label: '15 minutes' },
  { minutes: 60, label: '1 hour' },
  { minutes: 180, label: '3 hours' },
  { minutes: 720, label: '12 hours' },
  { minutes: 1440, label: '1 day' },
];

const OVERDUE: { value: string; label: string }[] = [
  { value: '', label: 'None' },
  { value: '1', label: '1 hour after' },
  { value: '4', label: '4 hours after' },
  { value: '12', label: '12 hours after' },
  { value: '24', label: '1 day after' },
];

type Form = {
  drug: string;
  pattern: Pattern;
  everyN: string;
  weekday: string;
  time: string;
  doseMg: string;
  remindBefore: number[];
  overdue: string;
  showName: boolean;
  active: boolean;
};

function formFrom(s: Schedule | null, drug = ''): Form {
  return {
    drug: s?.drug ?? drug,
    pattern: s?.pattern ?? 'daily',
    everyN: s?.every_n_days ? String(s.every_n_days) : '',
    weekday: s?.weekday !== null && s?.weekday !== undefined ? String(s.weekday) : '6',
    time: s?.time_of_day ?? '08:00',
    doseMg: s?.dose_mg !== null && s?.dose_mg !== undefined ? String(s.dose_mg) : '',
    remindBefore: s?.remind_before ?? [60],
    overdue: s === null ? '4' : s.overdue_after_hours === null ? '' : String(s.overdue_after_hours),
    showName: s?.show_name ?? false,
    active: s?.active ?? true,
  };
}

/** The request body for a form, or a sentence saying what to fix. */
export function bodyFor(f: Form): ScheduleIn | string {
  if (!f.drug.trim()) return 'Enter the medication name.';
  const time = /^(\d{1,2}):(\d{2})$/.exec(f.time.trim());
  if (!time || Number(time[1]) > 23 || Number(time[2]) > 59) {
    return 'Enter the time as hours and minutes, such as 08:00 or 20:30.';
  }
  const everyN = Number(f.everyN);
  if (f.pattern === 'every_n_days' && (!Number.isInteger(everyN) || everyN < 1 || everyN > 90)) {
    return 'Every N days needs a whole number from 1 to 90.';
  }
  const mg = f.doseMg.trim() ? Number(f.doseMg) : null;
  if (mg !== null && (Number.isNaN(mg) || mg < 0))
    return 'The dose must be a number of milligrams.';
  return {
    drug: f.drug.trim(),
    pattern: f.pattern,
    every_n_days: f.pattern === 'every_n_days' ? everyN : null,
    weekday: f.pattern === 'weekly' ? Number(f.weekday) : null,
    time_of_day: `${(time[1] ?? '').padStart(2, '0')}:${time[2] ?? '00'}`,
    dose_mg: mg,
    remind_before: [...f.remindBefore].sort((a, b) => b - a),
    overdue_after_hours: f.overdue ? Number(f.overdue) : null,
    show_name: f.showName,
    active: f.active,
    notes: '',
  };
}

/** Add or change a schedule. With a suggestion, "Use suggested schedule" fills the form from it. */
export function ScheduleEditor({
  schedule,
  suggestion,
  defaultDrug,
  onSave,
  onDelete,
  onCancel,
}: {
  schedule: Schedule | null;
  suggestion?: ScheduleSuggestion | null;
  defaultDrug?: string;
  onSave: (body: ScheduleIn) => Promise<void>;
  onDelete?: () => Promise<void>;
  onCancel: () => void;
}) {
  const theme = useTheme();
  const [form, setForm] = useState<Form>(() => formFrom(schedule, defaultDrug));
  const [error, setError] = useState<string | null>(null);
  const [saving, setSaving] = useState(false);
  const set = (patch: Partial<Form>) => setForm((f) => ({ ...f, ...patch }));

  function applySuggestion(s: ScheduleSuggestion) {
    set({
      drug: s.drug,
      pattern: s.pattern,
      everyN: s.every_n_days ? String(s.every_n_days) : '',
      weekday: s.weekday !== null ? String(s.weekday) : form.weekday,
      time: s.time_of_day,
      doseMg: s.dose_mg !== null ? String(s.dose_mg) : form.doseMg,
    });
  }

  async function save() {
    const body = bodyFor(form);
    if (typeof body === 'string') {
      setError(body);
      return;
    }
    setError(null);
    setSaving(true);
    try {
      await onSave(body);
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Could not save the schedule.');
    } finally {
      setSaving(false);
    }
  }

  function toggleHeadsUp(m: number) {
    set({
      remindBefore: form.remindBefore.includes(m)
        ? form.remindBefore.filter((x) => x !== m)
        : [...form.remindBefore, m],
    });
  }

  return (
    <View style={styles.wrap} testID="schedule-editor">
      {suggestion ? (
        <View style={[styles.suggestion, { backgroundColor: theme.noticeBackground }]}>
          <AppText variant="small">
            Suggested from your last {suggestion.based_on_doses} doses of {suggestion.drug},{' '}
            {suggestion.description.toLowerCase()}
            {suggestion.dose_mg !== null ? `, ${suggestion.dose_mg} mg` : ''}.
          </AppText>
          <Button
            title="Use suggested schedule"
            variant="secondary"
            onPress={() => applySuggestion(suggestion)}
          />
        </View>
      ) : null}
      <TextField
        label="Medication"
        value={form.drug}
        onChangeText={(drug) => set({ drug })}
        autoCapitalize="none"
      />
      <AppText variant="small" bold>
        Repeats
      </AppText>
      <ChoiceChips
        label="Repeats"
        options={PATTERNS}
        value={form.pattern}
        onChange={(pattern) => set({ pattern })}
      />
      {form.pattern === 'every_n_days' ? (
        <TextField
          label="Every how many days"
          value={form.everyN}
          onChangeText={(everyN) => set({ everyN })}
          keyboardType="number-pad"
        />
      ) : null}
      {form.pattern === 'weekly' ? (
        <>
          <AppText variant="small" bold>
            Weekday
          </AppText>
          <ChoiceChips
            label="Weekday"
            options={WEEKDAYS.map((d, i) => ({ value: String(i), label: d.slice(0, 3) }))}
            value={form.weekday}
            onChange={(weekday) => set({ weekday })}
          />
        </>
      ) : null}
      <TextField
        label="Time"
        value={form.time}
        onChangeText={(time) => set({ time })}
        hint="24-hour time in your profile's time zone, such as 08:00."
        autoCapitalize="none"
      />
      <TextField
        label="Dose in mg (optional)"
        value={form.doseMg}
        onChangeText={(doseMg) => set({ doseMg })}
        keyboardType="decimal-pad"
      />
      <AppText variant="small" bold>
        Remind me before
      </AppText>
      <View style={styles.chips} accessibilityLabel="Remind me before">
        {HEADS_UP.map((h) => {
          const on = form.remindBefore.includes(h.minutes);
          return (
            <Pressable
              key={h.minutes}
              onPress={() => toggleHeadsUp(h.minutes)}
              accessibilityRole="checkbox"
              accessibilityState={{ checked: on }}
              accessibilityLabel={`${h.label} before`}
              style={[
                styles.chip,
                {
                  borderColor: on ? theme.series : theme.inputBorder,
                  backgroundColor: on ? theme.series : 'transparent',
                },
              ]}
            >
              <AppText variant="small" tone={on ? 'onAccent' : 'default'}>
                {h.label}
              </AppText>
            </Pressable>
          );
        })}
      </View>
      <AppText variant="small" bold>
        If I have not logged it
      </AppText>
      <ChoiceChips
        label="Overdue reminder"
        options={OVERDUE}
        value={OVERDUE.some((o) => o.value === form.overdue) ? form.overdue : ''}
        onChange={(overdue) => set({ overdue })}
      />
      <View style={styles.switchRow}>
        <AppText style={styles.grow}>Show the medication name in notifications</AppText>
        <Switch
          value={form.showName}
          onValueChange={(showName) => set({ showName })}
          accessibilityLabel="Show the medication name in notifications"
        />
      </View>
      {schedule ? (
        <View style={styles.switchRow}>
          <AppText style={styles.grow}>Active</AppText>
          <Switch
            value={form.active}
            onValueChange={(active) => set({ active })}
            accessibilityLabel="Active"
          />
        </View>
      ) : null}
      {error ? <ErrorBanner message={error} /> : null}
      <View style={styles.actions}>
        <Button
          title={schedule ? 'Save schedule' : 'Add schedule'}
          onPress={() => void save()}
          loading={saving}
        />
        <Button title="Cancel" variant="secondary" onPress={onCancel} />
        {onDelete ? (
          <Button title="Delete schedule" variant="link" onPress={() => void onDelete()} />
        ) : null}
      </View>
    </View>
  );
}

const styles = StyleSheet.create({
  wrap: { gap: space.sm },
  suggestion: { borderRadius: radius.sm, padding: space.md, gap: space.sm },
  chips: { flexDirection: 'row', flexWrap: 'wrap', gap: space.sm },
  chip: {
    borderWidth: 1,
    borderRadius: radius.pill,
    paddingHorizontal: space.md,
    paddingVertical: space.xs,
    minHeight: 36,
    justifyContent: 'center',
  },
  switchRow: { flexDirection: 'row', alignItems: 'center', gap: space.md, minHeight: 44 },
  grow: { flex: 1 },
  actions: { flexDirection: 'row', flexWrap: 'wrap', alignItems: 'center', gap: space.md },
});
