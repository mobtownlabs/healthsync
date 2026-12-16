/**
 * The dose countdown, worked out on the phone between loads of GET /api/v1/doses/status. The
 * server sends seconds since the last dose and until the next at the moment it answered, so the
 * screen adds the time gone by since then and never depends on the phone's time zone.
 */
import type { DoseState, ScheduleStatus } from '@/api/types';

/** The same windows as the server (src/healthsync/schedules.py): due from an hour before to two after. */
export const DUE_BEFORE_SECONDS = 3600;
export const DUE_AFTER_SECONDS = 7200;

function unit(n: number, word: string): string {
  return `${n} ${word}${n === 1 ? '' : 's'}`;
}

/** '3 days 4 hours', '2 hours 5 minutes', '5 minutes', 'less than a minute'. Two units at most. */
export function formatDuration(seconds: number): string {
  const s = Math.floor(Math.abs(seconds));
  const days = Math.floor(s / 86400);
  const hours = Math.floor((s % 86400) / 3600);
  const minutes = Math.floor((s % 3600) / 60);
  if (days) return unit(days, 'day') + (hours ? ` ${unit(hours, 'hour')}` : '');
  if (hours) return unit(hours, 'hour') + (minutes ? ` ${unit(minutes, 'minute')}` : '');
  if (minutes) return unit(minutes, 'minute');
  return 'less than a minute';
}

export function stateFor(secondsUntil: number): DoseState {
  if (secondsUntil > DUE_BEFORE_SECONDS) return 'ok';
  if (secondsUntil > -DUE_AFTER_SECONDS) return 'due';
  return 'overdue';
}

export const STATE_WORDS: Record<DoseState, string> = {
  ok: 'On track',
  due: 'Due now',
  overdue: 'Overdue',
};

/** The light level each state is drawn with (StatusLight and the ring). */
export const STATE_LEVEL: Record<DoseState, 'ok' | 'stale' | 'error'> = {
  ok: 'ok',
  due: 'stale',
  overdue: 'error',
};

export type Countdown = {
  state: DoseState;
  sinceText: string;
  nextText: string;
  /** 0 to 1 from the last dose to the next, or null before the first dose. */
  progress: number | null;
  secondsUntil: number;
};

type CountdownInput = Pick<
  ScheduleStatus,
  'seconds_since_last' | 'seconds_until_next' | 'next_due_text'
>;

/** The countdown `elapsedSeconds` after the server's answer. */
export function countdown(row: CountdownInput, elapsedSeconds = 0): Countdown {
  const until = row.seconds_until_next - elapsedSeconds;
  const since = row.seconds_since_last === null ? null : row.seconds_since_last + elapsedSeconds;
  const state = stateFor(until);
  const when = row.next_due_text;
  const nextText =
    until > 0
      ? `Next dose in ${formatDuration(until)}, ${when}`
      : state === 'due'
        ? `Due now, since ${when}`
        : `Overdue by ${formatDuration(until)}, due ${when}`;
  let progress: number | null = null;
  if (row.seconds_since_last !== null) {
    const span = row.seconds_since_last + row.seconds_until_next;
    progress = span <= 0 ? 1 : Math.min(1, Math.max(0, (since ?? 0) / span));
  }
  return {
    state,
    sinceText: since === null ? 'No dose logged yet' : `Last dose ${formatDuration(since)} ago`,
    nextText,
    progress,
    secondsUntil: until,
  };
}
