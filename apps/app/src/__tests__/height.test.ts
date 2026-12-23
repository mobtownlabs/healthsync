import { cmToFeetInches, feetInchesToCm } from '@/lib/height';

describe('height in feet and inches', () => {
  it('shows a saved height in feet and inches, to the half inch', () => {
    expect(cmToFeetInches(170.2)).toEqual({ feet: '5', inches: '7' });
    expect(cmToFeetInches(176.5)).toEqual({ feet: '5', inches: '9.5' });
  });

  it('carries a rounded 12 inches into the next foot', () => {
    expect(cmToFeetInches(182.8)).toEqual({ feet: '6', inches: '0' });
  });

  it('shows nothing when no height is set', () => {
    expect(cmToFeetInches(0)).toEqual({ feet: '', inches: '' });
    expect(cmToFeetInches(null)).toEqual({ feet: '', inches: '' });
  });

  it('turns feet and inches into centimetres, to one decimal', () => {
    expect(feetInchesToCm('5', '7')).toBe(170.2);
    expect(feetInchesToCm('6', '')).toBe(182.9);
    expect(feetInchesToCm('', '70')).toBe(177.8);
    expect(feetInchesToCm(' 5 ', '9.5')).toBe(176.5);
  });

  it('clears the height when both boxes are empty', () => {
    expect(feetInchesToCm('', ' ')).toBe(0);
  });

  it('refuses what is not a number', () => {
    expect(feetInchesToCm('five', '7')).toBeNull();
    expect(feetInchesToCm('5', '-1')).toBeNull();
  });
});
