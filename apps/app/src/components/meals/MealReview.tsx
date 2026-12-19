import { useEffect, useState } from 'react';
import { AccessibilityInfo, StyleSheet, View } from 'react-native';

import type { MealIn, MealRead } from '@/api/types';
import { errorMessage } from '@/api/useApi';
import {
  AppText,
  Button,
  DateTimeField,
  ErrorBanner,
  TextField,
  useScrollToTop,
} from '@/components/ui';
import { localNowIso } from '@/lib/format';
import { sameTime } from '@/lib/mealText';
import { radius, space, useTheme } from '@/theme';

const TITLE = 'Step 2 of 2: check and save';

type Row = { key: number; description: string; when: string; sure: boolean; carbs: string };

/**
 * The meals Claude read out of a sentence, for the person to check. Nothing is saved before they
 * say so. Each meal that is saved leaves the list, so trying again after a fault repeats none.
 */
export function MealReview({
  meals,
  onSave,
  onBack,
}: {
  meals: MealRead[];
  /** Save these in order, and call `saved` after each. Throws when one is refused. */
  onSave: (bodies: MealIn[], saved: () => void) => Promise<void>;
  onBack: () => void;
}) {
  const theme = useTheme();
  const scrollToTop = useScrollToTop();
  useEffect(() => {
    scrollToTop();
    // Late, so VoiceOver does not drop it as the focused button unmounts. On the web the live
    // region on the title does this job, because the announcement is a no-op there.
    const timer = setTimeout(() => AccessibilityInfo.announceForAccessibility(TITLE), 100);
    return () => clearTimeout(timer);
  }, [scrollToTop]);
  const [rows, setRows] = useState<Row[]>(() =>
    meals.map((m, key) => ({
      key,
      description: m.description,
      when: m.when ?? localNowIso(),
      sure: m.time_sure,
      carbs: m.carbs_g === null ? '' : String(m.carbs_g),
    })),
  );
  const [error, setError] = useState<string | null>(null);
  const [saving, setSaving] = useState(false);
  const change = (key: number, next: Partial<Row>) =>
    setRows((all) => all.map((r) => (r.key === key ? { ...r, ...next } : r)));

  async function save() {
    const bodies = rows.map((r) => ({
      description: r.description.trim(),
      when: r.when,
      carbs_g: r.carbs.trim() ? Number(r.carbs) : null,
    }));
    if (bodies.some((b) => !b.description)) return setError('Describe each meal in a few words.');
    if (bodies.some((b) => !b.when)) return setError('Choose the date and time of each meal.');
    if (bodies.some((b) => b.carbs_g !== null && !(b.carbs_g >= 0 && b.carbs_g <= 500)))
      return setError('Carbs must be a number of grams from 0 to 500.');
    if (sameTime(bodies.map((b) => b.when)))
      return setError('Two of these meals have the same time. Change one, or remove it.');
    setError(null);
    setSaving(true);
    try {
      await onSave(bodies, () => setRows((all) => all.slice(1)));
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
        {TITLE}
      </AppText>
      <AppText>Check what was understood, then save.</AppText>
      {rows.map((r) => (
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
          {rows.length > 1 ? (
            <Button
              title="Remove this meal"
              variant="link"
              disabled={saving}
              onPress={() => setRows((all) => all.filter((x) => x.key !== r.key))}
            />
          ) : null}
        </View>
      ))}
      {error ? <ErrorBanner message={error} /> : null}
      <View style={styles.actions}>
        <Button
          title={rows.length === 1 ? '✓ Save meal' : `✓ Save ${rows.length} meals`}
          variant="confirm"
          onPress={() => void save()}
          loading={saving}
          loadingTitle="Saving and estimating calories"
        />
        <Button title="Back" variant="secondary" onPress={onBack} disabled={saving} />
      </View>
    </View>
  );
}

const styles = StyleSheet.create({
  wrap: { gap: space.lg, borderWidth: 1, borderRadius: radius.md, padding: space.md },
  row: { gap: space.sm },
  actions: { flexDirection: 'row', flexWrap: 'wrap', alignItems: 'center', gap: space.md },
});
