import * as DocumentPicker from 'expo-document-picker';
import * as Linking from 'expo-linking';
import { useState } from 'react';
import { Platform, StyleSheet, View } from 'react-native';

import { unwrap } from '@/api/client';
import { errorMessage, useApi } from '@/api/useApi';
import { useAuth } from '@/auth/AuthProvider';
import { UploadList } from '@/components/lists';
import {
  AppText,
  Button,
  Card,
  ChoiceChips,
  EmptyState,
  ErrorBanner,
  Screen,
  SectionHeader,
  StatusLight,
} from '@/components/ui';
import { DropZone } from '@/components/upload/DropZone';
import { apiBaseUrl } from '@/config';
import { formatBytes, formatDateTime } from '@/lib/format';
import { clearIncomingFile, getIncomingFile, useIncomingFile } from '@/lib/incomingFile';
import {
  discardInboxCopy,
  isRepeatMessage,
  sendUpload,
  type UploadFile,
  type UploadKind,
} from '@/lib/upload';
import { radius, space, useTheme } from '@/theme';

export const USING_CLAUDE_URL = 'https://mobtownlabs.github.io/healthsync/using-claude.html';

/** What the picker offers. iOS takes MIME types it can map to its own file types. */
const PICK_TYPES = Platform.select<string[]>({
  web: ['.csv', '.pdf', 'text/csv', 'application/pdf'],
  android: ['text/csv', 'text/comma-separated-values', 'application/pdf'],
  default: ['text/csv', 'application/pdf'],
});

const KIND_LABELS: Record<Exclude<UploadKind, 'auto'>, string> = {
  clarity_csv: 'Clarity CSV export',
  clarity_pdf: 'Clarity PDF report',
  labs_csv: 'Lab results CSV',
};

type Phase = 'idle' | 'sending' | 'importing';
type Outcome = { state: 'success' | 'repeat' | 'failure'; message: string; name: string };
type Chosen = UploadFile & { fromApp: boolean };

/**
 * Upload a Dexcom Clarity CSV or PDF, or a lab results CSV, through POST /api/v1/uploads (the same
 * import as the website's Upload page), then show the server's answer and the refreshed history.
 * A file sent from another app arrives here and waits for the person to confirm it.
 */
