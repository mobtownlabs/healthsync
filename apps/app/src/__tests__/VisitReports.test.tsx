import { fireEvent, render, screen, waitFor } from '@testing-library/react-native';
import { SafeAreaProvider } from 'react-native-safe-area-context';

import { createApiClient } from '@/api/client';
import type { ReportBlock, VisitReport, VisitReportFull } from '@/api/types';
import { AuthProvider } from '@/auth/AuthProvider';
import { Session } from '@/auth/session';
import { memoryBackend, TokenStore } from '@/auth/tokenStore';
import { confirmAction } from '@/lib/confirm';
import { downloadFile } from '@/lib/download';
import readout from '@/readout/__fixtures__/readout.json';
import ReadoutScreen from '@/screens/ReadoutScreen';
import { draftFrom, inputsFrom, questionsFromLines, questionsToLines } from '@/visitReport/form';

jest.mock('expo-print', () => ({ printAsync: jest.fn(async () => undefined) }));
jest.mock('@/lib/download', () => ({ downloadFile: jest.fn(async () => true) }));
jest.mock('@/lib/confirm', () => ({ confirmAction: jest.fn(async () => true) }));

const REPORT: VisitReport = {
  id: 7,
  title: 'Endocrinology visit report, Oct 1, 2026',
  visit_kind: 'Endocrinology',
  visit_date: '2026-10-01',
  days: 90,
  questions: [
    { topic: '', text: 'When next?' },
    { topic: 'Sleep', text: 'Why so short?' },
  ],
  symptoms: 'Made-up symptom',
  goals: 'A plan',
  labs_to_request: ['A1c'],
  summary: '',
  findings: [],
  source: 'app',
  filename: 'visit-report-2026-10-01.pdf',
  created_at: '2026-09-30T08:00:00',
  updated_at: '2026-09-30T08:00:00',
};

const FULL: VisitReportFull = {
  ...REPORT,
  content: {
    title: REPORT.title,
    name: 'Sam Example',
    prepared: 'Sep 30, 2026',
    period: {
      start: '2026-07-03',
      end: '2026-09-30',
      days: 90,
      prior_start: '2026-04-04',
      prior_end: '2026-07-02',
    },
    summary: {
      paragraph: 'This report covers made-up dates.',
      bullets: [{ label: 'Labs.', text: 'A1c was 5.5%.' }],
      wants: { label: 'What Sam would like from this visit.', text: 'A plan' },
    },
    sections: [
      {
        key: 'labs',
        title: 'Labs',
        blocks: [
          { kind: 'text', text: 'The most recent results are made up.' },
          { kind: 'chart', title: 'A1c was 5.5%', subtitle: 'Two results.', note: '' },
          { kind: 'table', columns: ['Test', 'Latest'], rows: [['TSH', '1.9 mIU/L']] },
          { kind: 'questions', groups: [{ topic: 'Sleep', items: ['Why so short?'] }] },
          { kind: 'checklist', items: ['Vitamin D'] },
        ] as unknown as ReportBlock[],
      },
    ],
    footer: 'This report describes the data and is not a diagnosis.',
  },
};

type Call = { method: string; path: string; body: unknown };

async function renderReports(listed: VisitReport[], refuse?: string) {
  const calls: Call[] = [];
  const session = new Session(new TokenStore(memoryBackend()), 'http://test.invalid');
  const api = createApiClient('http://test.invalid', session, async (req: Request) => {
    const path = new URL(req.url).pathname.replace('/api/v1', '');
    const text = req.method === 'GET' ? '' : await req.clone().text();
    const body = text ? JSON.parse(text) : null;
    calls.push({ method: req.method, path, body });
    const reply = (payload: unknown, code = 200) =>
      new Response(JSON.stringify(payload), {
        status: code,
        headers: { 'Content-Type': 'application/json' },
      });
    if (path === '/readout') return reply(readout);
    if (path === '/visit-reports' && req.method === 'GET') return reply(listed);
    if (path === '/visit-reports')
      return refuse
        ? reply({ error: { code: 'invalid', message: refuse } }, 400)
        : reply(REPORT, 201);
    if (path === '/visit-reports/7' && req.method === 'GET') return reply(FULL);
    if (path === '/visit-reports/7' && req.method === 'PATCH') return reply(REPORT);
    if (path === '/visit-reports/7') return reply({ message: 'Report deleted.' });
    return reply({});
  });
  await render(
    <SafeAreaProvider
      initialMetrics={{
        frame: { x: 0, y: 0, width: 390, height: 844 },
        insets: { top: 0, left: 0, right: 0, bottom: 0 },
      }}
    >
      <AuthProvider session={session} api={api}>
        <ReadoutScreen />
      </AuthProvider>
    </SafeAreaProvider>,
  );
  await fireEvent.press(await screen.findByText('Visit reports'));
  return calls;
}

