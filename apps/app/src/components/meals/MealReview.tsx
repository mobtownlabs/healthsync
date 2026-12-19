import { useEffect, useRef, useState } from 'react';
import { AccessibilityInfo, StyleSheet, View } from 'react-native';

import { ApiError } from '@/api/client';
import type { EstimateItem, MealEstimated, MealIn } from '@/api/types';
import { errorMessage } from '@/api/useApi';
import {
  AppText,
  Button,
  DateTimeField,
  ErrorBanner,
  Notice,
  TextField,
  useScrollToTop,
} from '@/components/ui';
import { localNowIso } from '@/lib/format';
import { sameTime } from '@/lib/mealText';
import { nutritionLine } from '@/lib/nutrition';
import { radius, space, useTheme } from '@/theme';

import { MealFoods } from './MealFoods';
import {
  applyAnswer,
  applyFailure,
  bodyFor,
  isBlocked,
  isStale,
  openItem,
  requestFor,
  type Draft,
  type Item,
} from './reviewState';

export type { Draft } from './reviewState';

const TITLE = 'Step 2 of 2: check and save';
const MAX_CARBS_G = 500;

/** The carbs the person typed, when they are a number that can be saved. */
function countedCarbs(text: string): number | null {
  if (!text.trim()) return null;
  const g = Number(text);
  return g >= 0 && g <= MAX_CARBS_G ? g : null;
}

/** A draft from a meal that was just read, with nothing priced yet. */
export const asDraft = (m: {
  description: string;
  when?: string | null;
  time_sure: boolean;
  carbs_g: number | null;
}): Draft => ({
  description: m.description,
  when: m.when ?? localNowIso(),
  sure: m.time_sure,
  carbs: m.carbs_g === null ? '' : String(m.carbs_g),
  foods: null,
});

/**
 * The meals to check, with their foods and calories. Nothing is saved before the person says so,
 * and what is saved is what was shown. Each meal that is saved leaves the list, so trying again
 * after a fault repeats none.
 */
