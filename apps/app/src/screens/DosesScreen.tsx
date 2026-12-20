import { useState } from 'react';
import { Pressable, StyleSheet, View } from 'react-native';

import { unwrap, type ApiClient } from '@/api/client';
import type { DoseStatus, ScheduleIn, ScheduleStatus, ScheduleSuggestion } from '@/api/types';
import { errorMessage, useApi } from '@/api/useApi';
import { useAuth } from '@/auth/AuthProvider';
import { DoseCountdownCard, useNow } from '@/components/doses/DoseCountdownCard';
import { ReminderPermission } from '@/components/doses/ReminderPermission';
import { ScheduleEditor } from '@/components/doses/ScheduleEditor';
import { DoseList } from '@/components/lists';
import {
  AppText,
  Button,
  Card,
  DateTimeField,
  EmptyState,
  ErrorBanner,
  Notice,
  Screen,
  SectionHeader,
  TextField,
} from '@/components/ui';
import { confirmAction } from '@/lib/confirm';
import { localNowIso } from '@/lib/format';
import { phoneTimeZone } from '@/lib/phoneZone';
import { syncReminders } from '@/notifications/reminders';
import { radius, space, useTheme } from '@/theme';

type Schedules = {
  status: DoseStatus;
  suggestions: ScheduleSuggestion[];
  loadedAt: number;
};

async function loadSchedules(api: ApiClient): Promise<Schedules> {
  const [status, suggestions] = await Promise.all([
    unwrap(api.GET('/api/v1/doses/status')),
    // Suggestions are a nicety: an older server without them still shows the countdown.
    unwrap(api.GET('/api/v1/schedules/suggestions')).catch(() => [] as ScheduleSuggestion[]),
  ]);
  return { status, suggestions, loadedAt: Date.now() };
}

