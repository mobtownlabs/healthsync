import { cellColumns } from '@/screens/home/RecentCard';

describe('cellColumns', () => {
  it('uses one row of four on a wide card', () => {
    expect(cellColumns(600, 4, 1)).toBe(4);
  });
  it('uses two columns on a narrow card', () => {
    expect(cellColumns(559, 4, 1)).toBe(2);
    expect(cellColumns(296, 4, 1)).toBe(2);
  });
  it('uses two columns at larger text', () => {
    expect(cellColumns(900, 4, 1.16)).toBe(2);
    expect(cellColumns(900, 4, 1.15)).toBe(4);
  });
  it('waits for a measurement with two columns', () => {
    expect(cellColumns(0, 4, 1)).toBe(2);
  });
});
