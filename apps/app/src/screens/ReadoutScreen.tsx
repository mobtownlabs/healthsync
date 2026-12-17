import { useState } from 'react';
import { StyleSheet, View } from 'react-native';

import { unwrap } from '@/api/client';
import { useApi } from '@/api/useApi';
import { useAuth } from '@/auth/AuthProvider';
import {
  AppText,
  Button,
  ChoiceChips,
  DataTable,
  ErrorBanner,
  Screen,
  SectionHeader,
} from '@/components/ui';
import { readoutDocument, type ReadoutBlock } from '@/readout/document';
import { readoutHtml } from '@/readout/html';
import { canSharePdf, printReadout, shareReadout } from '@/readout/output';
import type { Readout } from '@/readout/types';
import { space } from '@/theme';
import { VisitReports } from '@/visitReport/VisitReports';

const VIEWS = [
  { value: 'summary', label: 'Summary' },
  { value: 'reports', label: 'Visit reports' },
];
const PERIODS = ['30', '90', '180', '365'].map((d) => ({ value: d, label: `${d} days` }));

function Block({ block }: { block: ReadoutBlock }) {
  switch (block.kind) {
    case 'heading':
      return <AppText variant="subheading">{block.text}</AppText>;
    case 'text':
      return (
        <AppText
          variant={block.muted ? 'small' : 'body'}
          tone={block.muted ? 'secondary' : 'default'}
        >
          {block.text}
        </AppText>
      );
    case 'list':
      return (
        <View style={styles.list}>
          {block.items.map((item) => (
            <AppText key={item} variant="small">
              {`• ${item}`}
            </AppText>
          ))}
        </View>
      );
    case 'table':
      return (
        <DataTable
          rows={block.rows}
          columns={block.columns.map((c, i) => ({
            key: String(i),
            label: c.label,
            numeric: c.numeric,
            width: c.wide ? 180 : 110,
            render: (row: string[]) => row[i] ?? '',
          }))}
        />
      );
  }
}

/** The visit readout for a clinician, on screen, printed, or shared as a PDF from a phone. */
export default function ReadoutScreen() {
  const { api, me } = useAuth();
  const [view, setView] = useState('summary');
  const [days, setDays] = useState('90');
  const [busy, setBusy] = useState<'print' | 'share' | null>(null);
  const [failed, setFailed] = useState<string | null>(null);
  const { data, error, loading, refreshing, reload } = useApi(
    () => unwrap(api.GET('/api/v1/readout', { params: { query: { days: Number(days) } } })),
    days,
  );
  const doc = data ? readoutDocument(data as unknown as Readout, me?.name) : null;

  async function output(kind: 'print' | 'share') {
    if (!doc) return;
    setFailed(null);
    setBusy(kind);
    try {
      const html = readoutHtml(doc);
      await (kind === 'print' ? printReadout(html) : shareReadout(html));
    } catch {
      setFailed(
        kind === 'print'
          ? 'Could not print the readout. Try again.'
          : 'Could not make or share the PDF. Try again, or use Print.',
      );
    } finally {
      setBusy(null);
    }
  }

  if (view === 'reports') {
    return (
      <Screen title="Readout">
        <ChoiceChips label="View" options={VIEWS} value={view} onChange={setView} />
        <VisitReports />
      </Screen>
    );
  }

  return (
    <Screen
      title="Readout"
      subtitle="A summary to share with a clinician, compared with the period before."
      loading={loading && !data}
      refreshing={refreshing}
      onRefresh={() => reload({ refreshing: true })}
    >
      <ChoiceChips label="View" options={VIEWS} value={view} onChange={setView} />
      <ChoiceChips label="Period" options={PERIODS} value={days} onChange={setDays} />
      {error ? <ErrorBanner message={error} onRetry={() => reload()} /> : null}
      {failed ? <ErrorBanner message={failed} /> : null}
      {doc ? (
        <>
          <View style={styles.actions}>
            <Button
              title="Print"
              variant="secondary"
              onPress={() => void output('print')}
              loading={busy === 'print'}
              disabled={busy !== null || loading}
            />
            {canSharePdf ? (
              <Button
                title="Share as PDF"
                variant="secondary"
                onPress={() => void output('share')}
                loading={busy === 'share'}
                disabled={busy !== null || loading}
              />
            ) : null}
          </View>
          <AppText>{doc.lede}</AppText>
          {doc.sections.map((s) => (
            <View key={s.title} style={styles.section}>
              <SectionHeader title={s.title} />
              {s.blocks.map((b, i) => (
                <Block key={i} block={b} />
              ))}
            </View>
          ))}
        </>
      ) : null}
    </Screen>
  );
}

const styles = StyleSheet.create({
  actions: { flexDirection: 'row', flexWrap: 'wrap', gap: space.md },
  section: { gap: space.sm },
  list: { gap: space.xs },
});
