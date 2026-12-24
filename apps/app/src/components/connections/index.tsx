import * as Linking from 'expo-linking';
import * as WebBrowser from 'expo-web-browser';
import { useState } from 'react';
import { Image, Platform, Pressable, StyleSheet, View } from 'react-native';

import { unwrap } from '@/api/client';
import type { Connections, Light } from '@/api/types';
import { errorMessage } from '@/api/useApi';
import type { useAuth } from '@/auth/AuthProvider';
import {
  AppText,
  Button,
  Card,
  FeedbackBanner,
  StatusLight,
  TextField,
  type Feedback,
} from '@/components/ui';
import { apiBaseUrl, OURA_RETURN_URL, STRAVA_RETURN_URL } from '@/config';
import { confirmAction } from '@/lib/confirm';
import { formatDate, formatDateTime } from '@/lib/format';
import { space, useTheme } from '@/theme';

export function lightFor(data: Connections, source: string): Light {
  const health = (data.health as Record<string, Light | undefined>)[source];
  return health ?? { level: 'off', label: 'Not connected' };
}

export function lastSync(data: Connections, source: string): string {
  const s = (data.status as Record<string, { last_success?: string | null; fix?: string }>)[source];
  if (!s?.last_success) return '';
  return `Last sync ${formatDateTime(s.last_success)}.`;
}

export function fixHint(data: Connections, source: string): string {
  const s = (
    data.status as Record<string, { last_error?: string | null; fix?: string } | undefined>
  )[source];
  return s?.last_error ? s.fix || s.last_error : '';
}

/** Pull code and state out of healthsync://oura/callback?code=...&state=... . */
export function ouraParams(url: string): { code: string; state: string } | null {
  const { queryParams } = Linking.parse(url);
  const code = queryParams?.code;
  const state = queryParams?.state;
  if (typeof code === 'string' && typeof state === 'string' && code && state) {
    return { code, state };
  }
  return null;
}

/** Pull code and state out of healthsync://strava/callback?code=...&state=... . */
export function stravaParams(url: string): { code: string; state: string } | null {
  return ouraParams(url);
}

export type CardProps = {
  data: Connections;
  api: ReturnType<typeof useAuth>['api'];
  onChange: () => Promise<void>;
};

export function OuraCard({ data, api, onChange }: CardProps) {
  const [busy, setBusy] = useState(false);
  const [feedback, setFeedback] = useState<Feedback>(null);
  const connected = data.connected.oura;

  async function connect() {
    setFeedback(null);
    setBusy(true);
    try {
      const { url } = await unwrap(api.POST('/api/v1/connections/oura/start'));
      const result = await WebBrowser.openAuthSessionAsync(url, OURA_RETURN_URL);
      if (result.type !== 'success') {
        setFeedback({ ok: false, message: 'Connecting Oura was cancelled.' });
        return;
      }
      const params = ouraParams(result.url);
      if (!params) {
        setFeedback({ ok: false, message: 'Oura did not approve the connection. Try again.' });
        return;
      }
      const res = await unwrap(api.POST('/api/v1/connections/oura/finish', { body: params }));
      setFeedback({ ok: true, message: res.message });
      await onChange();
    } catch (err) {
      setFeedback({ ok: false, message: errorMessage(err) });
    } finally {
      setBusy(false);
    }
  }

  return (
    <Card>
      <View style={styles.head}>
        <AppText variant="subheading">Oura</AppText>
        <StatusLight {...lightFor(data, 'oura')} prefix="Oura" />
      </View>
      <AppText variant="small" tone="secondary">
        Sleep, readiness, activity and heart rate. {lastSync(data, 'oura')}
      </AppText>
      {fixHint(data, 'oura') ? (
        <AppText variant="small" tone="danger">
          {fixHint(data, 'oura')}
        </AppText>
      ) : null}
      <FeedbackBanner value={feedback} />
      {Platform.OS === 'web' ? (
        // The server returns the Oura sign-in to healthsync://oura/callback, which a browser
        // cannot open. Until the web build is served by the server, connect on the website.
        <Button
          title={connected ? 'Reconnect Oura on the website' : 'Connect Oura on the website'}
          variant="secondary"
          onPress={() => void Linking.openURL(`${apiBaseUrl()}/connections`)}
        />
      ) : (
        <Button
          title={connected ? 'Reconnect Oura' : 'Connect Oura'}
          variant={connected ? 'secondary' : 'primary'}
          onPress={connect}
          loading={busy}
        />
      )}
    </Card>
  );
}