export default function UploadScreen() {
  const { session } = useAuth();
  const { data, error, loading, refreshing, reload } = useApi((a) =>
    unwrap(a.GET('/api/v1/uploads', { params: { query: { limit: 50 } } })),
  );
  const incoming = useIncomingFile();
  const [picked, setPicked] = useState<Chosen | null>(null);
  const [sending, setSending] = useState<Chosen | null>(null);
  const [kindFor, setKindFor] = useState<{ uri: string; kind: UploadKind } | null>(null);
  const [phase, setPhase] = useState<Phase>('idle');
  const [progress, setProgress] = useState<number | null>(null);
  const [outcome, setOutcome] = useState<Outcome | null>(null);
  const busy = phase !== 'idle';

  // A file another app sent waits in its store until it is uploaded or put aside, so it takes the
  // place of a file chosen here. While an upload runs, that file stays on screen.
  const chosen: Chosen | null =
    sending ?? (incoming ? { uri: incoming.uri, name: incoming.name, fromApp: true } : picked);
  const kind: UploadKind = chosen && kindFor?.uri === keyOf(chosen) ? kindFor.kind : 'auto';

  const kinds = (data?.kinds ?? KIND_LABELS) as Record<string, string>;
  const logKinds = (data?.log_kinds ?? {}) as Record<string, string>;
  const maxMb = data?.max_mb ?? 100;

  /** Forget a file from another app, and the copy iOS made of it. */
  function dropIncoming(file: Chosen) {
    if (!file.fromApp) return;
    void discardInboxCopy(file.uri);
    if (getIncomingFile()?.uri === file.uri) clearIncomingFile();
  }

  function choose(file: Chosen) {
    if (chosen) dropIncoming(chosen);
    setPicked(file);
    setOutcome(null);
  }

  async function pick() {
    let res: DocumentPicker.DocumentPickerResult;
    try {
      res = await DocumentPicker.getDocumentAsync({
        type: PICK_TYPES,
        copyToCacheDirectory: true,
        multiple: false,
        base64: false,
      });
    } catch (err) {
      setOutcome({ state: 'failure', message: errorMessage(err), name: '' });
      return;
    }
    const asset = res.canceled ? null : res.assets[0];
    if (!asset) return;
    choose({
      uri: asset.uri,
      name: asset.name,
      mimeType: asset.mimeType ?? null,
      size: asset.size ?? null,
      file: asset.file ?? null,
      fromApp: false,
    });
  }

  function putAside() {
    if (!chosen) return;
    if (chosen.fromApp) dropIncoming(chosen);
    else setPicked(null);
  }

  async function upload() {
    if (!chosen || busy) return;
    const file = chosen;
    if (file.size && file.size > maxMb * 1024 * 1024) {
      setOutcome({
        state: 'failure',
        message: `This file is larger than the ${maxMb} MB limit. Nothing was sent.`,
        name: file.name,
      });
      return;
    }
    setOutcome(null);
    setProgress(null);
    setSending(file);
    setPhase('sending');
    try {
      const result = await sendUpload({
        baseUrl: apiBaseUrl(),
        session,
        file,
        kind,
        onProgress: (fraction) => {
          setProgress(fraction);
          if (fraction >= 1) setPhase('importing');
        },
      });
      const state = !result.ok ? 'failure' : isRepeatMessage(result.message) ? 'repeat' : 'success';
      setOutcome({ state, message: result.message, name: file.name });
      if (result.ok) {
        if (file.fromApp) dropIncoming(file);
        else setPicked((p) => (p === file ? null : p));
      }
    } catch (err) {
      setOutcome({ state: 'failure', message: errorMessage(err), name: file.name });
    } finally {
      setSending(null);
      setPhase('idle');
      setProgress(null);
    }
    await reload();
  }

  const kindOptions: { value: UploadKind; label: string }[] = [
    { value: 'auto', label: 'Detect from the file' },
    ...Object.entries(kinds).map(([value, label]) => ({ value: value as UploadKind, label })),
  ];

  return (
    <Screen
      title="Upload"
      subtitle="Send your Dexcom Clarity exports and lab results to healthsync."
      refreshing={refreshing}
      onRefresh={() => reload({ refreshing: true })}
    >
      {chosen ? (
        <Card testID="upload-card">
          <AppText variant="subheading">
            {chosen.fromApp ? 'A file from another app' : 'Ready to upload'}
          </AppText>
          {chosen.fromApp ? (
            <AppText variant="small" tone="secondary">
              Check this is the file you meant to send. Nothing is uploaded until you choose Upload.
            </AppText>
          ) : null}
          <View style={styles.fileRow}>
            <AppText bold style={styles.grow} numberOfLines={2}>
              {chosen.name}
            </AppText>
            {chosen.size ? (
              <AppText variant="small" tone="secondary">
                {formatBytes(chosen.size)}
              </AppText>
            ) : null}
          </View>
          <AppText variant="small" tone="secondary">
            File type
          </AppText>
          <ChoiceChips
            label="File type"
            options={kindOptions}
            value={kind}
            onChange={(k) => setKindFor({ uri: keyOf(chosen), kind: k })}
            disabled={busy}
          />
          {busy ? (
            <Progress phase={phase} fraction={progress} />
          ) : (
            <View style={styles.actions}>
              <Button title="Upload" onPress={() => void upload()} testID="upload-send" />
              <Button title="Choose another file" variant="secondary" onPress={pick} />
              <Button title="Cancel" variant="link" onPress={putAside} />
            </View>
          )}
        </Card>
      ) : (
        <DropZone onFile={(f) => choose(webFile(f))} disabled={busy}>
          <AppText variant="subheading">Send a file</AppText>
          <AppText variant="small" tone="secondary">
            A Clarity CSV export or PDF report, or a lab results CSV, up to {maxMb} MB. healthsync
            works out which it is from the content.
          </AppText>
          <View style={styles.chooseButton}>
            <Button title="Choose file" onPress={pick} testID="upload-choose" />
          </View>
        </DropZone>
      )}

      {outcome ? <OutcomeCard outcome={outcome} /> : null}

      <Card>
        <AppText variant="subheading">Glucose and meals from Dexcom Clarity</AppText>
        <Step n={1} title="Clarity CSV export">
          In Dexcom Clarity on the web, choose Export, pick the date range and download the CSV. It
          has every glucose reading plus meal times and carbs.
        </Step>
        <Step n={2} title="Clarity PDF report">
          In Clarity, open Reports, then Daily, choose the same dates and download the PDF. It adds
          the meal descriptions the CSV leaves out.
        </Step>
        <AppText variant="small" tone="secondary">
          Upload the CSV first, then the PDF. Sending the same file again is safe, nothing is stored
          twice. After a Clarity file, healthsync groups your meals into foods.
        </AppText>
        {data ? (
          <AppText variant="caption" tone="secondary">
            {data.latest_glucose_reading
              ? `Newest glucose reading stored ${formatDateTime(data.latest_glucose_reading)}.`
              : 'No glucose readings stored yet.'}
          </AppText>
        ) : null}
      </Card>

      <Card>
        <AppText variant="subheading">Lab results</AppText>
        <AppText variant="small">
          The easiest way is to ask Claude with the healthsync connector, for example “Import my lab
          results into healthsync”. Claude reads your portal pages, reports or spreadsheet and sends
          the results here.
        </AppText>
        <Button
          title="Using Claude with healthsync"
          variant="link"
          onPress={() => void Linking.openURL(USING_CLAUDE_URL)}
        />
        <AppText variant="small" tone="secondary">
          Without the connector, give Claude the lab prompt from the website’s Upload page with your
          results, then upload the lab results CSV it makes here.
        </AppText>
      </Card>

      <SectionHeader title="History" />
      {error ? <ErrorBanner message={error} onRetry={() => reload()} /> : null}
      {loading && !data ? (
        <AppText variant="small" tone="secondary">
          Loading the upload history.
        </AppText>
      ) : data?.uploads.length ? (
        <UploadList uploads={data.uploads} kinds={{ ...logKinds, ...kinds }} />
      ) : data ? (
        <EmptyState title="No uploads yet" />
      ) : null}
    </Screen>
  );
}

