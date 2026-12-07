/**
 * Chart specs as src/healthsync/charts.py builds them and GET /api/v1/charts/{tab} sends them.
 * The fixtures in __fixtures__ come from that code, and a Python test fails when they drift.
 */

export type ZoneLevel = 'good' | 'warning' | 'serious' | 'critical' | string;

export type Zone = { label: string; min?: number | null; max?: number | null; level: ZoneLevel };

/** [x, y] or [x, y, "calc"] for a calculated point. x is an ISO date or a number. */
export type LinePoint = [string | number, number | null, ...unknown[]];

export type LineSeries = {
  name: string;
  role: 'primary' | 'context' | string;
  points: LinePoint[];
  markers?: boolean;
};

export type TableData = { columns: string[]; rows: unknown[][] };

type Base = {
  id?: string;
  title?: string;
  subtitle?: string;
  note?: string;
  empty?: string;
  zone_source?: string;
  zone_url?: string;
  zone_note?: string;
  table?: TableData;
};

export type LineSpec = Base & {
  type: 'line';
  x: {
    kind: 'date' | 'hour' | string;
    ticks?: number[];
    labels?: Record<string, string>;
    period?: 'week' | string;
  };
  y: { unit?: string; min?: number | null; max?: number | null };
  series: LineSeries[];
  band?: { name: string; points: [string | number, number | null, number | null][] } | null;
  zones?: Zone[];
  spans?: { x0: string; x1: string; label: string }[];
  refs?: { y: number; label: string }[];
};

export type HbarRow = {
  label: string;
  value: number;
  note?: string;
  detail?: string;
  level?: 0 | 1 | number;
  few?: boolean;
  group?: string;
};

export type HbarSpec = Base & {
  type: 'hbar';
  rows: HbarRow[];
  ref?: { value: number | null; label: string } | null;
  legend_note?: string;
};

export type DumbbellSpec = Base & {
  type: 'dumbbell';
  names: [string, string];
  rows: { label: string; note?: string; a: number; b: number }[];
  ref?: { value: number; label: string } | null;
};

export type ScatterSpec = Base & {
  type: 'scatter';
  x: { unit: string };
  y: { unit: string };
  points: { x: number; y: number; label: string; when?: string }[];
  trend?: { slope: number; intercept: number } | null;
};

export type TilesSpec = Base & {
  type: 'tiles';
  tiles: {
    label: string;
    value: string;
    context?: string;
    status?: string | { label?: string; level?: string } | null;
  }[];
};

export type HeadingSpec = Base & { type: 'heading' };
export type TableSpec = Base & { type: 'table' };

export type ChartSpec =
  LineSpec | HbarSpec | DumbbellSpec | ScatterSpec | TilesSpec | HeadingSpec | TableSpec;

/** A spec of a type this version does not know. It still gets its title and table. */
export type AnySpec = ChartSpec | (Base & { type?: string; [key: string]: unknown });
