import { router } from 'expo-router';
import * as Linking from 'expo-linking';
import { useState } from 'react';
import { StyleSheet, View } from 'react-native';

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
import type { PhonePlatform } from '@/health/native.types';
import { useHealthConnectState } from '@/health/hooks';
import {
  connectHealthConnect,
  disconnectHealthConnect,
  openHealthConnectSettings,
  phoneHealth,
  syncHealthConnect,
} from '@/health/service';
import { confirmAction } from '@/lib/confirm';
import { formatDateTime, localNowIso } from '@/lib/format';
import { space } from '@/theme';

const PLATFORMS: PhonePlatform[] = ['apple_health', 'health_connect'];

function serverLight(data: Connections, source: PhonePlatform): Light | undefined {
  return (data.health as Record<string, Light | undefined>)[source];
}

function serverLastSync(data: Connections, source: PhonePlatform): string | null {
  const s = (data.status as Record<string, { last_success?: string | null } | undefined>)[source];
  return s?.last_success ?? null;
}

const SETTINGS_PATH = 'open Settings, then Health, then Data Access and Devices, then healthsync';

/** Words that differ between the two phone stores. The Android values are the original text. */
const COPY = {
  health_connect: {
    name: 'Health Connect',
    intro:
      'Steps, heart rate, HRV, sleep, workouts, weight, blood pressure, glucose and more, from the apps and devices that share with Health Connect on this phone.',
    connect: 'Connect Health Connect',
    explain:
      'Health Connect will ask which types healthsync may read. Every one is optional. healthsync only reads; it never writes or deletes. New records go to your own healthsync server, starting with the last 30 days (90 if you allow past data), and after that only what is new.',
    connected:
      'Connected. The first sync reads the last 30 days or more, which can take several minutes.',
    nothingAllowed: 'Nothing was allowed, so healthsync is not reading Health Connect.',
    background: (background: boolean) =>
      background
        ? 'Syncs when you open the app and about every 3 hours in the background.'
        : 'Syncs when you open the app. Allow background access in Health Connect to sync every 3 hours too.',
    confirmTitle: 'Disconnect Health Connect?',
    confirmBody:
      'healthsync stops reading Health Connect on this phone. Data already sent stays on your server.',
    disconnected:
      "Disconnected. healthsync no longer reads Health Connect. To take back its permissions too, remove healthsync in Health Connect's settings.",
    other:
      'Sent by the healthsync app on an Android phone. Health Connect is not on this device, so connect or disconnect it in the app on that phone.',
  },
  apple_health: {
    name: 'Apple Health',
    intro:
      'Steps, heart rate, HRV, sleep, workouts, weight, blood pressure, glucose and more, from the apps and devices that share with Apple Health on this iPhone.',
    connect: 'Connect Apple Health',
    explain:
      'Apple Health will ask which types healthsync may read. Every one is optional. healthsync only reads; it never writes or deletes. New records go to your own healthsync server, starting with the last 90 days, and after that only what is new.',
    connected: 'Connected. The first sync reads the last 90 days, which can take several minutes.',
    nothingAllowed: 'Apple Health was not connected. Tap Connect Apple Health to try again.',
    askFailed: `Apple Health did not finish asking which types healthsync may read. Tap Continue to try again. If it keeps happening, ${SETTINGS_PATH}.`,
    background: () =>
      'Syncs when you open the app, and in the background when Apple Health has new data. iOS decides how often.',
    confirmTitle: 'Disconnect Apple Health?',
    confirmBody:
      'healthsync stops reading Apple Health on this iPhone. Data already sent stays on your server.',
    disconnected: `Disconnected. healthsync no longer reads Apple Health. To take back its access too, ${SETTINGS_PATH}.`,
    other:
      'Sent by the healthsync app on an iPhone. Apple Health is not on this device, so connect or disconnect it in the app on that iPhone.',
  },
} as const;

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
 * The phone's own health store on the Connections screen, Apple Health on an iPhone and Health
 * Connect on Android. It connects, syncs and disconnects there. The other store appears only once
 * a phone of that kind has sent data, with its light and a note that connecting happens on that
 * phone. Where there is no store (the web), only those notes show.
 */
