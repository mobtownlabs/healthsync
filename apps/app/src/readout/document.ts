import type { Readout, ReadoutMeal } from '@/api/types';
import { formatDate } from '@/lib/format';

/**
 * The visit readout as headings, sentences and tables of finished text. The screen and the printed
 * page both draw this, so they always say the same. The sections, labels and order match the
 * website's /readout page (src/healthsync/web/readout_page.py).
 */
export type ReadoutColumn = { label: string; numeric?: boolean; wide?: boolean };
export type ReadoutBlock =
  | { kind: 'text'; text: string; muted?: boolean }
  | { kind: 'heading'; text: string }
  | { kind: 'table'; columns: ReadoutColumn[]; rows: string[][] }
  | { kind: 'list'; items: string[] };
export type ReadoutSection = { title: string; blocks: ReadoutBlock[] };
export type ReadoutDocument = { title: string; lede: string; sections: ReadoutSection[] };

type Measure<K extends string> = [key: K, label: string, unit: string];
type WithData<T> = Extract<T, { has_data: true }>;
/** The measures a section says the change of, so a field the server renames fails the type check. */
type Compared<T extends { change: object }> = Extract<keyof T['change'], string>;

const GLUCOSE: Measure<Compared<WithData<Readout['glucose']>> | 'readings'>[] = [
  ['mean_mg_dl', 'Mean glucose', ' mg/dL'],
  ['gmi_pct', 'GMI', '%'],
  ['time_70_140_pct', 'Time 70 to 140', '%'],
  ['time_above_180_pct', 'Time above 180', '%'],
  ['time_below_70_pct', 'Time below 70', '%'],
  ['cv_pct', 'Variability (CV)', '%'],
  ['sd_mg_dl', 'Standard deviation', ' mg/dL'],
  ['overnight_median_mg_dl', 'Overnight median, 2 to 6 am', ' mg/dL'],
  ['readings', 'Readings', ''],
];
const WEIGHT: Measure<Compared<WithData<Readout['weight']>>>[] = [
  ['weight_lb', 'Weight', ' lb'],
  ['bmi', 'BMI', ''],
  ['body_fat_pct', 'Body fat', '%'],
  ['muscle_mass_lb', 'Muscle mass', ' lb'],
  ['body_water_pct', 'Body water', '%'],
];
const SLEEP: Measure<Compared<WithData<Readout['sleep']>>>[] = [
  ['sleep_hours', 'Sleep hours', ''],
  ['sleep_score', 'Sleep score', ''],
  ['readiness_score', 'Readiness score', ''],
  ['hrv_ms_oura', 'HRV, Oura', ' ms'],
  ['hrv_ms_phone', 'HRV, phone (RMSSD)', ' ms'],
  ['hrv_ms_garmin', 'HRV, Garmin', ' ms'],
  ['lowest_overnight_hr_bpm', 'Lowest overnight heart rate', ' bpm'],
  ['resting_hr_bpm_garmin', 'Resting heart rate, Garmin', ' bpm'],
];
const ACTIVITY: Measure<Compared<WithData<Readout['activity']>>>[] = [
  ['avg_steps', 'Steps per day', ''],
  ['intensity_minutes_per_week', 'Intensity minutes per week', ''],
  ['workouts', 'Workouts', ''],
];
const SOURCES: Record<string, string> = {
  oura: 'Oura',
  garmin: 'Garmin',
  apple_health: 'Apple Health',
  health_connect: 'Health Connect',
};

const NONE = 'none';
const n = (label: string): ReadoutColumn => ({ label, numeric: true });
const wide = (label: string): ReadoutColumn => ({ label, wide: true });
const text = (t: string): ReadoutBlock => ({ kind: 'text', text: t });
const muted = (t: string): ReadoutBlock => ({ kind: 'text', text: t, muted: true });
const heading = (t: string): ReadoutBlock => ({ kind: 'heading', text: t });
const table = (columns: ReadoutColumn[], rows: string[][]): ReadoutBlock => ({
  kind: 'table',
  columns,
  rows,
});

function num(value: unknown, unit = '', signed = false): string {
  if (typeof value !== 'number') return NONE;
  return `${signed && value > 0 ? '+' : ''}${value}${unit}`;
}

/** This period, the period before and the change. Measures with no current value can be left out. */
function comparison<K extends string>(
  measures: Measure<K>[],
  s: Record<'current' | 'prior' | 'change', Partial<Record<K, unknown>>>,
  skipEmpty = false,
): ReadoutBlock {
  return table(
    [wide('Measure'), n('This period'), n('Period before'), n('Change')],
    measures
      .filter(([key]) => !skipEmpty || typeof s.current[key] === 'number')
      .map(([key, label, unit]) => [
        label,
        num(s.current[key], unit),
        num(s.prior[key], unit),
        num(s.change[key], unit, true),
      ]),
  );
}