it('reads questions from lines, with topics, and writes them back', () => {
  const text = 'When next?\nSleep:\nWhy so short?';
  expect(questionsFromLines('When next?\n\nSleep:\n- Why so short?\n')).toEqual(REPORT.questions);
  expect(questionsToLines(REPORT.questions)).toBe(text);
  expect(inputsFrom(draftFrom(REPORT))).toEqual({
    visit_kind: 'Endocrinology',
    visit_date: '2026-10-01',
    days: 90,
    questions: REPORT.questions,
    symptoms: 'Made-up symptom',
    goals: 'A plan',
    labs_to_request: ['A1c'],
  });
});

it('makes a report, shows it and downloads the PDF', async () => {
  const calls = await renderReports([]);
  await fireEvent.press(await screen.findByText('Make a report'));
  await fireEvent.changeText(screen.getByLabelText('Kind of visit'), ' Endocrinology ');
  await fireEvent.changeText(screen.getByLabelText('Questions for the visit'), 'Sleep:\nWhy?');
  await fireEvent.changeText(screen.getByLabelText('Labs to request'), 'A1c\n\nTSH');
  await fireEvent.press(screen.getByText('Save the report'));
  expect(await screen.findByText('This report covers made-up dates.')).toBeTruthy();
  const post = calls.find((c) => c.method === 'POST');
  expect(post?.body).toMatchObject({
    visit_kind: 'Endocrinology',
    days: 90,
    questions: [{ topic: 'Sleep', text: 'Why?' }],
    labs_to_request: ['A1c', 'TSH'],
  });
  for (const text of ['A1c was 5.5%', '1.9 mIU/L', '1. Why so short?', '☐ Vitamin D'])
    expect(screen.getByText(text)).toBeTruthy();

  await fireEvent.press(screen.getByText('Download PDF'));
  await waitFor(() => expect(downloadFile).toHaveBeenCalledTimes(1));
  expect(jest.mocked(downloadFile).mock.calls[0]![1]).toMatchObject({
    path: '/api/v1/visit-reports/7/pdf',
    mimeType: 'application/pdf',
  });
  jest.mocked(downloadFile).mockRejectedValueOnce(new Error('network'));
  await fireEvent.press(screen.getByText('Download PDF'));
  expect(await screen.findByText('Could not download the report. Try again.')).toBeTruthy();
});

it('keeps what was typed when the server refuses it', async () => {
  await renderReports([], 'Say what kind of visit it is.');
  await fireEvent.press(await screen.findByText('Make a report'));
  await fireEvent.changeText(screen.getByLabelText('Kind of visit'), 'Eye');
  await fireEvent.changeText(screen.getByLabelText('Symptoms'), 'Keep me');
  await fireEvent.press(screen.getByText('Save the report'));
  expect(await screen.findByText('Say what kind of visit it is.')).toBeTruthy();
  expect(screen.getByDisplayValue('Keep me')).toBeTruthy();
});

it('opens, changes and deletes an earlier report', async () => {
  const calls = await renderReports([REPORT]);
  await fireEvent.press(await screen.findByText(REPORT.title));
  await fireEvent.press(await screen.findByText('Change'));
  expect(screen.getByDisplayValue('When next?\nSleep:\nWhy so short?')).toBeTruthy();
  await fireEvent.changeText(screen.getByLabelText('What you would like from this visit'), 'New');
  await fireEvent.press(screen.getByText('Save the report'));
  await waitFor(() =>
    expect(calls.find((c) => c.method === 'PATCH')?.body).toMatchObject({ goals: 'New' }),
  );
  await fireEvent.press(await screen.findByText('Delete'));
  await waitFor(() => expect(confirmAction).toHaveBeenCalled());
  await waitFor(() => expect(calls.some((c) => c.method === 'DELETE')).toBe(true));
  expect(await screen.findByText('Report deleted.')).toBeTruthy();
});
