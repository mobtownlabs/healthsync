import { fireEvent, render, screen } from '@testing-library/react-native';
import { useState } from 'react';
import { StyleSheet } from 'react-native';

import type { MealFood } from '@/api/types';
import { MealFoods, rowsFrom, type FoodRow } from '@/components/meals/MealFoods';

const food = (name: string, amount: string, kcal: number, p: number, c: number): MealFood => ({
  food: name,
  amount,
  kcal,
  protein_g: p,
  carbs_g: c,
  fat_g: 0,
  fiber_g: 0,
});

const FOODS = [
  food('Scrambled eggs', '2 large', 180, 12, 1),
  food('Sourdough toast', '1 slice', 160, 5, 33),
  food('Butter', '1 tbsp', 100, 0, 0),
  food('Latte', '12 oz', 180, 9, 14),
];

/** Holds the rows like the check does, and reports each change. */
async function setup(foods = FOODS, onChange = jest.fn()) {
  function Host() {
    const [rows, setRows] = useState<FoodRow[]>(rowsFrom(foods));
    return (
      <MealFoods
        foods={rows}
        onChange={(next) => {
          onChange(next);
          setRows(next);
        }}
      />
    );
  }
  await render(<Host />);
  return onChange;
}

describe('MealFoods', () => {
  it('a row shows its name, calories, protein and carbs', async () => {
    await setup();
    expect(screen.getByText('Sourdough toast')).toBeTruthy();
    expect(screen.getByText('160 cal')).toBeTruthy();
    expect(screen.getByText('5 g protein · 33 g carbs')).toBeTruthy();
  });

  it('shows the meal total of the foods', async () => {
    await setup();
    expect(screen.getByText('Meal total')).toBeTruthy();
    expect(screen.getByText(/^620 calories/)).toBeTruthy();
  });

  it('the total uses the counted carbs when there are some, and the foods keep theirs', async () => {
    await render(<MealFoods foods={rowsFrom(FOODS)} onChange={jest.fn()} countedCarbs={33} />);
    expect(
      screen.getByText('620 calories, 33 g carbs (counted), 26 g protein, 0 g fat, 0 g fiber'),
    ).toBeTruthy();
    expect(screen.getByText('5 g protein · 33 g carbs')).toBeTruthy();
    expect(screen.getByText('12 g protein · 1 g carbs')).toBeTruthy();
  });

  it('✕ removes a food and Undo brings it back', async () => {
    await setup();
    await fireEvent.press(screen.getByLabelText('Remove Butter'));
    expect(screen.getByText('Butter removed')).toBeTruthy();
    expect(screen.getByText(/^520 calories/)).toBeTruthy();
    await fireEvent.press(screen.getByLabelText('Undo removing Butter'));
    expect(screen.queryByText('Butter removed')).toBeNull();
    expect(screen.getByText(/^620 calories/)).toBeTruthy();
  });

  it('+ on a typed amount steps the number and keeps the food not priced', async () => {
    await setup();
    await fireEvent.changeText(screen.getByLabelText('Amount of Sourdough toast'), '3 slices');
    await fireEvent.press(screen.getByLabelText('More Sourdough toast'));
    expect(screen.getByDisplayValue('4 slices')).toBeTruthy();
    expect(screen.getByText('not priced')).toBeTruthy();
  });

  it('the buttons are 44 by 44 and the amount has a fixed width', async () => {
    await setup();
    const box = (label: string) => StyleSheet.flatten(screen.getByLabelText(label).props.style);
    for (const label of ['Remove Butter', 'Less Butter', 'More Butter'])
      expect(box(label)).toMatchObject({ width: 44, height: 44 });
    expect(StyleSheet.flatten(screen.getByLabelText('Amount of Butter').props.style).width).toBe(
      112,
    );
    await fireEvent.press(screen.getByLabelText('Remove Butter'));
    expect(box('Undo removing Butter').minHeight).toBe(44);
  });

  it('+ doubles a slice of toast at once', async () => {
    const onChange = await setup();
    await fireEvent.press(screen.getByLabelText('More Sourdough toast'));
    expect(screen.getByDisplayValue('2 slices')).toBeTruthy();
    expect(screen.getByText('320 cal')).toBeTruthy();
    const row = onChange.mock.calls[0][0].find((r: FoodRow) => r.food === 'Sourdough toast');
    expect(row.priced).toBe(true);
  });

  it('− and + scale from the food as it was priced, with no drift', async () => {
    await setup();
    for (let i = 0; i < 3; i++) await fireEvent.press(screen.getByLabelText('More Butter'));
    for (let i = 0; i < 3; i++) await fireEvent.press(screen.getByLabelText('Less Butter'));
    expect(screen.getByDisplayValue('1 tbsp')).toBeTruthy();
    expect(screen.getByText('100 cal')).toBeTruthy();
  });

  it('typing an amount marks the food not priced', async () => {
    const onChange = await setup();
    await fireEvent.changeText(screen.getByLabelText('Amount of Latte'), '16 oz, oat milk');
    expect(screen.getByText('not priced')).toBeTruthy();
    const row = onChange.mock.calls.at(-1)[0].find((r: FoodRow) => r.food === 'Latte');
    expect(row.priced).toBe(false);
    expect(row.amount).toBe('16 oz, oat milk');
    // The total still counts only the priced foods.
    expect(screen.getByText(/^440 calories/)).toBeTruthy();
  });

  it('a text amount has no − or +', async () => {
    await setup([food('Trail mix', 'a handful', 150, 4, 12)]);
    expect(screen.queryByLabelText('More Trail mix')).toBeNull();
    expect(screen.queryByLabelText('Less Trail mix')).toBeNull();
  });

  it('keeps both step slots when the typed amount has no number', async () => {
    await setup([food('Rice', '1 cup', 100, 2, 22)]);
    await fireEvent.changeText(screen.getByLabelText('Amount of Rice'), '');
    expect(screen.queryByLabelText('Less Rice')).toBeNull();
    const slots = screen.getByLabelText('Amount of Rice').parent?.children ?? [];
    expect(slots).toHaveLength(3);
    for (const slot of [slots[0], slots[2]]) {
      const style = StyleSheet.flatten(
        (slot as unknown as { props: { style: object } }).props.style,
      );
      expect(style).toMatchObject({ width: 44, height: 44, opacity: 0 });
    }
  });

  it('has no − at half a unit', async () => {
    await setup([food('Rice', '½ cup', 100, 2, 22)]);
    expect(screen.queryByLabelText('Less Rice')).toBeNull();
    expect(screen.getByLabelText('More Rice')).toBeTruthy();
  });

  it('disabled turns every control off', async () => {
    await render(<MealFoods foods={rowsFrom(FOODS)} onChange={jest.fn()} disabled />);
    expect(screen.getByLabelText('Remove Butter').props.accessibilityState.disabled).toBe(true);
    expect(screen.getByLabelText('More Butter').props.accessibilityState.disabled).toBe(true);
  });
});