function glucose(g: Readout['glucose']): ReadoutBlock[] {
  if (!g.has_data) return [muted('No glucose readings in this period.')];
  const hours = (list: { hour: number; mean: number }[]) =>
    list.map((h) => `${h.hour}:00 (mean ${num(h.mean)})`).join(', ');
  return [
    comparison(GLUCOSE, g),
    muted(
      `Readings on ${g.coverage.days_with_readings} of ${g.coverage.days_in_period} days (${g.coverage.pct}%). ` +
        `Highest hours of the day ${hours(g.highest_hours)}. Lowest ${hours(g.lowest_hours)}.`,
    ),
    heading('By week'),
    table(
      [
        { label: 'Week of' },
        n('Mean'),
        n('GMI'),
        n('CV'),
        n('70 to 140'),
        n('Above 180'),
        n('Below 70'),
      ],
      g.weekly.map((w) => [
        formatDate(w.period_start),
        num(w.mean_mg_dl),
        num(w.gmi_pct, '%'),
        num(w.cv_pct, '%'),
        num(w.time_70_140_pct, '%'),
        num(w.time_above_180_pct, '%'),
        num(w.time_below_70_pct, '%'),
      ]),
    ),
  ];
}

function mealTable(rows: ReadoutMeal[]): ReadoutBlock {
  return table(
    [wide('Date'), wide('Meal'), n('Carbs'), n('Before'), n('Peak'), n('Rise')],
    rows.map((m) => [
      `${formatDate(m.date)} ${m.time}`,
      m.description,
      m.carbs_g === null ? NONE : `${num(m.carbs_g)} g${m.carbs_logged ? '' : ' est.'}`,
      num(m.pre_mg_dl),
      num(m.peak_mg_dl),
      num(m.rise_mg_dl, '', true),
    ]),
  );
}

function meals(m: Readout['meals']): ReadoutBlock[] {
  if (!m.has_data) return [muted('No meals logged in this period.')];
  const rise =
    m.median_rise_mg_dl === null
      ? ''
      : `, with a median rise of ${m.median_rise_mg_dl} mg/dL and ${m.pct_peak_over_140}% peaking above 140`;
  return [
    text(
      `${m.meals_logged} meals logged on ${m.days_logged} days. ` +
        `${m.meals_with_glucose} have glucose readings around them${rise}.`,
    ),
    ...(m.largest_rises.length
      ? [heading('Largest glucose rises'), mealTable(m.largest_rises)]
      : []),
    ...(m.gentlest.length ? [heading('Gentlest meals'), mealTable(m.gentlest)] : []),
    heading('By week'),
    table(
      [
        { label: 'Week of' },
        n('Meals'),
        n('Days logged'),
        n('Calories per logged day'),
        n('Carbs per logged day'),
        n('Median rise'),
        n('Peaks above 140'),
      ],
      m.weekly.map((w) => [
        formatDate(w.period_start),
        num(w.meals_logged),
        num(w.days_logged),
        num(w.kcal_per_logged_day),
        num(w.carbs_g_per_logged_day, ' g'),
        num(w.median_rise_mg_dl),
        num(w.pct_meals_peak_over_140, '%'),
      ]),
    ),
    muted(m.note),
  ];
}

function weight(w: Readout['weight']): ReadoutBlock[] {
  if (!w.has_data) return [muted('No weigh-ins in this period.')];
  return [
    table(
      [
        wide('Measure'),
        n(`First, ${formatDate(w.first.day)}`),
        n(`Latest, ${formatDate(w.latest.day)}`),
        n('Change'),
      ],
      WEIGHT.filter(
        ([key]) => typeof w.first[key] === 'number' || typeof w.latest[key] === 'number',
      ).map(([key, label, unit]) => [
        label,
        num(w.first[key], unit),
        num(w.latest[key], unit),
        num(w.change[key], unit, true),
      ]),
    ),
    muted(
      `${w.weigh_ins} weigh-ins.` +
        (w.weekly.length
          ? ` Weekly average weight ${w.weekly.map((x) => num(x.weight_lb)).join(', ')} lb.`
          : ''),
    ),
  ];
}

function bloodPressure(b: Readout['blood_pressure']): ReadoutBlock[] {
  if (!b.has_data) return [muted('No blood pressure readings in this period.')];
  const rows = b.categories.map((c) => [c.category, String(c.readings)]);
  if (b.above_180_or_120) {
    rows.push(['Above 180 systolic or 120 diastolic', String(b.above_180_or_120)]);
  }
  return [
    text(
      `${b.readings} readings, ${formatDate(b.first)} to ${formatDate(b.last)}. ` +
        `Average ${num(b.avg_systolic)}/${num(b.avg_diastolic)} mmHg (${b.avg_category.toLowerCase()})` +
        `${b.avg_pulse === null ? '' : `, pulse ${b.avg_pulse}`}.`,
    ),
    table([wide('Category'), n('Readings')], rows),
    muted(
      `Categories from the ${b.source}. The higher of the systolic and diastolic category applies.`,
    ),
  ];
}

