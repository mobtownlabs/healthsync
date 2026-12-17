import { useState } from 'react';
import { ActivityIndicator, Platform, Pressable, StyleSheet, View } from 'react-native';

import { unwrap } from '@/api/client';
import type { ReportBlock, VisitReport, VisitReportFull, VisitReportIn } from '@/api/types';
import { errorMessage, useApi } from '@/api/useApi';
import { useAuth } from '@/auth/AuthProvider';
import {
  AppText,
  Button,
  Card,
  ChoiceChips,
  DataTable,
  DateTimeField,
  ErrorBanner,
  FeedbackBanner,
  SectionHeader,
  useScrollToTop,
  TextField,
  type Feedback,
} from '@/components/ui';
import { confirmAction } from '@/lib/confirm';
import { downloadFile } from '@/lib/download';
import { formatDate } from '@/lib/format';
import { space, useTheme } from '@/theme';

import { draftFrom, emptyDraft, inputsFrom, type Draft } from './form';

const PERIODS = [30, 90, 180, 365];

type Step =
  { name: 'list' } | { name: 'form'; report?: VisitReport } | { name: 'report'; id: number };

/** Make a report for a clinician, see what it says and download the PDF the server draws. */
export function VisitReports() {
  const [view, setView] = useState<Step>({ name: 'list' });
  const scrollToTop = useScrollToTop();
  const [feedback, setFeedback] = useState<Feedback>(null);

  function go(next: Step, message: Feedback = null) {
    setFeedback(message);
    setView(next);
    scrollToTop(); // the form is long, and its button is at the end
  }

  return (
    <View style={styles.stack}>
      <FeedbackBanner value={feedback} />
      {view.name === 'list' ? (
        <ReportList
          onOpen={(id) => go({ name: 'report', id })}
          onNew={() => go({ name: 'form' })}
        />
      ) : view.name === 'form' ? (
        <ReportForm
          report={view.report}
          onSaved={(id) => go({ name: 'report', id })}
          onCancel={() =>
            go(view.report ? { name: 'report', id: view.report.id } : { name: 'list' })
          }
        />
      ) : (
        <ReportView
          id={view.id}
          onChange={(report) => go({ name: 'form', report })}
          onBack={() => go({ name: 'list' })}
          onDeleted={() => go({ name: 'list' }, { ok: true, message: 'Report deleted.' })}
        />
      )}
    </View>
  );
}

function ReportList({ onOpen, onNew }: { onOpen: (id: number) => void; onNew: () => void }) {
  const { data, error, loading, reload } = useApi((api) =>
    unwrap(api.GET('/api/v1/visit-reports')),
  );
  return (
    <View style={styles.stack}>
      <AppText>
        A PDF for a clinician, with a summary, charts, tables and your questions. It covers the days
        up to the visit, or up to today when the visit is still ahead. Claude can make one too, with
        the healthsync connector.
      </AppText>
      <Button title="Make a report" onPress={onNew} />
      {error ? <ErrorBanner message={error} onRetry={() => reload()} /> : null}
      {loading ? <Loading /> : null}
      {data?.map((r) => (
        <Pressable
          key={r.id}
          onPress={() => onOpen(r.id)}
          accessibilityRole="button"
          accessibilityHint="Opens the report"
          style={({ pressed }) => pressed && styles.pressed}
        >
          <Card>
            <AppText bold>{r.title}</AppText>
            <AppText variant="small" tone="secondary">
              {`${r.days} days. ${r.source === 'mcp' ? 'Made with Claude' : 'Made'} on ${formatDate(r.created_at)}.`}
            </AppText>
          </Card>
        </Pressable>
      ))}
    </View>
  );
}

