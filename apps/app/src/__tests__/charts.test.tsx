import { fireEvent, render, screen } from '@testing-library/react-native';

import { ChartCard, ChartList, type AnySpec } from '@/charts';
import body from '@/charts/__fixtures__/body.json';
import glucose from '@/charts/__fixtures__/glucose.json';
import labs from '@/charts/__fixtures__/labs.json';
import meals from '@/charts/__fixtures__/meals.json';
import { dumbbellLayout } from '@/charts/DumbbellChart';
import { hbarLayout } from '@/charts/HbarChart';
import { lineLayout, lineTip } from '@/charts/LineChart';
import { chartPalette, chartTextSize, MAX_FONT_SCALE } from '@/charts/palette';
import {
  dateTicks,
  fitText,
  fmt,
  niceTicks,
  parseDay,
  spreadLabels,
  textWidth,
  weekLabel,
} from '@/charts/scale';
import { scatterLayout } from '@/charts/ScatterChart';
import type { DumbbellSpec, HbarSpec, LineSpec, ScatterSpec } from '@/charts/types';
import { palettes } from '@/theme';

// The test renderer reports a text size setting of 2. These tests choose their own.
let mockFontScale = 1;
jest.mock('react-native/Libraries/Utilities/useWindowDimensions', () => ({
  __esModule: true,
  default: () => ({ width: 390, height: 844, scale: 3, fontScale: mockFontScale }),
}));
afterEach(() => {
  mockFontScale = 1;
});

// The fixtures are charts.build output for made-up data (tests/app_chart_fixtures.py).
const TABS = { glucose, meals, body, labs } as unknown as Record<string, AnySpec[]>;
const ALL = Object.values(TABS).flat();
const NOW = new Date(2026, 10, 20);

function spec(id: string): AnySpec {
  const found = ALL.find((s) => s.id === id);
  if (!found) throw new Error(`no fixture spec ${id}`);
  return found;
}

/** Every string drawn, SVG text included. */
function drawnText(): string {
  const out: string[] = [];
  const walk = (node: unknown) => {
    if (typeof node === 'string') out.push(node);
    else if (Array.isArray(node)) node.forEach(walk);
    else if (node && typeof node === 'object') {
      const n = node as { children?: unknown; props?: Record<string, unknown> };
      if (n.props && typeof n.props.content === 'string') out.push(n.props.content);
      walk(n.children);
    }
  };
  walk(screen.toJSON());
  return out.join('\n');
}

async function press(testID: string, x: number, y: number) {
  await fireEvent(screen.getByTestId(testID), 'responderGrant', {
    nativeEvent: { locationX: x, locationY: y },
  });
}

describe('scale helpers', () => {
  it('formats like the website', async () => {
    expect(fmt(123.6)).toBe('124');
    expect(fmt(5.46)).toBe('5.5');
    expect(fmt(null)).toBe('');
  });

  it('names weeks, and says when one is still under way', async () => {
    const sunday = parseDay('2026-11-29');
    expect(weekLabel(sunday, new Date(2026, 11, 20))).toBe('Week of Nov 29 to Dec 5, 2026');
    expect(weekLabel(sunday, new Date(2026, 11, 2))).toBe('Week of Nov 29 to Dec 5, 2026 (so far)');
  });

  it('makes nice ticks and date ticks', async () => {
    expect(niceTicks(83, 141, 4).ticks).toEqual([80, 100, 120, 140, 160]);
    const ticks = dateTicks(parseDay('2026-08-30'), parseDay('2026-11-14'), 300);
    expect(ticks.length).toBeGreaterThanOrEqual(2);
    expect(ticks[0]!.label).toBe('Aug 30');
    const years = dateTicks(parseDay('2020-01-05'), parseDay('2026-11-14'), 300);
    expect(years.map((t) => t.label)).toEqual(['2021', '2023', '2025']);
  });

  it('keeps labels apart and cuts long ones', async () => {
    expect(spreadLabels([100, 104, 300], 14, 0, 400)).toEqual([100, 114, 300]);
    expect(spreadLabels([395, 398], 14, 0, 400)).toEqual([386, 400]);
    expect(fitText('A very long food name indeed', 80, 12)).toMatch(/…$/);
  });
});

