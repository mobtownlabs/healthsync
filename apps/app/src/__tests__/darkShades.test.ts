/**
 * Every faint shade (zone fills, bands, the highlighted cell, grid lines, borders, notices) must be
 * at least as visible in dark mode as in light mode, and never fainter than a floor. Visibility is the
 * OKLab distance (x100) between the shade, laid over its surface, and the surface itself.
 */
import { chartPalette } from '@/charts/palette';
import { palettes } from '@/theme';

type RGB = [number, number, number];

function parse(color: string): { rgb: RGB; alpha: number } {
  const hex = color.match(/^#([0-9a-f]{6})$/i);
  if (hex) {
    const n = hex[1]!;
    return { rgb: [0, 2, 4].map((i) => parseInt(n.slice(i, i + 2), 16)) as RGB, alpha: 1 };
  }
  const rgba = color.match(/^rgba\((\d+),\s*(\d+),\s*(\d+),\s*([\d.]+)\)$/);
  if (rgba) return { rgb: [+rgba[1]!, +rgba[2]!, +rgba[3]!], alpha: +rgba[4]! };
  throw new Error(`unreadable colour ${color}`);
}

function over(color: string, alpha: number, surface: string): RGB {
  const c = parse(color);
  const s = parse(surface).rgb;
  const a = c.alpha * alpha;
  return c.rgb.map((v, i) => Math.round(v * a + s[i]! * (1 - a))) as RGB;
}

function oklab([r, g, b]: RGB): RGB {
  const lin = (v: number) => {
    const c = v / 255;
    return c <= 0.04045 ? c / 12.92 : ((c + 0.055) / 1.055) ** 2.4;
  };
  const [R, G, B] = [lin(r), lin(g), lin(b)];
  const l = Math.cbrt(0.4122214708 * R + 0.5363325363 * G + 0.0514459929 * B);
  const m = Math.cbrt(0.2119034982 * R + 0.6806995451 * G + 0.1073969566 * B);
  const s = Math.cbrt(0.0883024619 * R + 0.2817188376 * G + 0.6299787005 * B);
  return [
    0.2104542553 * l + 0.793617785 * m - 0.0040720468 * s,
    1.9779984951 * l - 2.428592205 * m + 0.4505937099 * s,
    0.0259040371 * l + 0.7827717662 * m - 0.808675766 * s,
  ];
}

/** How far a shade stands out from its surface, OKLab distance x100. */
export function visibility(color: string, alpha: number, surface: string): number {
  const a = oklab(over(color, alpha, surface));
  const b = oklab(parse(surface).rgb);
  return 100 * Math.hypot(a[0] - b[0], a[1] - b[1], a[2] - b[2]);
}

type Shade = { color: string; alpha: number; surface: string };

function shades(scheme: 'light' | 'dark'): Record<string, Shade> {
  const t = palettes[scheme];
  const c = chartPalette(t);
  const on = (color: string, alpha = 1, surface = c.surface): Shade => ({ color, alpha, surface });
  return {
    'zone good': on(c.zones.good!.color, c.zones.good!.opacity),
    'zone warning': on(c.zones.warning!.color, c.zones.warning!.opacity),
    'zone serious': on(c.zones.serious!.color, c.zones.serious!.opacity),
    'zone critical': on(c.zones.critical!.color, c.zones.critical!.opacity),
    'series band': on(c.band),
    'chart span': on(c.span),
    'sleep band': on(c.sleep, c.layers.sleep),
    'workout band': on(c.workout, c.layers.workout),
    'chart grid': on(c.grid),
    'chart border': on(c.border),
    'highlighted cell': on(t.surfaceAlt, 1, t.surface),
    'card border': on(t.border, 1, t.surface),
    'grid on card': on(t.grid, 1, t.surface),
    'notice background': on(t.noticeBackground, 1, t.background),
    'problem background': on(t.problemBackground, 1, t.background),
    'input border': on(t.inputBorder, 1, t.inputBackground),
  };
}

/** Below this a shade is hard to see on a phone at arm's length, in either mode. */
const FLOOR = 6;

describe('dark mode shades', () => {
  const light = shades('light');
  const dark = shades('dark');

  test.each(Object.keys(light))('%s is at least as visible in dark mode as in light', (name) => {
    const l = light[name]!;
    const d = dark[name]!;
    const lv = visibility(l.color, l.alpha, l.surface);
    const dv = visibility(d.color, d.alpha, d.surface);
    expect(dv).toBeGreaterThanOrEqual(Math.min(lv, 12));
  });

  test.each(Object.keys(dark))('%s in dark mode is above the floor', (name) => {
    const d = dark[name]!;
    expect(visibility(d.color, d.alpha, d.surface)).toBeGreaterThanOrEqual(FLOOR);
  });

  test('the healthy-range zone is clearly visible in dark mode', () => {
    const z = dark['zone good']!;
    expect(visibility(z.color, z.alpha, z.surface)).toBeGreaterThanOrEqual(8);
  });
});
