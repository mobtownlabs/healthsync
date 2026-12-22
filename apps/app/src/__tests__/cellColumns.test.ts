import { cellColumns } from '@/screens/home/RecentCard';

const cells = ['Today', '3 days', '7 days', '30 days'].map((label) => ({
  label,
  display: '7 h 30 m',
}));

describe('cellColumns', () => {
  it('uses one row of four on a wide card', () => {
    expect(cellColumns(600, cells, 1)).toBe(4);
  });
  it('uses two columns on a narrow card', () => {
    expect(cellColumns(296, cells, 1)).toBe(2);
  });
  it('uses two columns at large text', () => {
    expect(cellColumns(600, cells, 1.6)).toBe(2);
  });
  it('waits for a measurement', () => {
    expect(cellColumns(0, cells, 1)).toBe(2);
  });
});