// Strava's own marks, unmodified apart from the PNG conversion. Sizes keep their proportions.
const STRAVA_CONNECT = require('../../../assets/strava/connect.png');
const STRAVA_POWERED_BY = require('../../../assets/strava/powered-by.png');

export function StravaCard({ data, api, onChange }: CardProps) {
  const [busy, setBusy] = useState(false);
  const [feedback, setFeedback] = useState<Feedback>(null);
  const connected = data.connected.strava;
  // Strava is invite-limited at first. Someone already connected keeps the card to disconnect.
  if (!data.strava_available && !connected) return null;

  async function connect() {
    setFeedback(null);
    setBusy(true);
    try {
      const { url } = await unwrap(api.POST('/api/v1/connections/strava/start'));
      const result = await WebBrowser.openAuthSessionAsync(url, STRAVA_RETURN_URL);
      if (result.type !== 'success') {
        setFeedback({ ok: false, message: 'Connecting Strava was cancelled.' });
        return;
      }
      const params = stravaParams(result.url);
      if (!params) {
        setFeedback({ ok: false, message: 'Strava did not approve the connection. Try again.' });
        return;
      }
      const res = await unwrap(api.POST('/api/v1/connections/strava/finish', { body: params }));
      setFeedback({ ok: true, message: res.message });
      await onChange();
    } catch (err) {
      setFeedback({ ok: false, message: errorMessage(err) });
    } finally {
      setBusy(false);
    }
  }

  async function disconnect() {
    const sure = await confirmAction(
      'Disconnect Strava?',
      'Its workouts are removed from healthsync.',
      'Disconnect',
    );
    if (!sure) return;
    setFeedback(null);
    setBusy(true);
    try {
      const res = await unwrap(api.DELETE('/api/v1/connections/strava'));
      setFeedback({ ok: true, message: res.message });
      await onChange();
    } catch (err) {
      setFeedback({ ok: false, message: errorMessage(err) });
    } finally {
      setBusy(false);
    }
  }

  return (
    <Card>
      <View style={styles.head}>
        <AppText variant="subheading">Strava</AppText>
        <StatusLight {...lightFor(data, 'strava')} prefix="Strava" />
      </View>
      <AppText variant="small" tone="secondary">
        Workouts, joined with the ones from your other sources so each counts once.{' '}
        {lastSync(data, 'strava')}
      </AppText>
      {fixHint(data, 'strava') ? (
        <AppText variant="small" tone="danger">
          {fixHint(data, 'strava')}
        </AppText>
      ) : null}
      <FeedbackBanner value={feedback} />
      {connected ? (
        <Button title="Disconnect" variant="secondary" onPress={disconnect} loading={busy} />
      ) : Platform.OS === 'web' ? (
        // Like Oura, the sign-in returns to healthsync://strava/callback, which a browser cannot open.
        <Button
          title="Connect Strava on the website"
          variant="secondary"
          onPress={() => void Linking.openURL(`${apiBaseUrl()}/connections`)}
        />
      ) : (
        <Pressable
          accessibilityRole="button"
          accessibilityLabel="Connect with Strava"
          disabled={busy}
          onPress={connect}
          style={{ opacity: busy ? 0.5 : 1, alignSelf: 'flex-start' }}
        >
          <Image source={STRAVA_CONNECT} style={styles.stravaConnect} resizeMode="contain" />
        </Pressable>
      )}
      <Image
        source={STRAVA_POWERED_BY}
        accessibilityLabel="Powered by Strava"
        style={styles.stravaPowered}
        resizeMode="contain"
      />
    </Card>
  );
}