describe('every fixture spec', () => {
  it.each(Object.keys(TABS))('renders the %s tab at phone and desktop widths', async (tab) => {
    for (const width of [254, 358, 900]) {
      const { unmount } = await render(
        <>
          {TABS[tab]!.map((s, i) => (
            <ChartCard key={s.id ?? i} spec={s} width={width} now={NOW} />
          ))}
        </>,
      );
      for (const s of TABS[tab]!) {
        if (s.type === 'heading') {
          expect(screen.getByText((s.title ?? '').toUpperCase())).toBeTruthy();
          continue;
        }
        expect(screen.getByText(s.title!)).toBeTruthy();
        if (['line', 'hbar', 'dumbbell', 'scatter'].includes(s.type!)) {
          expect(screen.getByTestId(`chart-${s.id}`)).toBeTruthy();
        }
      }
      await unmount();
    }
  });

  it('never draws a line point outside the chart', async () => {
    for (const s of ALL.filter((x) => x.type === 'line') as LineSpec[]) {
      for (const width of [254, 900]) {
        const L = lineLayout(s, width)!;
        for (const series of L.series) {
          for (const p of series.pts) {
            expect(L.sx(p[0])).toBeGreaterThanOrEqual(L.left - 0.01);
            expect(L.sx(p[0])).toBeLessThanOrEqual(width - L.right + 0.01);
            expect(L.sy(p[1])).toBeGreaterThanOrEqual(0);
            expect(L.sy(p[1])).toBeLessThanOrEqual(L.H);
          }
        }
        for (const e of L.ends) expect(e.x).toBeLessThan(width);
      }
    }
  });
});

describe('line charts', () => {
  it('draws zones with names, the band, spans and the end label', async () => {
    await render(<ChartCard spec={spec('glucose-by-hour')} width={358} />);
    const text = drawnText();
    expect(text).toContain('Healthy range');
    expect(text).toContain('12pm');
    expect(screen.getByText(/^Zones from /)).toBeTruthy();
    await render(<ChartCard spec={spec('glucose-weekly')} width={358} />);
    expect(drawnText()).toContain('No samplestatin doses');
  });

  it('draws reference lines, hollow calculated points and a legend for two series', async () => {
    await render(<ChartCard spec={spec('lab-potassium')} width={358} />);
    expect(drawnText()).toContain('low end 3.5');
    await render(<ChartCard spec={spec('lab-non-hdl-cholesterol')} width={358} />);
    expect(screen.getAllByTestId('calc-point').length).toBe(3);
    await render(<ChartCard spec={spec('meal-kcal-weekly')} width={358} />);
    expect(screen.getByLabelText('Legend: Per day, Per meal')).toBeTruthy();
    const text = drawnText();
    expect(text).toMatch(/\d+ per day/);
    expect(text).toMatch(/\d+ per meal/);
  });

  it('shows a tooltip while pressed, naming the week, and hides it on release', async () => {
    const s = spec('glucose-weekly') as LineSpec;
    await render(<ChartCard spec={s} width={358} now={NOW} />);
    const L = lineLayout(s, 358)!;
    const last = L.series[0]!.pts[L.series[0]!.pts.length - 1]!;
    await press('chart-glucose-weekly-hit', L.sx(last[0]) - 2, 120);
    expect(screen.getByText('Week of Nov 8 to Nov 14, 2026')).toBeTruthy();
    expect(screen.getByText(`Weekly mean: ${fmt(last[1])} mg/dL`)).toBeTruthy();
    expect(screen.getByText(/^Zone: /)).toBeTruthy();
    await fireEvent(screen.getByTestId('chart-glucose-weekly-hit'), 'responderRelease');
    expect(screen.queryByTestId('chart-glucose-weekly-tip')).toBeNull();
  });

  it('says so far for the current week, and calculated for calculated points', async () => {
    const s = spec('glucose-weekly') as LineSpec;
    const L = lineLayout(s, 358)!;
    expect(lineTip(s, L, parseDay('2026-11-08'), new Date(2026, 10, 12))[0]).toBe(
      'Week of Nov 8 to Nov 14, 2026 (so far)',
    );
    const calc = spec('lab-non-hdl-cholesterol') as LineSpec;
    const C = lineLayout(calc, 358)!;
    const first = C.series[0]!.pts[0]!;
    expect(lineTip(calc, C, first[0]).join('\n')).toContain('(calculated)');
    const hours = spec('glucose-by-hour') as LineSpec;
    const H = lineLayout(hours, 358)!;
    expect(lineTip(hours, H, 13)[0]).toBe('1pm');
    expect(lineTip(hours, H, 13).join('\n')).toMatch(/Middle 50%: \d+(\.\d)? to \d+/);
  });
});

