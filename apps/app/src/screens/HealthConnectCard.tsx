import { router } from 'expo-router';
import * as Linking from 'expo-linking';
import { useState } from 'react';
import { Platform, StyleSheet, View } from 'react-native';

import type { Connections, Light } from '@/api/types';
import {
  AppText,
  Button,
  Card,
  FeedbackBanner,
  Notice,
  StatusLight,
  type Feedback,
} from '@/components/ui';
import {
  dataType,
  HC_DATA_TYPES,
  HC_PLAY_STORE_URL,
  HC_PLAY_WEB_URL,
  type HcRecordType,
} from '@/health/catalog';
import type { SyncReport } from '@/health/engine';
import { useHealthConnectState } from '@/health/hooks';
import {
  connectHealthConnect,
  disconnectHealthConnect,
  openHealthConnectSettings,
  syncHealthConnect,
} from '@/health/service';
import { confirmAction } from '@/lib/confirm';
import { formatDateTime, localNowIso } from '@/lib/format';
import { space } from '@/theme';

const SOURCE = 'health_connect';

function serverLight(data: Connections): Light | undefined {
  return (data.health as Record<string, Light | undefined>)[SOURCE];
}

function serverLastSync(data: Connections): string | null {
  const s = (data.status as Record<string, { last_success?: string | null } | undefined>)[SOURCE];
  return s?.last_success ?? null;
}

/** "Last sync Dec 5, 2026, 07:30. 412 new, 3 already sent." */
export function describeReport(report: SyncReport | null): string {
  if (!report) return 'Not synced from this phone yet.';
  const when = `Last sync ${formatDateTime(localNowIso(new Date(report.finishedAt)))}.`;
  if (!report.ok && report.batches === 0) return `${when} It did not finish.`;
  const parts = [`${report.stored} new`];
  if (report.duplicates) parts.push(`${report.duplicates} already sent`);
  if (report.rejected) parts.push(`${report.rejected} not accepted`);
  const more = report.more ? ' There is more to send, and the next sync carries on.' : '';
  return `${when} ${parts.join(', ')}.${more}`;
}

/** "heart rate", but "VO2 max" keeps its capitals. */
function inSentence(label: string): string {
  return /^[A-Z][a-z]/.test(label) ? label[0]!.toLowerCase() + label.slice(1) : label;
}

/** Shown while a sync runs. The first one can send over a hundred thousand records. */
export function describeProgress(sent: number, sending: HcRecordType | null): string {
  const label = sending && dataType(sending)?.label;
  return [
    label ? `Sending ${inSentence(label)}.` : 'Looking for new data.',
    sent ? `${sent.toLocaleString('en-US')} records sent so far.` : '',
    'Keep the app open to finish sooner. If you leave, it carries on from here next time.',
  ]
    .filter(Boolean)
    .join(' ');
}

/** "a, b and c" */
export function listText(items: string[]): string {
  if (items.length <= 1) return items.join('');
  return `${items.slice(0, -1).join(', ')} and ${items[items.length - 1]}`;
}

async function openStore() {
  try {
    await Linking.openURL(HC_PLAY_STORE_URL);
  } catch {
    await Linking.openURL(HC_PLAY_WEB_URL);
  }
}

/**
 * Health Connect on the Connections screen. On Android it connects, shows what is allowed, syncs
 * and disconnects. Elsewhere it appears only once an Android phone has sent data, with its light
 * and a note that connecting happens on the phone.
 */
export function HealthConnectCard({
  data,
  onChange,
}: {
  data: Connections;
  onChange: () => Promise<void>;
}) {
  if (Platform.OS !== 'android') {
    if (!serverLight(data)) return null;
    return (
      <Card>
        <Header data={data} />
        <AppText variant="small" tone="secondary">
          Sent by the healthsync app on an Android phone. Health Connect is not on this device, so
          connect or disconnect it in the app on that phone.
          {serverLastSync(data) ? ` Last sync ${formatDateTime(serverLastSync(data))}.` : ''}
        </AppText>
      </Card>
    );
  }
  return <AndroidCard data={data} onChange={onChange} />;
}

function Header({ data }: { data: Connections }) {
  const light = serverLight(data) ?? { level: 'off', label: 'Not connected' };
  return (
    <View style={styles.head}>
      <AppText variant="subheading">Health Connect</AppText>
      <StatusLight {...light} prefix="Health Connect" />
    </View>
  );
}