export function MealReview({
  meals,
  estimate,
  onSave,
  onBack,
  title = TITLE,
}: {
  meals: Draft[];
  /** Price meals, in the order given. Throws when no estimate can be made. */
  estimate: (items: EstimateItem[]) => Promise<MealEstimated[]>;
  /** Save these in order, and call `saved` after each. Throws when one is refused. */
  onSave: (bodies: MealIn[], saved: () => void) => Promise<void>;
  onBack: () => void;
  title?: string;
}) {
  const theme = useTheme();
  const scrollToTop = useScrollToTop();
  useEffect(() => {
    scrollToTop();
    // Late, so VoiceOver does not drop it as the focused button unmounts. On the web the live
    // region on the title does this job, because the announcement is a no-op there.
    const timer = setTimeout(() => AccessibilityInfo.announceForAccessibility(title), 100);
    return () => clearTimeout(timer);
  }, [scrollToTop, title]);
  const [items, setItems] = useState<Item[]>(() => meals.map((m, key) => openItem(m, key)));
  const [error, setError] = useState<string | null>(null);
  const [saving, setSaving] = useState(false);
  const change = (key: number, next: Partial<Item>) =>
    setItems((all) => all.map((r) => (r.key === key ? { ...r, ...next } : r)));

  /** Price these meals in one call and put each answer in its place. */
  async function price(todo: Item[]) {
    if (!todo.length) return;
    setItems((all) =>
      all.map((r) => (todo.some((t) => t.key === r.key) ? { ...r, pricing: true } : r)),
    );
    let answers: MealEstimated[] = [];
    let failure: { message: string; code: string | null } | null = null;
    try {
      answers = await estimate(todo.map(requestFor));
    } catch (err) {
      failure = { message: errorMessage(err), code: err instanceof ApiError ? err.code : null };
    }
    setItems((all) =>
      all.map((r) => {
        const at = todo.findIndex((t) => t.key === r.key);
        if (at < 0) return r;
        const sent = todo[at] as Item;
        return failure === null
          ? applyAnswer(r, answers[at], sent)
          : applyFailure(r, failure.message, sent, failure.code);
      }),
    );
  }

  const opened = useRef(false);
  useEffect(() => {
    if (opened.current) return;
    opened.current = true;
    void price(items.filter((i) => i.pricing));
    // Once, on open.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  const busy = saving || items.some((i) => i.pricing);
  const stale = items.some(isStale);
  const blocked = items.some(isBlocked);

  function problem(): string | null {
    if (items.some((i) => !i.description.trim())) return 'Describe each meal in a few words.';
    if (items.some((i) => !i.when)) return 'Choose the date and time of each meal.';
    if (
      items.some((i) => {
        const g = i.carbs.trim() ? Number(i.carbs) : null;
        return g !== null && !(g >= 0 && g <= MAX_CARBS_G);
      })
    )
      return 'Carbs must be a number of grams from 0 to 500.';
    if (sameTime(items.map((i) => i.when)))
      return 'Two of these meals have the same time. Change one, or remove it.';
    return null;
  }

  async function update() {
    const found = problem();
    if (found) return setError(found);
    setError(null);
    await price(items.filter(isStale));
  }

  async function save() {
    const found = problem();
    if (found) return setError(found);
    setError(null);
    setSaving(true);
    try {
      await onSave(items.map(bodyFor), () => setItems((all) => all.slice(1)));
    } catch (err) {
      setError(errorMessage(err));
    } finally {
      setSaving(false);
    }
  }

  return (
    <View
      style={[styles.wrap, { backgroundColor: theme.seriesBand, borderColor: theme.series }]}
      testID="meal-review"
    >
      <AppText variant="heading" accessibilityLiveRegion="polite" aria-live="polite">
        {title}
      </AppText>
      <AppText>Check what was understood, then save.</AppText>
      {items.map((r) => (
        <View key={r.key} style={styles.row} testID={`meal-review-${r.key}`}>
          <TextField
            label="What you ate"
            value={r.description}
            onChangeText={(description) => change(r.key, { description })}
            maxLength={500}
            multiline
          />
          <DateTimeField
            label="When"
            value={r.when}
            onChange={(when) => change(r.key, { when, sure: true })}
          />
          {r.sure ? null : (
            <AppText variant="small" tone="secondary">
              This time is a guess. Change it if it is wrong.
            </AppText>
          )}
          <TextField
            label="Carbs in grams (optional)"
            value={r.carbs}
            onChangeText={(carbs) => change(r.key, { carbs })}
            keyboardType="decimal-pad"
          />
          {r.pricing ? (
            <AppText variant="small" tone="secondary">
              Estimating calories
            </AppText>
          ) : r.failed && !isStale(r) ? (
            <AppText variant="small" tone="secondary">
              {r.failed}
            </AppText>
          ) : null}
          {r.rows.length ? (
            <>
              {r.was ? <AppText variant="small">{`Was ${nutritionLine(r.was)}`}</AppText> : null}
              <MealFoods
                foods={r.rows}
                onChange={(next) => change(r.key, { rows: next })}
                disabled={busy}
                countedCarbs={countedCarbs(r.carbs)}
              />
            </>
          ) : null}
          {isBlocked(r) ? (
            <AppText variant="small" tone="secondary">
              Every food is removed. Undo one, or change the words and update the estimate.
            </AppText>
          ) : null}
          {r.replaced ? (
            <Notice message="Your food changes were replaced by the new estimate." />
          ) : null}
          {items.length > 1 ? (
            <Button
              title="Remove this meal"
              variant="link"
              disabled={busy}
              onPress={() => setItems((all) => all.filter((x) => x.key !== r.key))}
            />
          ) : null}
        </View>
      ))}
      {error ? <ErrorBanner message={error} /> : null}
      <View style={styles.actions}>
        {blocked && !stale ? null : stale ? (
          <Button
            title="Update estimate"
            onPress={() => void update()}
            loading={busy}
            loadingTitle="Estimating calories"
          />
        ) : (
          <Button
            title={items.length === 1 ? '✓ Save meal' : `✓ Save ${items.length} meals`}
            variant="confirm"
            onPress={() => void save()}
            loading={busy}
            loadingTitle={saving ? 'Saving' : 'Estimating calories'}
          />
        )}
        <Button title="Back" variant="secondary" onPress={onBack} disabled={busy} />
      </View>
    </View>
  );
}

const styles = StyleSheet.create({
  wrap: { gap: space.lg, borderWidth: 1, borderRadius: radius.md, padding: space.md },
  row: { gap: space.sm },
  actions: { flexDirection: 'row', flexWrap: 'wrap', alignItems: 'center', gap: space.md },
});
