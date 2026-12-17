import { readoutDocument, type ReadoutBlock } from '@/readout/document';
import { readoutHtml } from '@/readout/html';
import type { Readout } from '@/api/types';

// The server's answer for the made-up data in tests/test_readout.py.
import fixture from '@/readout/__fixtures__/readout.json';

const READOUT = fixture as Readout;

function blocks(r: Readout, title: string): ReadoutBlock[] {
  return readoutDocument(r).sections.find((s) => s.title === title)!.blocks;
}

function rows(r: Readout, title: string): string[][] {
  return blocks(r, title).flatMap((b) => (b.kind === 'table' ? b.rows : []));
}

describe('readoutDocument', () => {
  it('writes every section in plain words, never raw field names', () => {
    const doc = readoutDocument(READOUT, 'Sam Example');
    expect(doc.title).toBe('Health data readout for Sam Example');
    expect(doc.lede).toBe(
      'Jul 3, 2026 to Sep 30, 2026, 90 days. Compared with the 90 days before, Apr 4, 2026 to Jul 2, 2026.',
    );
    expect(doc.sections.map((s) => s.title)).toEqual([
      'About',
      'Glucose',
      'Meals',
      'Weight and body composition',
      'Blood pressure',
      'Sleep and recovery',
      'Activity',
      'Medications',
      'Labs',
      'What is missing',
      'Notes',
    ]);
    const all = JSON.stringify(doc);
    expect(all).not.toMatch(/undefined|NaN|\[object/);
    expect(all).not.toMatch(/mg_dl|has_data|_pct/);
  });

  it('shows values with units and signed changes', () => {
    const glucose = rows(READOUT, 'Glucose').find((r) => r[0] === 'Mean glucose')!;
    expect(glucose[2]).toBe('100 mg/dL');
    expect(glucose[3]).toMatch(/^\+\d/);
    expect(rows(READOUT, 'Sleep and recovery')).toContainEqual([
      'HRV, Oura',
      '40 ms',
      '30 ms',
      '+10 ms',
    ]);
    // Measures nobody recorded are left out of the sleep table.
    expect(rows(READOUT, 'Sleep and recovery').map((r) => r[0])).not.toContain('HRV, Garmin');
    expect(rows(READOUT, 'Medications')[0]).toEqual([
      'examplemed',
      '6',
      'Jul 6, 2026',
      'Sep 7, 2026',
      '7 days',
      '2.5 mg from Jul 6, 2026; 5 mg from Jul 27, 2026',
      '35 days, Jul 27, 2026 to Aug 31, 2026',
    ]);
    expect(rows(READOUT, 'Labs')[0]!.slice(0, 5)).toEqual([
      'Hemoglobin A1c',
      '5.6 %',
      'Sep 1, 2026',
      '5.9 %',
      'Jan 10, 2026',
    ]);
  });

  it('says so when a section has no data', () => {
    const none = { has_data: false } as const;
    const empty: Readout = {
      ...READOUT,
      profile: { age: null, sex: null, height_cm: null, medications: [], timezone: 'UTC' },
      glucose: none,
      meals: none,
      weight: none,
      blood_pressure: none,
      sleep: none,
      activity: none,
      medications: { has_data: false, drugs: [], listed_without_doses: ['OtherMed'] },
      labs: { has_data: false, in_period: 0, results: [] },
      data_gaps: [],
    };
    expect(blocks(empty, 'Glucose')).toEqual([
      { kind: 'text', text: 'No glucose readings in this period.', muted: true },
    ]);
    expect(JSON.stringify(blocks(empty, 'Medications'))).toContain('OtherMed');
    expect(rows(empty, 'About')).toEqual([['not set', 'not set', 'not set', 'none listed']]);
    expect(JSON.stringify(blocks(empty, 'What is missing'))).toContain(
      'Every source is up to date.',
    );
  });
});

describe('readoutHtml', () => {
  it('holds every section and escapes what people typed', () => {
    const risky = structuredClone(READOUT);
    if (!risky.meals.has_data) throw new Error('the fixture has meals');
    risky.meals.largest_rises[0]!.description = '<img src=x onerror="alert(1)"> & toast';
    const html = readoutHtml(readoutDocument(risky, '<b>Sam</b>'));
    expect(html).not.toContain('<img');
    expect(html).not.toContain('<b>');
    expect(html).toContain('&lt;img src=x onerror=&quot;alert(1)&quot;&gt; &amp; toast');
    expect(html.match(/<h2>/g)).toHaveLength(11);
  });
});
