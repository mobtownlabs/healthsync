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

/**
 * The zone's offset from UTC at that instant, for records that name an IANA zone instead of an
 * offset (Apple Health). Undefined for a missing or unknown zone, so withOffset falls back to the
 * device's own offset.
 */
export function zoneOffsetAt(timeZone: string | undefined, ms: number): ZoneOffset {
  if (!timeZone) return undefined;
  try {
    const parts = new Intl.DateTimeFormat('en-US', {
      timeZone,
      hourCycle: 'h23',
      year: 'numeric',
      month: 'numeric',
      day: 'numeric',
      hour: 'numeric',
      minute: 'numeric',
      second: 'numeric',
    }).formatToParts(new Date(ms));
    const get = (type: string) => Number(parts.find((p) => p.type === type)?.value);
    const wall = Date.UTC(
      get('year'),
      get('month') - 1,
      get('day'),
      get('hour'),
      get('minute'),
      get('second'),
    );
    if (Number.isNaN(wall)) return undefined;
    // Whole seconds only, so a record with milliseconds does not shift the offset.
    return { totalSeconds: Math.round((wall - Math.floor(ms / 1000) * 1000) / 1000) };
  } catch {
    return undefined;
  }
}