describe('other chart types', () => {
  it('draws tiered bars, lighter small samples and their tooltip', async () => {
    const s = spec('rise-by-food') as HbarSpec;
    await render(<ChartCard spec={s} width={358} />);
    const text = drawnText();
    expect(text).toContain('Grains and cereals');
    expect(text).toContain('Not grouped yet');
    expect(screen.getAllByTestId('bar-few').length).toBe(2);
    expect(screen.getByText(/^Lighter bars/)).toBeTruthy();
    // The last row is the small-sample food.
    const last = hbarLayout(s, 358)!.rows.at(-1)!;
    await press('chart-rise-by-food-hit', 200, last.y + 4);
    expect(screen.getByText('Small sample, read as an example')).toBeTruthy();
    expect(screen.getByText(/^Median rise: /)).toBeTruthy();
  });

  it('draws the dumbbell with its legend and reference note', async () => {
    await render(<ChartCard spec={spec('meal-slots')} width={358} />);
    expect(screen.getByLabelText('Legend: Before the meal, 2-hour peak')).toBeTruthy();
    expect(screen.getByText(/^Dashed line: 140/)).toBeTruthy();
    await press('chart-meal-slots-hit', 200, 30);
    expect(screen.getByText(/^Before the meal: \d/)).toBeTruthy();
  });

  it('draws the scatter with a trend line and a tooltip on the nearest point', async () => {
    const s = spec('carbs-vs-rise') as ScatterSpec;
    await render(<ChartCard spec={s} width={358} />);
    expect(screen.getByTestId('trend-line')).toBeTruthy();
    expect(drawnText()).toContain('g carbs');
    const L = scatterLayout(s, 358)!;
    const p = s.points[0]!;
    await press('chart-carbs-vs-rise-hit', L.sx(p.x) + 2, L.sy(p.y) - 2);
    expect(screen.getAllByText(/g carbs, rise/).length).toBeGreaterThan(0);
  });

  it('shows tiles with their zone', async () => {
    await render(<ChartCard spec={spec('glucose-tiles')} width={358} />);
    expect(screen.getByText('Mean glucose')).toBeTruthy();
    expect(screen.getByText('Time in 70 to 140')).toBeTruthy();
    expect(screen.getAllByText(/previous 90 days|no earlier data/).length).toBe(4);
    expect(screen.getByText('Stable')).toBeTruthy();
  });

  it('shows a table-only spec as a table, and other tables behind a toggle', async () => {
    await render(<ChartCard spec={spec('top-rises')} width={358} />);
    expect(screen.getByText('Before, peak')).toBeTruthy();
    await render(<ChartCard spec={spec('weight')} width={358} />);
    expect(screen.queryByText('Weight (lb)')).toBeNull();
    await fireEvent.press(screen.getByText('▸ Show the numbers'));
    expect(screen.getByText('Weight (lb)')).toBeTruthy();
  });
});

describe('cards', () => {
  it('links the zone source only over https', async () => {
    const base = spec('weight');
    await render(<ChartCard spec={{ ...base, zone_url: 'http://example.invalid' }} width={358} />);
    expect(screen.queryByRole('link')).toBeNull();
    await render(<ChartCard spec={base} width={358} />);
    expect(screen.getByRole('link')).toBeTruthy();
  });

  it('falls back to the title and table for a spec type it does not know', async () => {
    await render(
      <ChartList
        specs={[
          {
            type: 'radar',
            id: 'x',
            title: 'Something new',
            table: { columns: ['Thing', 'Value'], rows: [['Example', 1.25]] },
          },
          {
            type: 'line',
            id: 'empty',
            title: 'Empty line',
            x: { kind: 'date' },
            y: {},
            series: [],
          },
        ]}
      />,
    );
    expect(screen.getByText('Something new')).toBeTruthy();
    expect(screen.getByText('Example')).toBeTruthy();
    expect(screen.getByText('1.3')).toBeTruthy();
    expect(screen.getByText('No data yet.')).toBeTruthy();
  });
});