function ReportForm({
  report,
  onSaved,
  onCancel,
}: {
  report?: VisitReport;
  onSaved: (id: number) => void;
  onCancel: () => void;
}) {
  const { api } = useAuth();
  const [draft, setDraft] = useState<Draft>(() => (report ? draftFrom(report) : emptyDraft()));
  const [saving, setSaving] = useState(false);
  const [failed, setFailed] = useState<string | null>(null);
  const set = (change: Partial<Draft>) => setDraft((d) => ({ ...d, ...change }));
  const periods = [...new Set([...PERIODS, draft.days])].sort((a, b) => a - b);

  async function save() {
    setFailed(null);
    if (!draft.visitKind.trim() || !draft.visitDate) {
      setFailed('Say what kind of visit it is and choose its date.');
      return;
    }
    setSaving(true);
    try {
      // The generated types require every field, though the API does not.
      const body = inputsFrom(draft) as VisitReportIn;
      const saved = await unwrap(
        report
          ? api.PATCH('/api/v1/visit-reports/{report_id}', {
              params: { path: { report_id: String(report.id) } },
              body,
            })
          : api.POST('/api/v1/visit-reports', { body }),
      );
      onSaved(saved.id);
    } catch (err) {
      setFailed(errorMessage(err));
      setSaving(false);
    }
  }

  return (
    <View style={styles.stack}>
      <SectionHeader title={report ? 'Change the report' : 'New report'} />
      <TextField
        label="Kind of visit"
        value={draft.visitKind}
        onChangeText={(visitKind) => set({ visitKind })}
        placeholder="Primary care"
        maxLength={60}
      />
      <DateTimeField
        label="Date of the visit"
        dateOnly
        value={draft.visitDate}
        onChange={(visitDate) => set({ visitDate })}
      />
      <View style={styles.field}>
        <AppText variant="small" bold>
          Period
        </AppText>
        <ChoiceChips
          label="Period"
          options={periods.map((d) => ({ value: String(d), label: `${d} days` }))}
          value={String(draft.days)}
          onChange={(d) => set({ days: Number(d) })}
        />
      </View>
      <TextField
        label="Questions for the visit"
        hint="One on each line. To group them, put a topic on its own line ending with a colon, such as Sleep:"
        value={draft.questions}
        onChangeText={(questions) => set({ questions })}
        multiline
        style={styles.tall}
      />
      <TextField
        label="Symptoms"
        hint="What you have noticed, when it began and how often"
        value={draft.symptoms}
        onChangeText={(symptoms) => set({ symptoms })}
        maxLength={4000}
        multiline
        style={styles.medium}
      />
      <TextField
        label="What you would like from this visit"
        value={draft.goals}
        onChangeText={(goals) => set({ goals })}
        maxLength={2000}
        multiline
        style={styles.medium}
      />
      <TextField
        label="Labs to request"
        hint="One on each line"
        value={draft.labs}
        onChangeText={(labs) => set({ labs })}
        multiline
        style={styles.medium}
      />
      {failed ? <ErrorBanner message={failed} /> : null}
      <View style={styles.actions}>
        <Button title="Save the report" onPress={() => void save()} loading={saving} />
        <Button title="Cancel" variant="secondary" onPress={onCancel} disabled={saving} />
      </View>
    </View>
  );
}

function ReportView({
  id,
  onChange,
  onBack,
  onDeleted,
}: {
  id: number;
  onChange: (report: VisitReport) => void;
  onBack: () => void;
  onDeleted: () => void;
}) {
  const { api, session } = useAuth();
  const [busy, setBusy] = useState<'download' | 'delete' | null>(null);
  const [feedback, setFeedback] = useState<Feedback>(null);
  const path = { path: { report_id: String(id) } };
  const { data, error, loading, reload } = useApi(
    (client) => unwrap(client.GET('/api/v1/visit-reports/{report_id}', { params: path })),
    String(id),
  );

  async function download(report: VisitReportFull) {
    setFeedback(null);
    setBusy('download');
    try {
      const shared = await downloadFile(session, {
        path: `/api/v1/visit-reports/${report.id}/pdf`,
        // On a phone one fixed name, so each report replaces the last one in the cache.
        name: Platform.OS === 'web' ? report.filename : 'healthsync-visit-report.pdf',
        mimeType: 'application/pdf',
        uti: 'com.adobe.pdf',
        dialogTitle: 'Share your visit report',
      });
      if (!shared) setFeedback({ ok: false, message: 'This phone cannot share files.' });
    } catch {
      setFeedback({ ok: false, message: 'Could not download the report. Try again.' });
    } finally {
      setBusy(null);
    }
  }

  async function remove() {
    const sure = await confirmAction(
      'Delete this report?',
      'Your health data is kept. Only the report is deleted.',
      'Delete',
    );
    if (!sure) return;
    setBusy('delete');
    try {
      await unwrap(api.DELETE('/api/v1/visit-reports/{report_id}', { params: path }));
      onDeleted();
    } catch (err) {
      setFeedback({ ok: false, message: errorMessage(err) });
      setBusy(null);
    }
  }

  return (
    <View style={styles.stack}>
      <Button title="All reports" variant="link" onPress={onBack} />
      {error ? <ErrorBanner message={error} onRetry={() => reload()} /> : null}
      {loading ? <Loading /> : null}
      {data ? (
        <>
          <SectionHeader title={data.title} />
          <View style={styles.actions}>
            <Button
              title="Download PDF"
              onPress={() => void download(data)}
              loading={busy === 'download'}
              disabled={busy !== null}
            />
            <Button
              title="Change"
              variant="secondary"
              onPress={() => onChange(data)}
              disabled={busy !== null}
            />
            <Button
              title="Delete"
              variant="secondary"
              onPress={() => void remove()}
              loading={busy === 'delete'}
              disabled={busy !== null}
            />
          </View>
          <FeedbackBanner value={feedback} />
          <AppText variant="small" tone="secondary">
            This is what the report says. The PDF also has the charts.
          </AppText>
          <Content content={data.content} />
        </>
      ) : null}
    </View>
  );
}

