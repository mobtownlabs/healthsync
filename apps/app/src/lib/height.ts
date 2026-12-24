// Height is stored in centimetres and shown in feet and inches, as the website does.

const CM_PER_INCH = 2.54;

export type FeetInches = { feet: string; inches: string };

/** A saved height as feet and inches, the inches to the nearest half. Empty when none is set. */
export function cmToFeetInches(cm: number | null | undefined): FeetInches {
  if (!cm) return { feet: '', inches: '' };
  const halves = Math.round((cm / CM_PER_INCH) * 2);
  const feet = Math.floor(halves / 24);
  const inches = (halves - feet * 24) / 2;
  return { feet: String(feet), inches: String(inches) };
}

/** Centimetres to one decimal, 0 when both boxes are empty, or null when either is not a number. */
export function feetInchesToCm(feet: string, inches: string): number | null {
  const f = feet.trim();
  const i = inches.trim();
  if (!f && !i) return 0;
  const ft = f ? Number(f) : 0;
  const inch = i ? Number(i) : 0;
  if (!Number.isFinite(ft) || !Number.isFinite(inch) || ft < 0 || inch < 0) return null;
  return Math.round((ft * 12 + inch) * CM_PER_INCH * 10) / 10;
}

export const HEIGHT_ERROR = 'Height must be feet and inches, such as 5 and 9.';
