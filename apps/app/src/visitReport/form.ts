import type { VisitReport, VisitReportIn } from '@/api/types';
import { localNowIso } from '@/lib/format';

export type Question = VisitReport['questions'][number];

/** The report form as it is typed. Questions and labs are one per line. */
export type Draft = {
  visitKind: string;
  visitDate: string;
  days: number;
  questions: string;
  symptoms: string;
  goals: string;
  labs: string;
};

export function emptyDraft(): Draft {
  return {
    visitKind: '',
    visitDate: localNowIso().slice(0, 10),
    days: 90,
    questions: '',
    symptoms: '',
    goals: '',
    labs: '',
  };
}

/**
 * One question per line. A line ending in a colon is a topic for the lines after it. The website's
 * form reads lines the same way (visit_report/reports.py, questions_from_lines).
 */
export function questionsFromLines(text: string): Question[] {
  let topic = '';
  const out: Question[] = [];
  for (const raw of text.split(/\r?\n/)) {
    const line = raw.trim().replace(/^(?:[-*•]|\d{1,2}[.)])\s+/, '');
    if (line.endsWith(':')) topic = line.slice(0, -1).trim();
    else if (line) out.push({ topic, text: line });
  }
  return out;
}

export function questionsToLines(questions: Question[]): string {
  const lines: string[] = [];
  let topic = '';
  for (const q of questions) {
    if (q.topic !== topic) {
      topic = q.topic;
      lines.push(`${topic}:`);
    }
    lines.push(q.text);
  }
  return lines.join('\n');
}

export function draftFrom(report: VisitReport): Draft {
  return {
    visitKind: report.visit_kind,
    visitDate: report.visit_date,
    days: report.days,
    questions: questionsToLines(report.questions),
    symptoms: report.symptoms,
    goals: report.goals,
    labs: report.labs_to_request.join('\n'),
  };
}

/** What the API takes. Text Claude added (summary and findings) is left out, so a change keeps it. */
export function inputsFrom(draft: Draft): Omit<VisitReportIn, 'summary' | 'findings'> {
  return {
    visit_kind: draft.visitKind.trim(),
    visit_date: draft.visitDate,
    days: draft.days,
    questions: questionsFromLines(draft.questions),
    symptoms: draft.symptoms.trim(),
    goals: draft.goals.trim(),
    labs_to_request: draft.labs
      .split(/\r?\n/)
      .map((l) => l.trim())
      .filter(Boolean),
  };
}