function Content({ content }: { content: VisitReportFull['content'] }) {
  const { summary } = content;
  return (
    <>
      <SectionHeader title="Summary" />
      <AppText>{summary.paragraph}</AppText>
      <Bullets items={summary.bullets} />
      {summary.wants ? <Labelled {...summary.wants} /> : null}
      {content.sections.map((s) => (
        <View key={s.key} style={styles.section}>
          <SectionHeader title={s.title} />
          {s.blocks.map((b, i) => (
            <Block key={i} block={b} />
          ))}
        </View>
      ))}
      <AppText variant="small" tone="secondary">
        {content.footer}
      </AppText>
    </>
  );
}

function Labelled({ label, text, bullet }: { label: string; text: string; bullet?: boolean }) {
  return (
    <AppText>
      {bullet ? '• ' : null}
      <AppText bold>{label}</AppText>
      {` ${text}`}
    </AppText>
  );
}

function Bullets({ items }: { items: { label: string; text: string }[] }) {
  return (
    <View style={styles.section}>
      {items.map((x) => (
        <Labelled key={`${x.label} ${x.text}`} {...x} bullet />
      ))}
    </View>
  );
}

function Block({ block }: { block: ReportBlock }) {
  const theme = useTheme();
  switch (block.kind) {
    case 'text':
      return <AppText>{block.text}</AppText>;
    case 'subheading':
      return <AppText variant="subheading">{block.text}</AppText>;
    case 'bullets':
      return <Bullets items={(block.items ?? []) as { label: string; text: string }[]} />;
    case 'table':
      return (
        <DataTable
          rows={block.rows ?? []}
          columns={(block.columns ?? []).map((label, i) => ({
            key: String(i),
            label,
            width: 150,
            render: (row: string[]) => row[i] ?? '',
          }))}
        />
      );
    case 'chart':
      return (
        <View style={[styles.chart, { borderLeftColor: theme.series }]}>
          <AppText bold>{block.title}</AppText>
          <AppText variant="small" tone="secondary">
            {block.subtitle}
          </AppText>
        </View>
      );
    case 'questions': {
      const groups = block.groups ?? [];
      const before = (n: number) => groups.slice(0, n).reduce((sum, g) => sum + g.items.length, 0);
      return (
        <View style={styles.section}>
          {groups.map((g, n) => (
            <View key={g.topic} style={styles.section}>
              {g.topic || n ? (
                <AppText variant="subheading">{g.topic || 'Other questions'}</AppText>
              ) : null}
              {g.items.map((q, i) => (
                <AppText key={i}>{`${before(n) + i + 1}. ${q}`}</AppText>
              ))}
            </View>
          ))}
        </View>
      );
    }
    case 'checklist':
      return (
        <View style={styles.section}>
          {((block.items ?? []) as string[]).map((x, i) => (
            <AppText key={i}>{`☐ ${x}`}</AppText>
          ))}
        </View>
      );
  }
}

function Loading() {
  const theme = useTheme();
  return <ActivityIndicator color={theme.series} accessibilityLabel="Loading" />;
}

const styles = StyleSheet.create({
  stack: { gap: space.md },
  section: { gap: space.sm },
  field: { gap: space.xs },
  actions: { flexDirection: 'row', flexWrap: 'wrap', gap: space.md },
  tall: { minHeight: 140, textAlignVertical: 'top' },
  medium: { minHeight: 84, textAlignVertical: 'top' },
  chart: { borderLeftWidth: 3, paddingLeft: space.md, gap: space.xs },
  pressed: { opacity: 0.75 },
});
