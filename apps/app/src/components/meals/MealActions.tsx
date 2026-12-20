import { useState } from 'react';
import { StyleSheet, View } from 'react-native';

import type {
  EstimateItem,
  MealEstimated,
  MealFood,
  MealIn,
  MealPatch,
  MealResponse,
} from '@/api/types';
import { ApiError } from '@/api/client';
import { errorMessage } from '@/api/useApi';
import { AppText, Button, ErrorBanner, TextField } from '@/components/ui';
import { totals } from '@/lib/foods';
import { space } from '@/theme';

import { MealReview, type Draft } from './MealReview';
import { failureText, NO_ESTIMATE } from './reviewState';

/** What can be done to a meal logged here. */
export type MealMode = 'edit' | 'add' | 'redo';

/** The title of a check for a meal that is already saved. */
export const CHANGE_TITLE = 'Check and save';

const MAX_DESCRIPTION = 500;

/** The words the Add field can still take, after the meal's own and the ", " that joins them. */
const roomToAdd = (m: MealResponse) => MAX_DESCRIPTION - m.description.length - 2;

/** A change to a meal. The time is the one shown, so no time zone is sent. */
export const toPatch = (body: MealIn): MealPatch => ({
  description: body.description,
  when: body.when ?? null,
  carbs_g: body.carbs_g ?? null,
  timezone: null,
  ...(body.foods === undefined ? {} : { foods: body.foods }),
});

const base = (m: MealResponse) => ({
  description: m.description,
  when: m.ts.slice(0, 16),
  sure: true,
  carbs: m.carbs_g === null ? '' : String(m.carbs_g),
  existing: true,
});

/** The total the meal has now, or null when it has no estimate. */
const wasOf = (m: MealResponse) =>
  m.est_kcal === null
    ? null
    : {
        kcal: m.est_kcal,
        carbs_g: m.est_carbs_g ?? 0,
        protein_g: m.est_protein_g ?? 0,
        fat_g: m.est_fat_g ?? 0,
        fiber_g: m.est_fiber_g ?? 0,
      };

/** The meal as it is, with its saved foods. An older meal with none opens asking for an estimate. */
export const editDraft = (m: MealResponse): Draft =>
  m.est_foods.length
    ? { ...base(m), foods: m.est_foods }
    : { ...base(m), foods: [], needsEstimate: true };

/** The meal's own words, priced again on open, next to the total it has now. If that fails it keeps its foods. */
export const redoDraft = (m: MealResponse): Draft => ({
  ...base(m),
  foods: null,
  was: wasOf(m),
  fallback: m.est_foods,
});

/** The meal with more words. With saved foods the new ones are added to them, otherwise all are priced. */
export const addDraft = (m: MealResponse, added: string, foods: MealFood[] | null): Draft => ({
  ...base(m),
  description: `${m.description}, ${added}`,
  foods: foods === null ? null : [...m.est_foods, ...foods],
  was: foods === null ? undefined : (wasOf(m) ?? totals(m.est_foods)),
});

/** The meal with more words that could not be priced. It is saved without foods and estimated later. */
export const addFailedDraft = (m: MealResponse, added: string, failed: string): Draft => ({
  ...base(m),
  description: `${m.description}, ${added}`,
  foods: [],
  failed,
});

/**
 * The buttons under one meal logged here, and whatever one of them opens, below them. The buttons
 * stay while something is open, so another can be pressed. `mode` and `setMode` are the card's, so
 * only one meal has anything open at a time. `onSave` throws when the server refuses, and the check
 * says why.
 */
