import { useState } from 'react';
import { StyleSheet, View } from 'react-native';

import type { MealIn } from '@/api/types';
import { errorMessage } from '@/api/useApi';
import { Button, DateTimeField, ErrorBanner, TextField } from '@/components/ui';
import { localNowIso } from '@/lib/format';
import { space } from '@/theme';

/** What the form starts from. All of it is optional, so a photo could fill just the description. */
export type MealDraft = { description?: string; when?: string; carbsG?: number | null };

/** The most the server takes (meals.py). */
const MAX_DESCRIPTION = 500;
const MAX_CARBS_G = 500;

/** Log a meal, or change one. `onSave` throws when the server refuses, and the form says why. */
export function MealForm({
  initial,
  saveLabel,
  onSave,
  onCancel,
}: {
  initial?: MealDraft;
  saveLabel: string;
  onSave: (body: MealIn) => Promise<void>;
  onCancel: () => void;
}) {
  const [description, setDescription] = useState(initial?.description ?? '');
  const [when, setWhen] = useState(() => initial?.when ?? localNowIso());
  const [carbs, setCarbs] = useState(
    initial?.carbsG === null || initial?.carbsG === undefined ? '' : String(initial.carbsG),
  );
  const [error, setError] = useState<string | null>(null);
  const [saving, setSaving] = useState(false);

  async function save() {
    const grams = carbs.trim() ? Number(carbs) : null;
    if (!description.trim()) {
      setError('Describe the meal in a few words.');
      return;
    }
    if (!when) {
      setError('Choose the date and time of the meal.');
      return;
    }
    if (grams !== null && !(grams >= 0 && grams <= MAX_CARBS_G)) {
      setError(`Carbs must be a number of grams from 0 to ${MAX_CARBS_G}.`);
      return;
    }
    setError(null);
    setSaving(true);
    try {
      await onSave({ description: description.trim(), when, carbs_g: grams });
    } catch (err) {
      setError(errorMessage(err));
    } finally {
      setSaving(false);
    }
  }

  return (
    <View style={styles.wrap} testID="meal-form">
      <TextField
        label="What you ate"
        value={description}
        onChangeText={setDescription}
        placeholder="Chicken salad with ranch"
        maxLength={MAX_DESCRIPTION}
        multiline
      />
      <DateTimeField label="When" value={when} onChange={setWhen} />
      <TextField
        label="Carbs in grams (optional)"
        value={carbs}
        onChangeText={setCarbs}
        keyboardType="decimal-pad"
      />
      {error ? <ErrorBanner message={error} /> : null}
      <View style={styles.actions}>
        <Button title={saveLabel} onPress={() => void save()} loading={saving} />
        <Button title="Cancel" variant="secondary" onPress={onCancel} disabled={saving} />
      </View>
    </View>
  );
}

const styles = StyleSheet.create({
  wrap: { gap: space.sm },
  actions: { flexDirection: 'row', flexWrap: 'wrap', alignItems: 'center', gap: space.md },
});
