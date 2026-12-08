import type { ZoneOffset } from './records';

const pad = (n: number, width = 2) => String(Math.trunc(Math.abs(n))).padStart(width, '0');

/** The device's own offset at that instant, in seconds east of UTC (with summer time). */
export function deviceOffsetSeconds(ms: number): number {
  return -new Date(ms).getTimezoneOffset() * 60;
}

/**
 * An instant as an ISO time with the offset where it was recorded, for example
 * 2026-12-05T07:30:00-05:00. Health Connect gives instants in UTC with a separate zone offset. When
 * a record has no offset, the device's own offset at that moment is used, which is right unless
 * the person has since changed time zone.
 */
export function withOffset(instant: string | number, offset?: ZoneOffset): string {
  const ms = typeof instant === 'number' ? instant : Date.parse(instant);
  if (Number.isNaN(ms)) throw new Error(`Not a time: ${String(instant)}`);
  const seconds =
    offset && typeof offset.totalSeconds === 'number'
      ? offset.totalSeconds
      : deviceOffsetSeconds(ms);
  const local = new Date(ms + seconds * 1000);
  const millis = local.getUTCMilliseconds();
  const sign = seconds < 0 ? '-' : '+';
  const abs = Math.abs(seconds);
  return (
    `${local.getUTCFullYear()}-${pad(local.getUTCMonth() + 1)}-${pad(local.getUTCDate())}` +
    `T${pad(local.getUTCHours())}:${pad(local.getUTCMinutes())}:${pad(local.getUTCSeconds())}` +
    (millis ? `.${pad(millis, 3)}` : '') +
    `${sign}${pad(abs / 3600)}:${pad((abs % 3600) / 60)}`
  );
}