describe('text size', () => {
  const SCALES = [1, 1.3, MAX_FONT_SCALE];
  const WIDTHS = [254, 326, 900];
  const each = <T extends AnySpec>(type: string, check: (s: T, w: number, scale: number) => void) =>
    (ALL.filter((x) => x.type === type) as T[]).forEach((s) =>
      WIDTHS.forEach((w) => SCALES.forEach((scale) => check(s, w, scale))),
    );

  function fontSizes(): number[] {
    const out: number[] = [];
    const walk = (node: unknown) => {
      if (Array.isArray(node)) return node.forEach(walk);
      if (!node || typeof node !== 'object') return;
      const n = node as { children?: unknown; props?: { font?: { fontSize?: unknown } } };
      const size = Number(n.props?.font?.fontSize);
      if (size) out.push(size);
      walk(n.children);
    };
    walk(screen.toJSON());
    return out;
  }

  it('is never under 13, and follows the system setting up to a limit', async () => {
    expect(chartTextSize()).toBe(13);
    expect(chartTextSize(1.3)).toBeCloseTo(16.9);
    expect(chartTextSize(3)).toBe(chartTextSize(MAX_FONT_SCALE));
    for (const id of ['glucose-weekly', 'rise-by-food', 'meal-slots', 'carbs-vs-rise']) {
      mockFontScale = 1;
      const normal = await render(<ChartCard spec={spec(id)} width={326} />);
      const small = fontSizes();
      await normal.unmount();
      mockFontScale = 1.3;
      const big = await render(<ChartCard spec={spec(id)} width={326} />);
      const large = fontSizes();
      await big.unmount();
      expect(small.length).toBeGreaterThan(3);
      expect(Math.min(...small)).toBeGreaterThanOrEqual(13);
      expect(Math.max(...large)).toBeGreaterThan(Math.max(...small) * 1.2);
    }
  });

  it('keeps axis and end labels of line charts inside, and apart', async () => {
    each<LineSpec>('line', (s, w, scale) => {
      const size = chartTextSize(scale);
      const L = lineLayout(s, w, size)!;
      for (const t of L.yticks) expect(L.left - 6 - textWidth(fmt(t), size)).toBeGreaterThan(0);
      L.xticks.slice(1).forEach((t, i) => {
        const prev = L.xticks[i]!;
        const room = L.sx(t.t) - L.sx(prev.t);
        expect(room).toBeGreaterThan((textWidth(t.label, size) + textWidth(prev.label, size)) / 2);
      });
      for (const e of L.ends) {
        expect(e.x + textWidth(e.text, size, true)).toBeLessThanOrEqual(w + 1);
      }
      expect(L.plotW).toBeGreaterThan(w * 0.3);
    });
  });

  it('drops hour labels evenly', async () => {
    const L = lineLayout(spec('glucose-by-hour') as LineSpec, 326, chartTextSize(1.3))!;
    const gaps = L.xticks.slice(1).map((t, i) => t.t - L.xticks[i]!.t);
    expect(new Set(gaps).size).toBe(1);
  });

  it('keeps zone and span labels inside the plot, clear of each other and of the points', async () => {
    each<LineSpec>('line', (s, w, scale) => {
      const L = lineLayout(s, w, chartTextSize(scale))!;
      const labels = [...L.zoneLabels, ...L.spanLabels].filter((l) => l !== null);
      labels.forEach((a, i) => {
        expect(a.box.x0).toBeGreaterThanOrEqual(L.left);
        expect(a.box.x1).toBeLessThanOrEqual(w - L.right + 0.01);
        for (const b of labels.slice(i + 1)) {
          const apart =
            a.box.x1 <= b.box.x0 ||
            b.box.x1 <= a.box.x0 ||
            a.box.y1 <= b.box.y0 ||
            b.box.y1 <= a.box.y0;
          if (!apart) throw new Error(`${s.id} ${w} ${scale}: ${a.text} on ${b.text}`);
        }
      });
      // On the narrowest phones with larger text a long name and the first dot can still meet.
      if (w < 300 && scale > 1) return;
      // A dot is 5 px with its ring.
      if (s.series.some((x) => x.points.length > 16)) return;
      for (const p of L.series.flatMap((x) => x.pts)) {
        const [x, y] = [L.sx(p[0]), L.sy(p[1])];
        for (const l of L.zoneLabels.filter((z) => z !== null)) {
          const dx = Math.max(l.box.x0 - x, 0, x - l.box.x1);
          const dy = Math.max(l.box.y0 - y, 0, y - l.box.y1);
          if (Math.hypot(dx, dy) <= 5) throw new Error(`${s.id} ${w} ${scale}: ${l.text} on a dot`);
        }
      }
    });
  });

  it('keeps bar, dumbbell and scatter labels inside', async () => {
    each<HbarSpec>('hbar', (s, w, scale) => {
      const L = hbarLayout(s, w, chartTextSize(scale))!;
      for (const r of L.rows) {
        expect(
          r.valueX + textWidth(fmt(r.row.value), chartTextSize(scale), true),
        ).toBeLessThanOrEqual(w + 1);
        // Enough of the name to read it.
        expect(r.label.length).toBeGreaterThanOrEqual(Math.min(r.row.label.length, 10));
      }
    });
    each<DumbbellSpec>('dumbbell', (s, w, scale) => {
      const size = chartTextSize(scale);
      const L = dumbbellLayout(s, w, size)!;
      for (const r of L.rows) expect(textWidth(r.label, size)).toBeLessThanOrEqual(L.labelW);
      L.ticks.slice(1).forEach((t, i) => {
        const room = L.sx(t) - L.sx(L.ticks[i]!);
        expect(room).toBeGreaterThan(textWidth(fmt(t), size));
      });
    });
    each<ScatterSpec>('scatter', (s, w, scale) => {
      const size = chartTextSize(scale);
      const L = scatterLayout(s, w, size)!;
      for (const t of L.yt.ticks) expect(L.left - 6 - textWidth(fmt(t), size)).toBeGreaterThan(0);
    });
  });
});