export function GarminCard({ data, api, onChange }: CardProps) {
  const [key, setKey] = useState('');
  const [busy, setBusy] = useState(false);
  const [feedback, setFeedback] = useState<Feedback>(null);

  async function save() {
    setFeedback(null);
    if (!key.trim()) {
      setFeedback({ ok: false, message: 'Paste your Garmin personal API key first.' });
      return;
    }
    setBusy(true);
    try {
      const res = await unwrap(
        api.PUT('/api/v1/connections/garmin/key', { body: { key: key.trim() } }),
      );
      setKey('');
      setFeedback({ ok: true, message: res.message });
      await onChange();
    } catch (err) {
      setFeedback({ ok: false, message: errorMessage(err) });
    } finally {
      setBusy(false);
    }
  }

  return (
    <Card>
      <View style={styles.head}>
        <AppText variant="subheading">Garmin</AppText>
        <StatusLight {...lightFor(data, 'garmin')} prefix="Garmin" />
      </View>
      <AppText variant="small" tone="secondary">
        Activity, workouts, weight and body composition. {lastSync(data, 'garmin')}
        {data.garmin_key_saved ? ` Key saved ${formatDate(data.garmin_key_saved)}.` : ''}
      </AppText>
      {fixHint(data, 'garmin') ? (
        <AppText variant="small" tone="danger">
          {fixHint(data, 'garmin')}
        </AppText>
      ) : null}
      <TextField
        label={data.connected.garmin ? 'Replace the personal API key' : 'Personal API key'}
        value={key}
        onChangeText={setKey}
        secureTextEntry
        autoCapitalize="none"
        autoCorrect={false}
        hint="Stored encrypted and never shown again."
      />
      <FeedbackBanner value={feedback} />
      <Button title="Save key" onPress={save} loading={busy} />
    </Card>
  );
}

export function GarminBpCard({ data, api, onChange }: CardProps) {
  const [email, setEmail] = useState('');
  const [password, setPassword] = useState('');
  const [code, setCode] = useState('');
  const [busy, setBusy] = useState(false);
  const [feedback, setFeedback] = useState<Feedback>(null);
  const [needsCode, setNeedsCode] = useState(false);
  const pending = needsCode || data.garmin_bp_code_pending;
  const connected = data.connected.garmin_bp;

  async function run(action: () => Promise<{ message: string }>, after?: () => void) {
    setFeedback(null);
    setBusy(true);
    try {
      const res = await action();
      setFeedback({ ok: true, message: res.message });
      after?.();
      await onChange();
    } catch (err) {
      setFeedback({ ok: false, message: errorMessage(err) });
    } finally {
      setBusy(false);
    }
  }

  const start = () =>
    run(async () => {
      const res = await unwrap(
        api.POST('/api/v1/connections/garmin-bp/start', {
          body: { email: email.trim(), password },
        }),
      );
      setPassword('');
      setNeedsCode(res.status === 'needs_code');
      return res;
    });
  const sendCode = () =>
    run(
      () => unwrap(api.POST('/api/v1/connections/garmin-bp/code', { body: { code: code.trim() } })),
      () => {
        setCode('');
        setNeedsCode(false);
      },
    );
  const cancel = () =>
    run(
      () => unwrap(api.POST('/api/v1/connections/garmin-bp/cancel')),
      () => setNeedsCode(false),
    );
  const signOut = () => run(() => unwrap(api.DELETE('/api/v1/connections/garmin-bp')));

  return (
    <Card>
      <View style={styles.head}>
        <AppText variant="subheading">Garmin blood pressure</AppText>
        <StatusLight {...lightFor(data, 'garmin_bp')} prefix="Garmin blood pressure" />
      </View>
      <AppText variant="small" tone="secondary">
        Index BPM readings, through Garmin Connect. Your Garmin password is passed to Garmin and
        never stored. {lastSync(data, 'garmin_bp')}
      </AppText>
      <FeedbackBanner value={feedback} />
      {pending ? (
        <>
          <TextField
            label="One-time code from Garmin"
            value={code}
            onChangeText={setCode}
            keyboardType="number-pad"
            autoComplete="one-time-code"
            textContentType="oneTimeCode"
          />
          <View style={styles.row}>
            <Button title="Finish signing in" onPress={sendCode} loading={busy} />
            <Button title="Cancel" variant="secondary" onPress={cancel} disabled={busy} />
          </View>
        </>
      ) : connected ? (
        <Button
          title="Sign out of Garmin Connect"
          variant="secondary"
          onPress={signOut}
          loading={busy}
        />
      ) : (
        <>
          <TextField
            label="Garmin Connect email"
            value={email}
            onChangeText={setEmail}
            autoCapitalize="none"
            keyboardType="email-address"
            autoComplete="email"
          />
          <TextField
            label="Garmin Connect password"
            value={password}
            onChangeText={setPassword}
            secureTextEntry
            autoComplete="password"
          />
          <Button title="Sign in to Garmin Connect" onPress={start} loading={busy} />
        </>
      )}
    </Card>
  );
}

