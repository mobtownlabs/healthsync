import { sparkPath } from '@/components/ui/Sparkline';

describe('sparkPath', () => {
  it('draws a flat series through the middle, not along the bottom', () => {
    const d = sparkPath(
      [
        ['a', 5],
        ['b', 5],
      ],
      100,
      36,
    );
    expect(d).toBe('M2.0 18.0L98.0 18.0');
  });
});