export default function DosesScreen() {
  const { api, me } = useAuth();
  const theme = useTheme();
  const list = useApi((a) => unwrap(a.GET('/api/v1/doses', { params: { query: { limit: 50 } } })));
  const sched = useApi(loadSchedules);
  const all = useApi((a) => unwrap(a.GET('/api/v1/schedules')));
  const now = useNow();
  const [drug, setDrug] = useState('');
  const [doseMg, setDoseMg] = useState('');
  const [when, setWhen] = useState(localNowIso());
  const [note, setNote] = useState('');
  const [saving, setSaving] = useState(false);
  const [loggingId, setLoggingId] = useState<number | null>(null);
  const [result, setResult] = useState<{ ok: boolean; message: string } | null>(null);
  // Which schedule is open in the editor: an id, 'new', or none.
  const [editing, setEditing] = useState<number | 'new' | null>(null);

  const medications = me?.medication_list ?? [];
  const active = sched.data?.status.schedules ?? [];
  const paused = (all.data ?? []).filter((s) => !s.active);
  const suggestions = sched.data?.suggestions ?? [];

  /** After any change: reload what is shown and reschedule the phone's reminders. */
  async function refreshAll() {
    await Promise.all([list.reload(), sched.reload(), all.reload()]);
    await syncReminders(api).catch(() => undefined);
  }

  async function logDose() {
    setResult(null);
    if (!drug.trim()) {
      setResult({ ok: false, message: 'Enter the medication name.' });
      return;
    }
    const mg = doseMg.trim() ? Number(doseMg) : null;
    if (mg !== null && (Number.isNaN(mg) || mg <= 0)) {
      setResult({ ok: false, message: 'The dose must be a number of milligrams.' });
      return;
    }
    if (!when) {
      setResult({ ok: false, message: 'Choose the date and time of the dose.' });
      return;
    }
    setSaving(true);
    try {
      const res = await unwrap(
        api.POST('/api/v1/doses', {
          body: {
            drug: drug.trim(),
            when,
            dose_mg: mg,
            note: note.trim(),
            timezone: phoneTimeZone(),
          },
        }),
      );
      // A second dose of the same drug within 6 hours is not stored, and the message says so.
      setResult({ ok: true, message: res.message });
      if (res.logged && !res.duplicate) {
        setNote('');
        setWhen(localNowIso());
        await refreshAll();
      }
    } catch (err) {
      setResult({ ok: false, message: errorMessage(err) });
    } finally {
      setSaving(false);
    }
  }

  async function logNow(row: ScheduleStatus) {
    setResult(null);
    setLoggingId(row.id);
    try {
      const res = await unwrap(
        api.POST('/api/v1/doses', {
          body: {
            drug: row.drug,
            when: localNowIso(),
            dose_mg: row.dose_mg,
            note: '',
            timezone: phoneTimeZone(),
          },
        }),
      );
      setResult({ ok: true, message: res.message });
      if (res.logged) await refreshAll();
    } catch (err) {
      setResult({ ok: false, message: errorMessage(err) });
    } finally {
      setLoggingId(null);
    }
  }

  async function saveSchedule(id: number | 'new', body: ScheduleIn) {
    if (id === 'new') {
      await unwrap(api.POST('/api/v1/schedules', { body }));
    } else {
      await unwrap(
        api.PATCH('/api/v1/schedules/{schedule_id}', {
          params: { path: { schedule_id: String(id) } },
          body,
        }),
      );
    }
    setEditing(null);
    setResult({ ok: true, message: `Saved the schedule for ${body.drug}.` });
    await refreshAll();
  }

  async function deleteSchedule(id: number, name: string) {
    const ok = await confirmAction(
      'Delete this schedule?',
      `The countdown and reminders for ${name} stop. Logged doses are kept.`,
      'Delete',
    );
    if (!ok) return;
    try {
      await unwrap(
        api.DELETE('/api/v1/schedules/{schedule_id}', {
          params: { path: { schedule_id: String(id) } },
        }),
      );
      setEditing(null);
      setResult({ ok: true, message: 'Schedule deleted. Logged doses are kept.' });
      await refreshAll();
    } catch (err) {
      setResult({ ok: false, message: errorMessage(err) });
    }
  }

  function editorFor(id: number | 'new') {
    const schedule = id === 'new' ? null : ((all.data ?? []).find((s) => s.id === id) ?? null);
    const suggestion =
      id === 'new'
        ? (suggestions.find((s) => !s.scheduled) ?? null)
        : (suggestions.find((s) => s.drug === schedule?.drug) ?? null);
    return (
      <ScheduleEditor
        key={String(id)}
        schedule={schedule}
        suggestion={suggestion}
        defaultDrug={medications[0]}
        onSave={async (body) => {
          try {
            await saveSchedule(id, body);
          } catch (err) {
            throw new Error(errorMessage(err));
          }
        }}
        onDelete={schedule ? () => deleteSchedule(schedule.id, schedule.drug) : undefined}
        onCancel={() => setEditing(null)}
      />
    );
  }

  return (
    <Screen
      title="Doses"
      subtitle="Countdowns for your schedules, then the dose log."
      refreshing={list.refreshing || sched.refreshing}
      onRefresh={() => {
        void sched.reload({ refreshing: true });
        void all.reload();
        return list.reload({ refreshing: true });
      }}
    >
      {sched.error ? <ErrorBanner message={sched.error} onRetry={() => sched.reload()} /> : null}
      {result ? (
        result.ok ? (
          <Notice message={result.message} />
        ) : (
          <ErrorBanner message={result.message} />
        )
      ) : null}

      {sched.data ? (
        <View style={styles.cards} testID="dose-countdowns">
          {active.map((row) => (
            <DoseCountdownCard
              key={row.id}
              row={row}
              loadedAt={sched.data!.loadedAt}
              now={now}
              onLogNow={() => void logNow(row)}
              logging={loggingId === row.id}
              onEdit={() => setEditing(editing === row.id ? null : row.id)}
            >
              {editing === row.id ? editorFor(row.id) : null}
            </DoseCountdownCard>
          ))}
          {active.length ? (
            <AppText variant="caption" tone="secondary">
              Due shows from an hour before until two hours after the time, then overdue. The next
              time counts from the last dose you logged.
            </AppText>
          ) : null}
          {active.length ? <ReminderPermission /> : null}
          {paused.map((s) => (
            <Card key={s.id}>
              <AppText variant="small" tone="secondary">
                {s.drug}, {s.description.toLowerCase()}, is paused.
              </AppText>
              {editing === s.id ? (
                editorFor(s.id)
              ) : (
                <Button title="Change schedule" variant="link" onPress={() => setEditing(s.id)} />
              )}
            </Card>
          ))}
          {editing === 'new' ? (
            <Card>
              <AppText bold>Add a schedule</AppText>
              <AppText variant="small" tone="secondary">
                A schedule shows a countdown here and on Home, and can remind you on this phone.
              </AppText>
              {editorFor('new')}
            </Card>
          ) : (
            <Button
              title={active.length ? 'Add another schedule' : 'Add a schedule'}
              variant="secondary"
              onPress={() => setEditing('new')}
            />
          )}
        </View>
      ) : null}

      <SectionHeader title="Log a dose" />
      <Card>
        {medications.length ? (
          <View style={styles.chips} accessibilityLabel="Your medications">
            {medications.map((m) => {
              const on = m === drug;
              return (
                <Pressable
                  key={m}
                  onPress={() => setDrug(m)}
                  accessibilityRole="button"
                  accessibilityState={{ selected: on }}
                  style={[
                    styles.chip,
                    {
                      borderColor: on ? theme.series : theme.inputBorder,
                      backgroundColor: on ? theme.series : 'transparent',
                    },
                  ]}
                >
                  <AppText variant="small" tone={on ? 'onAccent' : 'default'}>
                    {m}
                  </AppText>
                </Pressable>
              );
            })}
          </View>
        ) : null}
        <TextField label="Medication" value={drug} onChangeText={setDrug} autoCapitalize="none" />
        <TextField
          label="Dose in mg (optional)"
          value={doseMg}
          onChangeText={setDoseMg}
          keyboardType="decimal-pad"
        />
        <DateTimeField label="When" value={when} onChange={setWhen} />
        <TextField label="Note (optional)" value={note} onChangeText={setNote} />
        <AppText variant="caption" tone="secondary">
          A second dose of the same medication within 6 hours counts as the same dose.
        </AppText>
        <Button title="Log dose" onPress={logDose} loading={saving} />
      </Card>

      <SectionHeader title="Logged doses" />
      {list.error ? <ErrorBanner message={list.error} onRetry={() => list.reload()} /> : null}
      {list.data ? (
        list.data.length ? (
          <DoseList doses={list.data} />
        ) : (
          <EmptyState title="No doses logged" message="Doses you log here appear in this list." />
        )
      ) : null}
    </Screen>
  );
}

const styles = StyleSheet.create({
  cards: { gap: space.md },
  chips: { flexDirection: 'row', flexWrap: 'wrap', gap: space.sm },
  chip: {
    borderWidth: 1,
    borderRadius: radius.pill,
    paddingHorizontal: space.md,
    paddingVertical: space.xs,
    minHeight: 36,
    justifyContent: 'center',
  },
});