export function MealActions({
  meal,
  mode,
  setMode,
  estimate,
  onSave,
  onDelete,
}: {
  meal: MealResponse;
  mode: MealMode | null;
  setMode: (mode: MealMode | null) => void;
  estimate: (items: EstimateItem[]) => Promise<MealEstimated[]>;
  onSave: (body: MealPatch) => Promise<void>;
  onDelete: (meal: MealResponse) => void;
}) {
  const close = () => setMode(null);
  const save = async (bodies: MealIn[], saved: () => void) => {
    await onSave(toPatch(bodies[0] as MealIn));
    saved();
  };
  return (
    <View style={styles.field}>
      <View style={styles.actions}>
        <Button title="Edit" variant="link" onPress={() => setMode('edit')} />
        <Button title="Add to this meal" variant="link" onPress={() => setMode('add')} />
        <Button title="Redo estimate" variant="link" onPress={() => setMode('redo')} />
        <Button title="Delete" variant="link" onPress={() => onDelete(meal)} />
      </View>
      {mode === 'edit' || mode === 'redo' ? (
        <MealReview
          key={mode}
          title={CHANGE_TITLE}
          meals={[mode === 'edit' ? editDraft(meal) : redoDraft(meal)]}
          estimate={estimate}
          onSave={save}
          onBack={close}
        />
      ) : null}
      {mode === 'add' ? (
        <AddToMeal meal={meal} estimate={estimate} onSave={save} onCancel={close} />
      ) : null}
    </View>
  );
}

/** Asks what else was eaten, prices only that, then opens the check with the whole meal. */
function AddToMeal({
  meal,
  estimate,
  onSave,
  onCancel,
}: {
  meal: MealResponse;
  estimate: (items: EstimateItem[]) => Promise<MealEstimated[]>;
  onSave: (bodies: MealIn[], saved: () => void) => Promise<void>;
  onCancel: () => void;
}) {
  const [text, setText] = useState('');
  const [error, setError] = useState<string | null>(null);
  const [reading, setReading] = useState(false);
  const [draft, setDraft] = useState<Draft | null>(null);

  async function read() {
    const added = text.trim();
    if (!added) return setError('Say what else you had.');
    setError(null);
    if (!meal.est_foods.length) {
      // Nothing saved to add to, so the old and new words are priced together when the check opens.
      return setDraft(addDraft(meal, added, null));
    }
    setReading(true);
    try {
      const [answer] = await estimate([{ description: added }]);
      // With nothing priced, the check still opens, and the whole meal is estimated after saving.
      setDraft(
        answer?.foods.length
          ? addDraft(meal, added, answer.foods)
          : addFailedDraft(meal, added, NO_ESTIMATE),
      );
    } catch (err) {
      const code = err instanceof ApiError ? err.code : null;
      setDraft(addFailedDraft(meal, added, failureText(errorMessage(err), code, false)));
    } finally {
      setReading(false);
    }
  }

  if (draft) {
    return (
      <MealReview
        title={CHANGE_TITLE}
        meals={[draft]}
        estimate={estimate}
        onSave={onSave}
        onBack={() => setDraft(null)}
      />
    );
  }
  if (roomToAdd(meal) < 1) {
    return (
      <View style={styles.field}>
        <AppText variant="small">This meal is full. Use Edit to change it.</AppText>
        <View style={styles.actions}>
          <Button title="Cancel" variant="secondary" onPress={onCancel} />
        </View>
      </View>
    );
  }
  return (
    <View style={styles.field}>
      <TextField
        label="What else did you have?"
        value={text}
        onChangeText={setText}
        maxLength={roomToAdd(meal)}
        multiline
      />
      {error ? <ErrorBanner message={error} /> : null}
      <AppText variant="small" tone="secondary">
        It is added to this meal. You check it before it is saved.
      </AppText>
      <View style={styles.actions}>
        <Button
          title="Read meal"
          onPress={() => void read()}
          loading={reading}
          loadingTitle="Estimating calories"
        />
        <Button title="Cancel" variant="secondary" onPress={onCancel} disabled={reading} />
      </View>
    </View>
  );
}

const styles = StyleSheet.create({
  actions: { flexDirection: 'row', flexWrap: 'wrap', alignItems: 'center', gap: space.md },
  field: { gap: space.sm },
});