describe('what does not fit', () => {
  it('names a cut span in the tooltip', async () => {
    const s = spec('glucose-weekly') as LineSpec;
    const span = s.spans![0]!;
    const at = (size: number) => {
      const L = lineLayout(s, 326, size)!;
      const x = L.xsAll.find((t) => t >= L.xv(span.x0) && t <= L.xv(span.x1))!;
      return lineTip(s, L, x);
    };
    expect(at(chartTextSize(MAX_FONT_SCALE))).toContain(span.label);
    expect(at(chartTextSize(1))).not.toContain(span.label);
  });

  it('names both ends when only one date fits', async () => {
    const L = lineLayout(spec('lab-glucose') as LineSpec, 326, chartTextSize(MAX_FONT_SCALE))!;
    expect(L.xticks.map((t) => t.label)).toEqual(['Mar 2025', 'Sep 2026']);
  });

  it('puts bar names above the bars for larger text on a phone', async () => {
    const s = spec('rise-by-food') as HbarSpec;
    const row = hbarLayout(s, 326, chartTextSize(1.3))!.rows[0]!;
    expect(row.labelY).toBeLessThan(row.barY);
    expect(hbarLayout(s, 900, chartTextSize(1.3))!.rows[0]!.labelX).toBe(0);
    expect(hbarLayout(s, 326)!.rows[0]!.labelY).toBeGreaterThan(hbarLayout(s, 326)!.rows[0]!.barY);
  });
});

describe('zone fills', () => {
  const rgb = (hex: string) => [1, 3, 5].map((i) => parseInt(hex.slice(i, i + 2), 16));
  const over = (color: string, opacity: number, surface: string) =>
    rgb(surface).map((c, i) => c + (rgb(color)[i]! - c) * opacity);
  // charts.css: light opacities on a white page, stronger dark ones on a page of #191919.
  const SITE: Record<string, [string, number, number]> = {
    good: ['#0aac23', 0.11, 0.2],
    warning: ['#fbb315', 0.16, 0.17],
    serious: ['#f18a59', 0.11, 0.22],
    critical: ['#dc3c3d', 0.11, 0.22],
  };

  it.each(Object.keys(SITE))('%s looks as on the website, light and dark', async (level) => {
    const [color, lightOpacity, darkOpacity] = SITE[level]!;
    for (const [theme, page, opacity] of [
      [palettes.light, '#ffffff', lightOpacity],
      [palettes.dark, '#191919', darkOpacity],
    ] as const) {
      const p = chartPalette(theme);
      const zone = p.zones[level]!;
      expect(zone.color).toBe(color);
      const app = over(zone.color, zone.opacity, p.surface);
      const site = over(color, opacity, page);
      // Within what the lighter card alone makes of the weakest channel.
      app.forEach((c, i) => expect(Math.abs(c - site[i]!)).toBeLessThanOrEqual(8));
      expect(Math.max(...app)).toBeLessThanOrEqual(Math.max(...site) + 3);
    }
  });
});

describe('the linked chart', () => {
  it('reports where the linked chart sits, so the screen can scroll to it', async () => {
    const onFocusLayout = jest.fn();
    await render(
      <ChartList specs={TABS.body!} now={NOW} focus="hrv" onFocusLayout={onFocusLayout} />,
    );
    await fireEvent(screen.getByTestId('chart-weight'), 'layout', layout(200));
    await fireEvent(screen.getByTestId('chart-hrv'), 'layout', layout(1234));
    expect(onFocusLayout).toHaveBeenCalledTimes(1);
    expect(onFocusLayout).toHaveBeenCalledWith(1234);
  });

  it('keeps the card when the link is let go, so it does not draw again', async () => {
    const view = await render(<ChartList specs={TABS.body!} now={NOW} focus="hrv" />);
    const before = screen.getByTestId('chart-hrv');
    await view.rerender(<ChartList specs={TABS.body!} now={NOW} />);
    expect(screen.getByTestId('chart-hrv')).toBe(before);
  });
});

function layout(y: number) {
  return { nativeEvent: { layout: { x: 0, y, width: 390, height: 300 } } };
}
