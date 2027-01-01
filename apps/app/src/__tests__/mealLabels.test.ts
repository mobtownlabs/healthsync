import { textWidth } from '@/charts/scale';
import { placeMealLabels } from '@/timeline/mealLabels';

const SIZE = 12;
const place = (xs: number[], names: string[]) =>
  placeMealLabels(
    xs.map((x, i) => ({ x, name: names[i] ?? '' })),
    { left: 40, right: 340 },
    SIZE,
  );

describe('placeMealLabels', () => {
  it('puts the name to the right of the line when there is room', () => {
    expect(place([100], ['Soup'])).toEqual([{ text: 'Soup', x: 108, anchor: 'start', row: 0 }]);
  });

  it('puts the name of a meal just logged to the left, inside the chart', () => {
    const [label] = place([335], ['Eggs and toast']);
    expect(label).toMatchObject({ x: 327, anchor: 'end', row: 0 });
    expect(label!.x - textWidth(label!.text, SIZE)).toBeGreaterThan(40);
  });

  it('moves a left name up a row when the name of the meal before is in its way', () => {
    const [first, last] = place([250, 335], ['Oatmeal with berries', 'Eggs and toast']);
    expect(first).toMatchObject({ anchor: 'start', row: 0 });
    expect(last).toMatchObject({ anchor: 'end', row: 1 });
    // It still stops short of the line of the meal before.
    expect(last!.x - textWidth(last!.text, SIZE)).toBeGreaterThan(250);
  });

  it('leaves the name out when neither side has room', () => {
    expect(place([318, 335], ['Coffee', 'Eggs and toast'])[1]).toBeNull();
  });

  it('leaves out a meal without a description', () => {
    expect(place([335], [''])).toEqual([null]);
  });
});