function sleep(s: Readout['sleep']): ReadoutBlock[] {
  if (!s.has_data) return [muted('No sleep data in this period.')];
  const from = s.current.sources.map((x) => SOURCES[x] ?? x).join(' and ');
  return [
    comparison(SLEEP, s, true),
    muted(`${s.current.nights} nights with sleep recorded${from ? `, from ${from}` : ''}.`),
  ];
}

function activity(a: Readout['activity']): ReadoutBlock[] {
  if (!a.has_data) return [muted('No activity data in this period.')];
  const c = a.current;
  const notes = [
    c.workouts
      ? `${c.workout_minutes} workout minutes, ${c.workouts_by_type.map((w) => `${w.activity} ${w.count}`).join(', ')}.`
      : '',
    c.vo2max_latest === null ? '' : `Latest VO2 max ${c.vo2max_latest}.`,
    'Intensity minutes count vigorous minutes twice.',
  ];
  return [comparison(ACTIVITY, a), muted(notes.filter(Boolean).join(' '))];
}

function medications(m: Readout['medications']): ReadoutBlock[] {
  const blocks: ReadoutBlock[] = m.has_data
    ? [
        table(
          [
            wide('Drug'),
            n('Doses'),
            { label: 'First' },
            { label: 'Last' },
            n('Usual interval'),
            wide('Dose changes'),
            wide('Gaps'),
          ],
          m.drugs.map((d) => [
            d.drug,
            String(d.doses),
            formatDate(d.first),
            formatDate(d.last),
            d.usual_interval_days === null ? 'too few doses' : `${d.usual_interval_days} days`,
            d.dose_mg_changes.map((c) => `${c.dose_mg} mg from ${formatDate(c.date)}`).join('; ') ||
              'none logged',
            d.gaps
              .map((g) => `${g.days} days, ${formatDate(g.from)} to ${formatDate(g.to)}`)
              .join('; ') || NONE,
          ]),
        ),
      ]
    : [muted('No doses logged in this period.')];
  if (m.listed_without_doses.length) {
    blocks.push(
      muted(
        `Listed in the profile with no doses logged in this period, ${m.listed_without_doses.join(', ')}.`,
      ),
    );
  }
  return blocks;
}

function labs(l: Readout['labs']): ReadoutBlock[] {
  if (!l.has_data) return [muted('No lab results stored.')];
  const result = (value: string | null, units: string | null) =>
    value === null ? NONE : [value, units].filter(Boolean).join(' ');
  return [
    table(
      [
        wide('Test'),
        n('Latest'),
        { label: 'Date' },
        n('Previous'),
        { label: 'Date' },
        { label: 'Direction' },
        wide('Guideline zone'),
        { label: 'Lab range' },
        { label: 'Flag' },
      ],
      l.results.map((x) => [
        x.analyte,
        result(x.latest, x.units),
        formatDate(x.latest_date),
        result(x.previous, x.previous_units),
        formatDate(x.previous_date),
        x.direction ?? '',
        x.zone,
        x.ref_range ?? '',
        x.flag,
      ]),
    ),
    muted(
      'The latest result of each test, including results from before this period. ' +
        `${l.in_period} of ${l.results.length} tests have a result from this period.`,
    ),
  ];
}

export function readoutDocument(r: Readout, name?: string | null): ReadoutDocument {
  const { period: p, profile } = r;
  return {
    title: `Health data readout${name ? ` for ${name}` : ''}`,
    lede:
      `${formatDate(p.start)} to ${formatDate(p.end)}, ${p.days} days. Compared with the ${p.days} days before, ` +
      `${formatDate(p.prior_start)} to ${formatDate(p.prior_end)}.`,
    sections: [
      {
        title: 'About',
        blocks: [
          table(
            [{ label: 'Age' }, { label: 'Sex' }, { label: 'Height' }, wide('Medications')],
            [
              [
                profile.age === null ? 'not set' : String(profile.age),
                profile.sex ?? 'not set',
                profile.height_cm === null ? 'not set' : `${profile.height_cm} cm`,
                profile.medications.join(', ') || 'none listed',
              ],
            ],
          ),
        ],
      },
      { title: 'Glucose', blocks: glucose(r.glucose) },
      { title: 'Meals', blocks: meals(r.meals) },
      { title: 'Weight and body composition', blocks: weight(r.weight) },
      { title: 'Blood pressure', blocks: bloodPressure(r.blood_pressure) },
      { title: 'Sleep and recovery', blocks: sleep(r.sleep) },
      { title: 'Activity', blocks: activity(r.activity) },
      { title: 'Medications', blocks: medications(r.medications) },
      { title: 'Labs', blocks: labs(r.labs) },
      {
        title: 'What is missing',
        blocks: r.data_gaps.length
          ? [
              table(
                [wide('Source'), wide('Issue')],
                r.data_gaps.map((g) => [g.source, g.issue]),
              ),
            ]
          : [text('Every source is up to date.')],
      },
      { title: 'Notes', blocks: [{ kind: 'list', items: r.notes }] },
    ],
  };
}