export function HealthConnectCard({
  data,
  onChange,
}: {
  data: Connections;
  onChange: () => Promise<void>;
}) {
  const here = phoneHealth();
  const others = PLATFORMS.filter((p) => !(here.supported && p === here.platform)).filter((p) =>
    serverLight(data, p),
  );
  return (
    <>
      {here.supported ? (
        <PhoneCard platform={here.platform} data={data} onChange={onChange} />
      ) : null}
      {others.map((p) => (
        <Card key={p}>
          <Header data={data} platform={p} />
          <AppText variant="small" tone="secondary">
            {COPY[p].other}
            {serverLastSync(data, p)
              ? ` Last sync ${formatDateTime(serverLastSync(data, p))}.`
              : ''}
          </AppText>
        </Card>
      ))}
    </>
  );
}

function Header({ data, platform }: { data: Connections; platform: PhonePlatform }) {
  const light = serverLight(data, platform) ?? { level: 'off', label: 'Not connected' };
  const name = COPY[platform].name;
  return (
    <View style={styles.head}>
      <AppText variant="subheading">{name}</AppText>
      <StatusLight {...light} prefix={name} />
    </View>
  );
}

function PhoneCard({
  platform,
  data,
  onChange,
}: {
  platform: PhonePlatform;
  data: Connections;
  onChange: () => Promise<void>;
}) {
  const copy = COPY[platform];
  const iphone = platform === 'apple_health';
  const { state, running, sent, sending } = useHealthConnectState();
  const [explaining, setExplaining] = useState(false);
  const [busy, setBusy] = useState(false);
  const [feedback, setFeedback] = useState<Feedback>(null);
  const [disconnected, setDisconnected] = useState(false);

  const intro = (
    <AppText variant="small" tone="secondary">
      {copy.intro}
    </AppText>
  );

  if (!state) {
    return (
      <Card>
        <Header data={data} platform={platform} />
        {intro}
      </Card>
    );
  }

  if (state.availability !== 'available') {
    if (iphone) {
      return (
        <Card>
          <Header data={data} platform={platform} />
          {intro}
          <AppText variant="small">Apple Health is not available on this device.</AppText>
        </Card>
      );
    }
    const needsUpdate = state.availability === 'needs_update';
    return (
      <Card>
        <Header data={data} platform={platform} />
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
        setFeedback({ ok: false, message: copy.nothingAllowed });
        return;
      }
      setFeedback({ ok: true, message: copy.connected });
      const { report } = await syncHealthConnect('connect');
      if (report && !report.ok && report.error) {
        setFeedback({ ok: false, message: report.error });
      }
      await onChange();
    } catch (err) {
      if (iphone) {
        // HealthKit's errors read like "Error Domain=com.apple.healthkit Code=100 …", so the
        // detail stays in the log and the card says what to do.
        console.warn('Apple Health did not finish asking.', err);
        setFeedback({ ok: false, message: COPY.apple_health.askFailed });
        return;
      }
      setFeedback({
        ok: false,
        message: err instanceof Error ? err.message : `${copy.name} did not answer.`,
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
    const ok = await confirmAction(copy.confirmTitle, copy.confirmBody, 'Disconnect');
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
      <Header data={data} platform={platform} />
      {intro}
      {disconnected ? (
        <>
          <Notice message={copy.disconnected} />
          {iphone ? null : (
            <Button
              title="Open Health Connect settings"
              variant="secondary"
              onPress={openHealthConnectSettings}
            />
          )}
        </>
      ) : null}
      {/* The last result means nothing while a new sync is running. */}
      {running && feedback && !feedback.ok ? null : <FeedbackBanner value={feedback} />}
      {state.enabled ? (
        <>
          {iphone ? (
            // Apple hides which types were allowed, so the card never says.
            <AppText variant="small">
              {`Apple Health does not tell apps what you allowed. To change it, ${SETTINGS_PATH}.`}
            </AppText>
          ) : (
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
            </>
          )}
          <AppText variant="small" tone="secondary">
            {copy.background(state.grants.background)}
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
            {iphone ? null : (
              <Button
                title="Change permissions"
                variant="secondary"
                onPress={() => void connect()}
                disabled={running || busy}
              />
            )}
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
          <AppText variant="small">{copy.explain}</AppText>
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
        <Button title={copy.connect} onPress={() => setExplaining(true)} />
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
