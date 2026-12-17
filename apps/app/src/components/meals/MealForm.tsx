import { useRef, useState } from 'react';
import { StyleSheet, View } from 'react-native';

import type { MealIn, MealSuggestion } from '@/api/types';
import { errorMessage } from '@/api/useApi';
import { AppText, Button, DateTimeField, ErrorBanner, Notice, TextField } from '@/components/ui';
import { localNowIso } from '@/lib/format';
import { space } from '@/theme';

import { MealPhoto } from './MealPhoto';

/** What the form starts from. All of it is optional. */
export type MealDraft = { description?: string; when?: string; carbsG?: number | null };

/** The most the server takes (meals.py). */
const MAX_DESCRIPTION = 500;
const MAX_CARBS_G = 500;

/**
 * Log a meal, or change one. `onSave` throws when the server refuses, and the form says why. With
 * `photo`, Claude can suggest the description from a photo. It fills an empty description only, so
 * nothing the person typed is replaced unless they choose to.
 */
export function MealForm({
  initial,
  photo,
  saveLabel,
  onSave,
  onCancel,
}: {
  initial?: MealDraft;
  photo?: boolean;
  saveLabel: string;
  onSave: (body: MealIn) => Promise<void>;
  onCancel: () => void;
}) {
  const [description, setDescription] = useState(initial?.description ?? '');
  const [when, setWhen] = useState(() => initial?.when ?? localNowIso());
  const [carbs, setCarbs] = useState(
    initial?.carbsG === null || initial?.carbsG === undefined ? '' : String(initial.carbsG),
  );
  const [suggestion, setSuggestion] = useState<(MealSuggestion & { used: boolean }) | null>(null);
  /** The description as it is now, for a suggestion that arrives while the person types. */
  const typed = useRef(initial?.description ?? '');
  const [error, setError] = useState<string | null>(null);
  const [saving, setSaving] = useState(false);

  function describe(text: string) {
    typed.current = text;
    setDescription(text);
  }

  function suggest(next: MealSuggestion) {
    const before = typed.current.trim();
    // Text left as an earlier photo filled it in is not the person's own, so a new photo replaces it.
    const used = !before || (!!suggestion?.used && before === suggestion.description);
    if (used) describe(next.description);
    setSuggestion({ ...next, used });
  }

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
      {photo ? <MealPhoto onSuggest={suggest} /> : null}
      <TextField
        label="What you ate"
        value={description}
        onChangeText={describe}
        placeholder="Chicken salad with ranch"
        maxLength={MAX_DESCRIPTION}
        multiline
      />
      {suggestion?.used ? (
        <Notice
          message={`Filled in from your photo. Check it and change anything that is wrong.${suggestion.note ? ` ${suggestion.note}` : ''}`}
        />
      ) : suggestion ? (
        <View style={styles.wrap} testID="meal-suggestion">
          <AppText variant="small" tone="secondary">
            From your photo. What you typed was kept.
          </AppText>
          <AppText>{suggestion.description}</AppText>
          {suggestion.note ? <AppText variant="small">{suggestion.note}</AppText> : null}
          <Button
            title="Use this description"
            variant="link"
            onPress={() => {
              describe(suggestion.description);
              setSuggestion({ ...suggestion, used: true });
            }}
          />
        </View>
      ) : null}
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