/** Tells one chosen file from another, also for web files that have no address. */
function keyOf(file: UploadFile): string {
  return file.uri || `${file.name}:${file.size ?? ''}`;
}

function webFile(f: File): Chosen {
  return {
    uri: '',
    name: f.name,
    mimeType: f.type || null,
    size: f.size,
    file: f,
    fromApp: false,
  };
}

function Step({ n, title, children }: { n: number; title: string; children: React.ReactNode }) {
  const theme = useTheme();
  return (
    <View style={styles.step}>
      <View style={[styles.stepNumber, { borderColor: theme.inputBorder }]}>
        <AppText variant="small" bold>
          {n}
        </AppText>
      </View>
      <View style={styles.grow}>
        <AppText bold>{title}</AppText>
        <AppText variant="small" tone="secondary">
          {children}
        </AppText>
      </View>
    </View>
  );
}

function Progress({ phase, fraction }: { phase: Phase; fraction: number | null }) {
  const theme = useTheme();
  const pct = fraction === null ? null : Math.round(fraction * 100);
  const label =
    phase === 'importing'
      ? 'Importing. After a Clarity file meals are grouped into foods, which can take a minute.'
      : pct === null
        ? 'Sending the file.'
        : `Sending the file, ${pct}%.`;
  const filled = phase === 'importing' ? 100 : (pct ?? 0);
  return (
    <View style={styles.progress} testID="upload-progress">
      <View
        accessibilityRole="progressbar"
        accessibilityLabel="Upload progress"
        accessibilityValue={
          phase === 'importing' ? { text: 'Importing' } : { min: 0, max: 100, now: pct ?? 0 }
        }
        style={[styles.track, { backgroundColor: theme.grid }]}
      >
        <View style={[styles.fill, { width: `${filled}%`, backgroundColor: theme.series }]} />
      </View>
      <AppText variant="small" accessibilityLiveRegion="polite">
        {label}
      </AppText>
    </View>
  );
}

const OUTCOME = {
  success: { level: 'ok', label: 'Imported' },
  repeat: { level: 'ok', label: 'Already imported' },
  failure: { level: 'error', label: 'Failed' },
} as const;

function OutcomeCard({ outcome }: { outcome: Outcome }) {
  const theme = useTheme();
  const look = OUTCOME[outcome.state];
  const background =
    outcome.state === 'failure'
      ? theme.problemBackground
      : outcome.state === 'repeat'
        ? theme.surfaceAlt
        : theme.noticeBackground;
  return (
    <View
      testID={`upload-${outcome.state}`}
      style={[styles.outcome, { backgroundColor: background }]}
      accessibilityRole={outcome.state === 'failure' ? 'alert' : undefined}
      accessibilityLiveRegion={outcome.state === 'failure' ? 'assertive' : 'polite'}
    >
      <View style={styles.fileRow}>
        <StatusLight level={look.level} label={look.label} />
        {outcome.name ? (
          <AppText variant="small" tone="secondary" style={styles.grow} numberOfLines={1}>
            {outcome.name}
          </AppText>
        ) : null}
      </View>
      <AppText variant="small">{outcome.message}</AppText>
      {outcome.state === 'failure' ? (
        <AppText variant="caption" tone="secondary">
          Check the file type and try again, or choose another file.
        </AppText>
      ) : null}
    </View>
  );
}

const styles = StyleSheet.create({
  chooseButton: { width: '100%', maxWidth: 360, alignSelf: 'center' },
  fileRow: { flexDirection: 'row', alignItems: 'center', gap: space.md, flexWrap: 'wrap' },
  grow: { flex: 1, minWidth: 120 },
  actions: { flexDirection: 'row', gap: space.sm, flexWrap: 'wrap', alignItems: 'center' },
  step: { flexDirection: 'row', gap: space.md, alignItems: 'flex-start' },
  stepNumber: {
    width: 28,
    height: 28,
    borderRadius: 14,
    borderWidth: 1,
    alignItems: 'center',
    justifyContent: 'center',
    marginTop: 2,
  },
  progress: { gap: space.sm },
  track: { height: 8, borderRadius: radius.pill, overflow: 'hidden' },
  fill: { height: '100%', borderRadius: radius.pill },
  outcome: { borderRadius: radius.sm, padding: space.md, gap: space.xs },
});
