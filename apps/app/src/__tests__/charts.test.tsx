import { fireEvent, render, screen } from '@testing-library/react-native';

import { ChartCard, ChartList, type AnySpec } from '@/charts';
import body from '@/charts/__fixtures__/body.json';
import glucose from '@/charts/__fixtures__/glucose.json';
import labs from '@/charts/__fixtures__/labs.json';
import meals from '@/charts/__fixtures__/meals.json';
import { hbarLayout } from '@/charts/HbarChart';
import { lineLayout, lineTip } from '@/charts/LineChart';
import {
  dateTicks,
  fitText,
  fmt,
  niceTicks,
  parseDay,
  spreadLabels,
  weekLabel,
} from '@/charts/scale';
import { scatterLayout } from '@/charts/ScatterChart';
import type { HbarSpec, LineSpec, ScatterSpec } from '@/charts/types';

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
