import { useColorScheme } from 'react-native';

/**
 * Colours from the website (src/healthsync/web/app.py PAGE styles) and the chart palette
 * (src/healthsync/web/static/charts.css). Light and dark are separate validated steps, not an
 * inversion. Status colours are the same in both modes and always come with a text label.
 */
export const status = {
  good: '#0aac23',
  warning: '#fbb315',
  critical: '#dc3c3d',
  off: '#9a9a9a',
} as const;

export const brand = '#009640';

const light = {
  scheme: 'light' as const,
  background: '#ffffff',
  surface: '#ffffff',
  surfaceAlt: '#f5f5f5',
  text: '#191919',
  textSecondary: '#666666',
  border: '#dddddd',
  grid: '#ebebeb',
  series: '#257de0',
  seriesBand: 'rgba(37, 125, 224, 0.16)',
  link: '#2463b4',
  onAccent: '#ffffff',
  inputBackground: '#ffffff',
  inputBorder: '#c4c4c4',
  problemBackground: '#fbeaea',
  noticeBackground: '#eef6ee',
  danger: '#b3261e',
};

export type Palette = Omit<typeof light, 'scheme'> & { scheme: 'light' | 'dark' };

const dark: Palette = {
  scheme: 'dark',
  background: '#191919',
  surface: '#202020',
  surfaceAlt: '#262626',
  text: '#efefef',
  textSecondary: '#a8a8a8',
  border: '#383838',
  grid: '#2c2c2c',
  series: '#338ced',
  seriesBand: 'rgba(51, 140, 237, 0.22)',
  link: '#7fb4f5',
  onAccent: '#ffffff',
  inputBackground: '#2a2a2a',
  inputBorder: '#444444',
  problemBackground: '#3a2020',
  noticeBackground: '#1f3324',
  danger: '#ff8a80',
};

export const palettes = { light, dark };

/** Font sizes. 13 is the smallest used anywhere, and the system text size setting scales them. */
export const type = {
  title: 26,
  heading: 20,
  subheading: 17,
  body: 16,
  small: 14,
  caption: 13,
} as const;

export const space = { xs: 4, sm: 8, md: 12, lg: 16, xl: 24, xxl: 32 } as const;
export const radius = { sm: 6, md: 10, lg: 14, pill: 999 } as const;

/** Content never grows wider than this on large screens. */
export const maxContentWidth = 960;

/** Follows the system light or dark setting. */
export function useTheme(): Palette {
  const scheme = useColorScheme();
  return scheme === 'dark' ? dark : light;
}

export function statusColor(level: string | null | undefined): string {
  switch (level) {
    case 'ok':
    case 'good':
      return status.good;
    case 'stale':
    case 'warning':
      return status.warning;
    case 'error':
    case 'critical':
    case 'serious':
      return status.critical;
    default:
      return status.off;
  }
}