function AndroidCard({ data, onChange }: { data: Connections; onChange: () => Promise<void> }) {
  const { state, running, sent, sending } = useHealthConnectState();
  const [explaining, setExplaining] = useState(false);
  const [busy, setBusy] = useState(false);
  const [feedback, setFeedback] = useState<Feedback>(null);
  const [disconnected, setDisconnected] = useState(false);

  const intro = (
    <AppText variant="small" tone="secondary">
      Steps, heart rate, HRV, sleep, workouts, weight, blood pressure, glucose and more, from the
      apps and devices that share with Health Connect on this phone.
    </AppText>
  );

  if (!state) {
    return (
      <Card>
        <Header data={data} />
        {intro}
      </Card>
    );
  }

  if (state.availability !== 'available') {
    const needsUpdate = state.availability === 'needs_update';
    return (
      <Card>
        <Header data={data} />
        {intro}
        <AppText variant="small">
          {needsUpdate
            ? 'Health Connect needs an update before healthsync can read from it.'
            : 'Health Connect is not installed on this phone. On Android 13 and earlier it is a free app from Google Play; from Android 14 it is built in.'}
        </AppText>
        <Button
          title={needsUpdate ? 'Update Health Connect' : 'Get Health Connect'}
          onPress={() => void openStore()}
        />
      </Card>
    );
  }

  async function connect() {
    setFeedback(null);
    setDisconnected(false);
    setBusy(true);
    try {
      const grants = await connectHealthConnect();
      setExplaining(false);
      if (!grants.types.length) {
        setFeedback({
          ok: false,
          message: 'Nothing was allowed, so healthsync is not reading Health Connect.',
        });
        return;
      }
      setFeedback({
        ok: true,
        message:
          'Connected. The first sync reads the last 30 days or more, which can take several minutes.',
      });
      const { report } = await syncHealthConnect('connect');
      if (report && !report.ok && report.error) {
        setFeedback({ ok: false, message: report.error });
      }
      await onChange();
    } catch (err) {
      setFeedback({
        ok: false,
        message: err instanceof Error ? err.message : 'Health Connect did not answer.',
      });
    } finally {
      setBusy(false);
    }
  }

  async function syncNow() {
    setFeedback(null);
    const { report, skipped } = await syncHealthConnect('manual');
    if (skipped) setFeedback({ ok: false, message: skipped });
    else if (report && !report.ok) setFeedback({ ok: false, message: report.error ?? '' });
    else setFeedback({ ok: true, message: 'Synced.' });
    await onChange();
  }

  async function disconnect() {
    const ok = await confirmAction(
      'Disconnect Health Connect?',
      'healthsync stops reading Health Connect on this phone. Data already sent stays on your server.',
      'Disconnect',
    );
    if (!ok) return;
    setFeedback(null);
    await disconnectHealthConnect();
    setDisconnected(true);
  }

  const allowed = new Set(state.grants.types);
  const allowedLabels = HC_DATA_TYPES.filter((t) => allowed.has(t.recordType)).map((t) => t.label);
  const missing = HC_DATA_TYPES.filter((t) => !allowed.has(t.recordType)).map((t) => t.label);

  return (
    <Card>
      <Header data={data} />
      {intro}
      {disconnected ? (
        <>
          <Notice message="Disconnected. healthsync no longer reads Health Connect. To take back its permissions too, remove healthsync in Health Connect's settings." />
          <Button
            title="Open Health Connect settings"
            variant="secondary"
            onPress={openHealthConnectSettings}
          />
        </>
      ) : null}
      {/* The last result means nothing while a new sync is running. */}
      {running && feedback && !feedback.ok ? null : <FeedbackBanner value={feedback} />}
      {state.enabled ? (
        <>
          <AppText variant="small">
            {allowedLabels.length
              ? `Allowed to read ${listText(allowedLabels)}.`
              : 'No types are allowed. Connect again or allow them in Health Connect.'}
          </AppText>
          {missing.length && allowedLabels.length ? (
            <AppText variant="small" tone="secondary">
              Not allowed to read {listText(missing)}.
            </AppText>
          ) : null}
          <AppText variant="small" tone="secondary">
            {state.grants.background
              ? 'Syncs when you open the app and about every 3 hours in the background.'
              : 'Syncs when you open the app. Allow background access in Health Connect to sync every 3 hours too.'}
          </AppText>
          <AppText variant="small" tone="secondary">
            {running ? describeProgress(sent, sending) : describeReport(state.lastReport)}
          </AppText>
          {!running && state.lastReport?.error && state.lastReport.error !== feedback?.message ? (
            <AppText variant="small" tone="danger">
              {state.lastReport.error}
            </AppText>
          ) : null}
          <View style={styles.row}>
            <Button
              title="Sync now"
              onPress={() => void syncNow()}
              loading={running}
              loadingTitle="Syncing"
            />
            <Button
              title="Change permissions"
              variant="secondary"
              onPress={() => void connect()}
              disabled={running || busy}
            />
            <Button
              title="Disconnect"
              variant="secondary"
              onPress={() => void disconnect()}
              disabled={running || busy}
            />
          </View>
        </>
      ) : explaining ? (
        <>
          <AppText variant="small">
            Health Connect will ask which types healthsync may read. Every one is optional.
            healthsync only reads; it never writes or deletes. New records go to your own healthsync
            server, starting with the last 30 days (90 if you allow past data), and after that only
            what is new.
          </AppText>
          <Button
            title="Why each type is read"
            variant="link"
            onPress={() => router.push('/health-connect/privacy')}
          />
          <View style={styles.row}>
            <Button title="Continue" onPress={() => void connect()} loading={busy} />
            <Button
              title="Cancel"
              variant="secondary"
              onPress={() => setExplaining(false)}
              disabled={busy}
            />
          </View>
        </>
      ) : (
        <Button title="Connect Health Connect" onPress={() => setExplaining(true)} />
      )}
    </Card>
  );
}

const styles = StyleSheet.create({
  head: {
    flexDirection: 'row',
    justifyContent: 'space-between',
    alignItems: 'center',
    flexWrap: 'wrap',
    gap: space.sm,
  },
  row: { flexDirection: 'row', gap: space.sm, flexWrap: 'wrap' },
});
