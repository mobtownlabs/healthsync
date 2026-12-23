import { useMemo } from 'react';
import { useWindowDimensions } from 'react-native';

import { useTheme, type Palette } from '@/theme';

/**
 * Chart colours from src/healthsync/web/static/charts.css. Light and dark are separate validated
 * steps. The surface is the card's, so dot rings and hollow points blend into it.
 */
export type ChartPalette = {
  scheme: 'light' | 'dark';
  surface: string;
  text: string;
  textSecondary: string;
  grid: string;
  series: string;
  context: string;
  band: string;
  span: string;
  border: string;
  /**
   * Timeline layers beside the main series: categorical slots 2, 3 and 7 of the dataviz reference
   * palette, validated with slot 1 (the series) in each mode. Meals and workouts sit under 3 to 1
   * on the light card, so they always carry direct labels and the table view.
   */
  meal: string;
  workout: string;
  sleep: string;
  /** Fill strengths of the sleep and workout bands behind the timeline, per mode. */
  layers: { sleep: number; workout: number };
  zones: Record<string, ZoneFill>;
};

const LIGHT = {
  text: '#191919',
  textSecondary: '#666666',
  grid: '#ebebeb',
  series: '#257de0',
  context: '#8c8c8c',
  band: 'rgba(37, 125, 224, 0.16)',
  span: 'rgba(25, 25, 25, 0.06)',
  border: '#e3e3e3',
  meal: '#f47230',
  workout: '#00b894',
  sleep: '#6a4ce2',
  layers: { sleep: 0.14, workout: 0.2 },
};

const DARK = {
  text: '#efefef',
  textSecondary: '#9c9c9c',
  grid: '#303030',
  series: '#338ced',
  context: '#8a8a8a',
  band: 'rgba(51, 140, 237, 0.22)',
  span: 'rgba(239, 239, 239, 0.08)',
  border: '#363636',
  meal: '#e76624',
  workout: '#00a888',
  sleep: '#9887ef',
  layers: { sleep: 0.16, workout: 0.2 },
};

type ZoneFill = { color: string; opacity: number };

/**
 * Zone fills: the status palette, the same colours in both modes, faint, and always labelled. A
 * colour fades much more on a dark card than on a white one, so dark mode needs stronger steps to be
 * as easy to see. src/__tests__/darkShades.test.ts checks every shade against its light version.
 */
const zoneFills = (good: number, warning: number, other: number): Record<string, ZoneFill> => ({
  good: { color: '#0aac23', opacity: good },
  warning: { color: '#fbb315', opacity: warning },
  serious: { color: '#f18a59', opacity: other },
  critical: { color: '#dc3c3d', opacity: other },
});
const ZONES = { light: zoneFills(0.11, 0.16, 0.11), dark: zoneFills(0.18, 0.15, 0.2) };

export function chartPalette(theme: Palette): ChartPalette {
  return {
    scheme: theme.scheme,
    surface: theme.surface,
    zones: ZONES[theme.scheme],
    ...(theme.scheme === 'dark' ? DARK : LIGHT),
  };
}

export function useChartPalette(): ChartPalette {
  const theme = useTheme();
  return useMemo(() => chartPalette(theme), [theme]);
}

/** Larger than this and a phone-wide chart has no room left for the data. */
export const MAX_FONT_SCALE = 1.6;

/** Text in the charts at the normal setting, the app's smallest size (see type in the theme). */
export const TEXT_SIZE = 13;

/** The size of the text in the charts for a system text size. SVG text does not follow it itself. */
export function chartTextSize(fontScale = 1): number {
  return TEXT_SIZE * Math.min(fontScale, MAX_FONT_SCALE);
}

export function useChartTextSize(): number {
  return chartTextSize(useWindowDimensions().fontScale);
}
