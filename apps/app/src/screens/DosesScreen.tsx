import { useState } from 'react';
import { Pressable, StyleSheet, View } from 'react-native';

import { unwrap } from '@/api/client';
import { errorMessage, useApi } from '@/api/useApi';
import { useAuth } from '@/auth/AuthProvider';
import { DoseList } from '@/components/lists';
import {
  AppText,
  Button,
  Card,
  EmptyState,
  ErrorBanner,
  Notice,
  Screen,
  SectionHeader,
  TextField,
} from '@/components/ui';
import { localNowIso } from '@/lib/format';
import { radius, space, useTheme } from '@/theme';

export default function DosesScreen() {
  const { api, me } = useAuth();
  const theme = useTheme();
  const list = useApi((a) => unwrap(a.GET('/api/v1/doses', { params: { query: { limit: 50 } } })));
  const [drug, setDrug] = useState('');
  const [doseMg, setDoseMg] = useState('');
  const [when, setWhen] = useState(localNowIso());
  const [note, setNote] = useState('');
  const [saving, setSaving] = useState(false);
  const [result, setResult] = useState<{ ok: boolean; message: string } | null>(null);

  const medications = me?.medication_list ?? [];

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
    setSaving(true);
    try {
      const res = await unwrap(
        api.POST('/api/v1/doses', {
          body: { drug: drug.trim(), when: when.trim(), dose_mg: mg, note: note.trim() },
        }),
      );
      // A second dose of the same drug within 6 hours is not stored, and the message says so.
      setResult({ ok: true, message: res.message });
      if (res.logged && !res.duplicate) {
        setNote('');
        setWhen(localNowIso());
        await list.reload();
      }
    } catch (err) {
      setResult({ ok: false, message: errorMessage(err) });
    } finally {
      setSaving(false);
    }
  }

  return (
    <Screen
      title="Doses"
      subtitle="Log a dose. A second dose of the same medication within 6 hours counts as the same dose."
      refreshing={list.refreshing}
      onRefresh={() => list.reload({ refreshing: true })}
    >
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
        <TextField
          label="When"
          value={when}
          onChangeText={setWhen}
          hint="Local time, such as 2026-12-05T08:00."
          autoCapitalize="none"
        />
        <TextField label="Note (optional)" value={note} onChangeText={setNote} />
        {result ? (
          result.ok ? (
            <Notice message={result.message} />
          ) : (
            <ErrorBanner message={result.message} />
          )
        ) : null}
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
