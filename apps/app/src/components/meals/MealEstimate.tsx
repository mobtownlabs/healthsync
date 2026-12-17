import { useState } from 'react';
import { View } from 'react-native';

import type { MealResponse } from '@/api/types';
import { AppText, Button } from '@/components/ui';
import { nutritionLine } from '@/lib/nutrition';

/** A meal's estimated nutrition, and on request each food in it. */
export function MealEstimate({ meal }: { meal: MealResponse }) {
  const [open, setOpen] = useState(false);
  if (meal.est_kcal === null) return null;
  return (
    <View>
      <AppText variant="small">
        {`Estimate: ${nutritionLine({
          kcal: meal.est_kcal,
          carbs_g: meal.est_carbs_g,
          protein_g: meal.est_protein_g,
          fat_g: meal.est_fat_g,
          fiber_g: meal.est_fiber_g,
        })}`}
      </AppText>
      {meal.est_foods.length ? (
        <Button
          title={open ? 'Hide foods' : 'Show each food'}
          variant="link"
          onPress={() => setOpen(!open)}
        />
      ) : null}
      {open
        ? meal.est_foods.map((f, i) => (
            <AppText key={i} variant="small" tone="secondary">
              {`${f.food}${f.amount ? `, ${f.amount}` : ''}: ${nutritionLine(f)}`}
            </AppText>
          ))
        : null}
    </View>
  );
}
