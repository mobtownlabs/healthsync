import { useRef, useState } from 'react';
import { StyleSheet, View } from 'react-native';

import type { EstimateItem, MealEstimated, MealIn, MealRead, MealSuggestion } from '@/api/types';
import { errorMessage } from '@/api/useApi';
import { AppText, Button, DateTimeField, ErrorBanner, Notice, TextField } from '@/components/ui';
import { localNowIso } from '@/lib/format';
import { namesATime } from '@/lib/mealText';
import { space } from '@/theme';

import { MealPhoto } from './MealPhoto';
import { MealReview, asDraft, type Draft } from './MealReview';

/** What the form starts from. All of it is optional. */
export type MealDraft = { description?: string; when?: string; carbsG?: number | null };

/** The most the server takes (meals.py). */
const MAX_DESCRIPTION = 500;
const MAX_CARBS_G = 500;

/**
 * The time of a meal read from a sentence, next to the one in the form. What the words say wins.
 * What they leave open, the day or the whole time, comes from the form when the person set it.
 */
function checkedTime(m: MealRead, when: string, whenSet: boolean, several: boolean) {
  if (!m.when || (whenSet && !several && !m.time_sure && !m.day_said))
    return { when, time_sure: whenSet && !several };
  if (whenSet && !m.day_said) return { when: when.slice(0, 10) + m.when.slice(10) };
  return {};
}

/**
 * Log a meal, or change one. `onSave` throws when the server refuses, and the form says why. With
 * `photo`, Claude can suggest the description from a photo. It fills an empty description only, so
 * nothing the person typed is replaced unless they choose to. With `onSaveAll`, which needs
 * `estimate`, every meal goes through the check before it is saved. With `read`, a description that
 * names a time or several meals is read by Claude first. See `checkedTime` for how a time set by
 * hand counts.
 */
export function MealForm({
  initial,
  photo,
  saveLabel,
  onSave,
  read,
  onSaveAll,
  estimate,
  onCancel,
}: {
  initial?: MealDraft;
  photo?: boolean;
  saveLabel: string;
  onSave: (body: MealIn) => Promise<void>;
  read?: (text: string) => Promise<MealRead[]>;
  onCancel: () => void;
} & (
  | {
      onSaveAll: (bodies: MealIn[], saved: () => void) => Promise<void>;
      /** Prices meals for the check. */
      estimate: (items: EstimateItem[]) => Promise<MealEstimated[]>;
    }
  | { onSaveAll?: undefined; estimate?: undefined }
)) {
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
  const [whenSet, setWhenSet] = useState(false);
  const [found, setFound] = useState<Draft[] | null>(null);
  /** The text that could not be read. Pressing again goes to the check with the time in the form. */
  const [unread, setUnread] = useState<string | null>(null);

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

  /** Whether pressing the main button reads the text with Claude first. */
  const reads =
    !!read && !!onSaveAll && description.trim() !== unread && namesATime(description.trim());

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
    const text = description.trim();
    if (onSaveAll) {
      let meals: MealRead[] = [];
      if (read && reads) {
        try {
          meals = await read(text);
        } catch (err) {
          setUnread(text);
          setError(`${errorMessage(err)} To save it as one meal, check When and press again.`);
          setSaving(false);
          return;
        }
      }
      const several = meals.length > 1;
      setFound(
        meals.length
          ? meals.map((m) =>
              asDraft({
                ...m,
                ...checkedTime(m, when, whenSet, several),
                carbs_g: several ? m.carbs_g : (grams ?? m.carbs_g),
              }),
            )
          : [asDraft({ description: text, when, time_sure: true, carbs_g: grams })],
      );
      setSaving(false);
      return;
    }
    try {
      await onSave({ description: description.trim(), when, carbs_g: grams });
    } catch (err) {
      setError(errorMessage(err));
    } finally {
      setSaving(false);
    }
  }

  // The props union ties onSaveAll and estimate together, but TypeScript needs both checked here.
  if (found && onSaveAll && estimate) {
    return (
      <MealReview
        meals={found}
        estimate={estimate}
        onSave={onSaveAll}
        onBack={() => setFound(null)}
      />
    );
  }

  return (
    <View style={styles.wrap} testID="meal-form">
      {photo ? <MealPhoto onSuggest={suggest} /> : null}
      <TextField
        label="What you ate"
        value={description}
        onChangeText={describe}
        placeholder={read ? 'Eggs and toast at 8, then a latte at 10' : 'Chicken salad with ranch'}
        hint={read ? 'Type it, or use the microphone on your keyboard.' : undefined}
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
      <DateTimeField
        label="When"
        value={when}
        onChange={(next) => {
          setWhen(next);
          setWhenSet(true);
        }}
      />
      <TextField
        label="Carbs in grams (optional)"
        value={carbs}
        onChangeText={setCarbs}
        keyboardType="decimal-pad"
      />
      {error ? <ErrorBanner message={error} /> : null}
      <View style={styles.actions}>
        <Button
          title={onSaveAll ? 'Read meal' : saveLabel}
          onPress={() => void save()}
          loading={saving}
          loadingTitle={reads ? 'Reading your meal' : undefined}
        />
        <Button title="Cancel" variant="secondary" onPress={onCancel} disabled={saving} />
      </View>
    </View>
  );
}

const styles = StyleSheet.create({
  wrap: { gap: space.sm },
  actions: { flexDirection: 'row', flexWrap: 'wrap', alignItems: 'center', gap: space.md },
});
