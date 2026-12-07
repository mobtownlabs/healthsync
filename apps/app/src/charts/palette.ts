import { useMemo } from 'react';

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
};

const DARK = {
  text: '#efefef',
  textSecondary: '#9c9c9c',
  grid: '#2c2c2c',
  series: '#338ced',
  context: '#8a8a8a',
  band: 'rgba(51, 140, 237, 0.22)',
  span: 'rgba(239, 239, 239, 0.07)',
  border: '#333333',
};

/** Zone fills: the status palette, the same in both modes, faint, and always labelled. */
export const ZONE_FILL: Record<string, { color: string; opacity: number }> = {
  good: { color: '#0aac23', opacity: 0.11 },
  warning: { color: '#fbb315', opacity: 0.16 },
  serious: { color: '#f18a59', opacity: 0.11 },
  critical: { color: '#dc3c3d', opacity: 0.11 },
};

export function chartPalette(theme: Palette): ChartPalette {
  return {
    scheme: theme.scheme,
    surface: theme.surface,
    ...(theme.scheme === 'dark' ? DARK : LIGHT),
  };
}

export function useChartPalette(): ChartPalette {
  const theme = useTheme();
  return useMemo(() => chartPalette(theme), [theme]);
}

/** Type sizes inside the charts. */
export const chartType = { tick: 12, annot: 12, zone: 11, label: 13, cat: 13, child: 12 } as const;
