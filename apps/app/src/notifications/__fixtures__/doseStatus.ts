import type { DoseStatus, ScheduleStatus, ScheduleSuggestion } from '@/api/types';

// Made-up data, in the shape GET /api/v1/doses/status returns.
export const WEEKLY: ScheduleStatus = {
  id: 7,
  drug: 'examplemed',
  pattern: 'weekly',
  every_n_days: null,
  weekday: 6,
  time_of_day: '08:00',
  dose_mg: 2.5,
  notes: '',
  active: true,
  remind_before: [720, 60],
  overdue_after_hours: 4,
  show_name: false,
  description: 'Every Sunday at 8:00 am',
  last_dose: '2026-12-03T08:00',
  last_dose_mg: 2.5,
  next_due: '2026-12-13T08:00',
  next_due_at: '2026-12-13T08:00:00-05:00',
  next_due_text: 'Sunday 8:00 am',
  state: 'ok',
  seconds_since_last: 3 * 86400 + 4 * 3600,
  seconds_until_next: 2 * 86400 + 20 * 3600,
  progress: 0.53,
  since_text: 'Last dose 3 days 4 hours ago',
  summary: 'Next dose in 2 days 20 hours, Sunday 8:00 am',
  reminders: [
    {
      kind: 'heads_up',
      at: '2026-12-12T20:00:00-05:00',
      due: '2026-12-13T08:00',
      minutes_before: 720,
      title: 'Dose reminder',
      body: 'Your dose is due in 12 hours.',
    },
    {
      kind: 'heads_up',
      at: '2026-12-13T07:00:00-05:00',
      due: '2026-12-13T08:00',
      minutes_before: 60,
      title: 'Dose reminder',
      body: 'Your dose is due in 1 hour.',
    },
    {
      kind: 'due',
      at: '2026-12-13T08:00:00-05:00',
      due: '2026-12-13T08:00',
      minutes_before: null,
      title: 'Dose reminder',
      body: 'Your dose is due.',
    },
    {
      kind: 'overdue',
      at: '2026-12-13T12:00:00-05:00',
      due: '2026-12-13T08:00',
      minutes_before: null,
      title: 'Dose reminder',
      body: 'Your dose is overdue.',
    },
  ],
};

export const STATUS: DoseStatus = {
  now: '2026-12-10T12:00:00-05:00',
  timezone: 'America/New_York',
  schedules: [WEEKLY],
};

export const SUGGESTION: ScheduleSuggestion = {
  drug: 'othermed',
  pattern: 'every_n_days',
  every_n_days: 3,
  weekday: null,
  time_of_day: '21:00',
  dose_mg: 10,
  based_on_doses: 5,
  median_interval_days: 3,
  description: 'Every 3 days at 9:00 pm',
  scheduled: false,
};