export function LibreCard({ data, api, onChange }: CardProps) {
  const [email, setEmail] = useState('');
  const [password, setPassword] = useState('');
  const [busy, setBusy] = useState(false);
  const [feedback, setFeedback] = useState<Feedback>(null);
  const [guideOpen, setGuideOpen] = useState<boolean | null>(null);
  const theme = useTheme();
  const connected = data.connected.libre;
  // The steps are open until Libre is connected, then fold away unless the person opens them.
  const showGuide = guideOpen ?? !connected;
  const light = lightFor(data, 'libre');
  const askToSignIn = !connected || light.level === 'error';

  async function run(action: () => Promise<{ message: string }>) {
    setFeedback(null);
    setBusy(true);
    try {
      const res = await action();
      setFeedback({ ok: true, message: res.message });
      await onChange();
    } catch (err) {
      setFeedback({ ok: false, message: errorMessage(err) });
    } finally {
      setPassword('');
      setBusy(false);
    }
  }

  const connect = () =>
    run(() =>
      unwrap(
        api.POST('/api/v1/connections/libre/start', {
          body: { email: email.trim(), password },
        }),
      ),
    );
  const disconnect = () => run(() => unwrap(api.DELETE('/api/v1/connections/libre')));
  const fix = fixHint(data, 'libre');

  return (
    <Card>
      <View style={styles.head}>
        <AppText variant="subheading">FreeStyle Libre</AppText>
        <StatusLight {...light} prefix="FreeStyle Libre" />
      </View>
      <AppText variant="small" tone="secondary">
        Glucose from a FreeStyle Libre 2 or 3, every 5 minutes, through LibreLinkUp.{' '}
        {lastSync(data, 'libre')}
      </AppText>
      {fix ? (
        <AppText variant="small" tone="secondary">
          {fix}
        </AppText>
      ) : null}
      <FeedbackBanner value={feedback} />
      <View style={[styles.guide, { borderColor: theme.border }]}>
        <Pressable
          accessibilityRole="button"
          accessibilityState={{ expanded: showGuide }}
          onPress={() => setGuideOpen(!showGuide)}
          style={styles.guideHead}
        >
          <AppText bold>How to set it up</AppText>
          <AppText tone="secondary">{showGuide ? '−' : '+'}</AppText>
        </Pressable>
        {showGuide ? (
          <View style={styles.steps}>
            {data.libre_guide.steps.map((step, i) => (
              <AppText key={step} variant="small">
                {`${i + 1}. ${step}`}
              </AppText>
            ))}
            {data.libre_guide.notes.map((note) => (
              <AppText key={note} variant="caption" tone="secondary">
                {note}
              </AppText>
            ))}
          </View>
        ) : null}
      </View>
      {askToSignIn ? (
        <>
          <TextField
            label="LibreLinkUp email"
            value={email}
            onChangeText={setEmail}
            autoCapitalize="none"
            keyboardType="email-address"
            autoComplete="email"
          />
          <TextField
            label="LibreLinkUp password"
            value={password}
            onChangeText={setPassword}
            secureTextEntry
            autoComplete="password"
          />
          <Button title="Connect FreeStyle Libre" onPress={connect} loading={busy} />
        </>
      ) : null}
      {connected ? (
        <Button
          title="Disconnect FreeStyle Libre"
          variant="secondary"
          onPress={disconnect}
          loading={busy}
        />
      ) : null}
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
  stravaConnect: { width: 237, height: 48 },
  stravaPowered: { width: 178, height: 18 },
  row: { flexDirection: 'row', gap: space.sm, flexWrap: 'wrap' },
  guide: { borderTopWidth: StyleSheet.hairlineWidth, paddingTop: space.sm },
  guideHead: {
    flexDirection: 'row',
    justifyContent: 'space-between',
    alignItems: 'center',
    minHeight: 44,
  },
  steps: { gap: space.xs, paddingBottom: space.sm },
});
