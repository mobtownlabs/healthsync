import { countdown, formatDuration, stateFor } from '@/lib/countdown';

describe('formatDuration', () => {
  it('uses at most two units', () => {
    expect(formatDuration(3 * 86400 + 4 * 3600 + 59 * 60)).toBe('3 days 4 hours');
    expect(formatDuration(86400)).toBe('1 day');
    expect(formatDuration(2 * 3600 + 5 * 60)).toBe('2 hours 5 minutes');
    expect(formatDuration(3600)).toBe('1 hour');
    expect(formatDuration(61)).toBe('1 minute');
    expect(formatDuration(30)).toBe('less than a minute');
    expect(formatDuration(-7200)).toBe('2 hours');
  });
});

describe('countdown', () => {
  const row = {
    seconds_since_last: 3 * 86400 + 4 * 3600,
    seconds_until_next: 2 * 86400 + 20 * 3600,
    next_due_text: 'Sunday 8:00 am',
  };

  it('reads like the brief', () => {
    const c = countdown(row);
    expect(c.sinceText).toBe('Last dose 3 days 4 hours ago');
    expect(c.nextText).toBe('Next dose in 2 days 20 hours, Sunday 8:00 am');
    expect(c.state).toBe('ok');
    expect(c.progress).toBeCloseTo(76 / 144, 3);
  });

  it('ticks with the time gone by since the answer', () => {
    const c = countdown(row, 3600);
    expect(c.sinceText).toBe('Last dose 3 days 5 hours ago');
    expect(c.nextText).toBe('Next dose in 2 days 19 hours, Sunday 8:00 am');
  });

  it('turns due, then overdue', () => {
    const due = countdown({ ...row, seconds_until_next: 1800 }, 3600);
    expect(due.state).toBe('due');
    expect(due.nextText).toBe('Due now, since Sunday 8:00 am');
    const late = countdown({ ...row, seconds_until_next: -3 * 3600 });
    expect(late.state).toBe('overdue');
    expect(late.nextText).toBe('Overdue by 3 hours, due Sunday 8:00 am');
    expect(late.progress).toBe(1);
  });

  it('has no progress before the first dose', () => {
    const c = countdown({ ...row, seconds_since_last: null });
    expect(c.sinceText).toBe('No dose logged yet');
    expect(c.progress).toBeNull();
  });

  it('matches the server windows', () => {
    expect(stateFor(3601)).toBe('ok');
    expect(stateFor(3600)).toBe('due');
    expect(stateFor(-7199)).toBe('due');
    expect(stateFor(-7200)).toBe('overdue');
  });
});
