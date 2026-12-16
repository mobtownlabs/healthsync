/**
 * The answer of GET /api/v1/readout (queries.visit_readout on the server). The OpenAPI document
 * describes it only as an object, so its shape is written here. A section without data has only
 * `has_data: false`, so everything else in a section is optional.
 */
type Num = number | null;
type Values = Record<string, unknown>;

export type ReadoutMeal = {
  date: string;
  time: string;
  description: string;
  carbs_g: Num;
  carbs_logged: boolean;
  pre_mg_dl: Num;
  peak_mg_dl: Num;
  rise_mg_dl: Num;
};

export type ReadoutDrug = {
  drug: string;
  doses: number;
  first: string;
  last: string;
  usual_interval_days: Num;
  dose_mg_changes: { date: string; dose_mg: number }[];
  gaps: { from: string; to: string; days: number }[];
};

export type ReadoutLab = {
  analyte: string;
  latest: string;
  latest_date: string;
  units: string | null;
  flag: string;
  ref_range: string | null;
  zone: string;
  previous: string | null;
  previous_date: string | null;
  previous_units: string | null;
  direction: string | null;
};

export type Section<T> = { has_data: false } | ({ has_data: true } & T);

export type Readout = {
  period: { start: string; end: string; days: number; prior_start: string; prior_end: string };
  profile: { age: Num; sex: string | null; height_cm: Num; medications: string[] };
  glucose: Section<{
    current: Values;
    prior: Values;
    change: Values;
    weekly: Values[];
    highest_hours: { hour: number; mean: Num }[];
    lowest_hours: { hour: number; mean: Num }[];
    coverage: { days_with_readings: number; days_in_period: number; pct: number };
  }>;
  meals: Section<{
    meals_logged: number;
    days_logged: number;
    meals_with_glucose: number;
    median_rise_mg_dl: Num;
    pct_peak_over_140: Num;
    largest_rises: ReadoutMeal[];
    gentlest: ReadoutMeal[];
    weekly: Values[];
    note: string;
  }>;
  weight: Section<{
    weigh_ins: number;
    first: Values & { day: string };
    latest: Values & { day: string };
    change: Values;
    weekly: { week_start: string; weight_lb: number }[];
  }>;
  blood_pressure: Section<{
    readings: number;
    first: string;
    last: string;
    avg_systolic: Num;
    avg_diastolic: Num;
    avg_pulse: Num;
    avg_category: string;
    categories: { category: string; readings: number }[];
    above_180_or_120: number;
    source: string;
  }>;
  sleep: Section<{
    current: Values & { nights: number; sources: string[] };
    prior: Values;
    change: Values;
  }>;
  activity: Section<{
    current: Values & {
      workouts: number;
      workout_minutes: number;
      workouts_by_type: { activity: string; count: number }[];
      vo2max_latest: Num;
    };
    prior: Values;
    change: Values;
  }>;
  /** Unlike the others, `listed_without_doses` is there even when no doses are. */
  medications: { has_data: boolean; drugs: ReadoutDrug[]; listed_without_doses: string[] };
  labs: { has_data: boolean; in_period: number; results: ReadoutLab[] };
  data_gaps: { source: string; issue: string }[];
  notes: string[];
};
