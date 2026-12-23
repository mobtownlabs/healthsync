import * as Clipboard from 'expo-clipboard';
import { router, useLocalSearchParams } from 'expo-router';
import { useEffect, useRef, useState } from 'react';
import { StyleSheet, View } from 'react-native';

import { unwrap } from '@/api/client';
import type { Me, ProfilePatch, SetupUpdate } from '@/api/types';
import { errorMessage, useApi } from '@/api/useApi';
import { useAuth } from '@/auth/AuthProvider';
import { GarminCard, OuraCard, StravaCard } from '@/components/connections';
import { HeightField } from '@/components/HeightField';
import { TimezonePicker } from '@/components/TimezonePicker';
import {
  AppText,
  Button,
  Card,
  ChoiceChips,
  ErrorBanner,
  FeedbackBanner,
  Screen,
  StatusLight,
  TextField,
  type Feedback,
  useScrollToTop,
} from '@/components/ui';
import { phoneHealth } from '@/health/service';
import { cmToFeetInches, feetInchesToCm, HEIGHT_ERROR } from '@/lib/height';
import { useIncomingFile } from '@/lib/incomingFile';
import { HealthConnectCard } from '@/screens/HealthConnectCard';
import { space } from '@/theme';

const STEPS = ['welcome', 'profile', 'source', 'claude'] as const;

/** The step a link opens at. The phone item opens the source step, where Health Connect is first. */
export function stepIndex(step: string | string[] | undefined): number {
  const key = Array.isArray(step) ? step[0] : step;
  if (key === 'phone') return STEPS.indexOf('source');
  const i = STEPS.indexOf(key as (typeof STEPS)[number]);
  return i < 0 ? 0 : i;
}

/** The phone's own time zone, or empty when it cannot say. */
function phoneTimeZone(): string {
  try {
    return Intl.DateTimeFormat().resolvedOptions().timeZone ?? '';
  } catch {
    return '';
  }
}

const SEXES: { value: '' | 'female' | 'male'; label: string }[] = [
  { value: '', label: 'Not set' },
  { value: 'female', label: 'Female' },
  { value: 'male', label: 'Male' },
];

/**
 * The first sign-in walkthrough, four steps that can each be skipped. Finishing, Skip on the last
 * step or Skip setup on the first records it as done (once), then goes Home.
 */
export default function SetupScreen() {
  const { api, me, reloadMe, noteSetupDone, setupWanted } = useAuth();
  const { step } = useLocalSearchParams<{ step?: string }>();
  const [index, setIndex] = useState(() => stepIndex(step));
  // A link to another step while this screen is open, such as from the Home card, moves to it.
  const [linkedStep, setLinkedStep] = useState(step);
  if (step !== linkedStep) {
    setLinkedStep(step);
    setIndex(stepIndex(step));
  }
  const incoming = useIncomingFile();
  const shownFile = useRef<string | null>(null);
  const [finishing, setFinishing] = useState(false);
  // Counts Finish presses; the effect below goes Home once for each, when the walkthrough has closed.
  const [leaveAsked, setLeaveAsked] = useState(0);
  const leaveDone = useRef(0);
  const [error, setError] = useState<string | null>(null);

  // Home opens once the root layout has rendered with the walkthrough closed. Going there sooner is
  // cancelled by the layout's guard, which would leave the person here after one tap.
  const closed = me?.setup_done !== false && !setupWanted;
  useEffect(() => {
    if (leaveAsked === leaveDone.current || !closed) return;
    leaveDone.current = leaveAsked;
    // From More or the Home card, Home is already below. Replacing would stack a second set of tabs.
    if (router.canGoBack()) router.dismissTo('/');
    else router.replace('/');
  }, [leaveAsked, closed]);

  // Before setup is done the tabs, and their Upload screen, are closed. A file shared into the app
  // waits on the Upload screen reached from here instead, still only sent once confirmed there.
  useEffect(() => {
    if (me?.setup_done === false && incoming && shownFile.current !== incoming.uri) {
      shownFile.current = incoming.uri;
      router.push('/setup-upload');
    }
  }, [incoming, me?.setup_done]);

  const next = () => setIndex((i) => Math.min(i + 1, STEPS.length - 1));

  async function finish() {
    setError(null);
    setFinishing(true);
    try {
      // Running it again from More changes nothing on the server.
      if (me?.setup_done !== true) {
        await unwrap(api.POST('/api/v1/setup', { body: { done: true } as SetupUpdate }));
        // The root layout opens Home only once the account says setup is done. The server has it
        // now, so the app says so too, even when reading the account again failed.
        await reloadMe();
      }
      // Also ends the walkthrough a sign-in opened for an account that had finished it before.
      noteSetupDone();
      setLeaveAsked((n) => n + 1);
    } catch (err) {
      setError(errorMessage(err));
    } finally {
      setFinishing(false);
    }
  }

  const current = STEPS[index];
  return (
    <Screen>
      <TopOnStepChange index={index} />
      <AppText variant="caption" tone="secondary">
        {index + 1} of {STEPS.length}
      </AppText>
      {error ? <ErrorBanner message={error} /> : null}
      {current === 'welcome' ? (
        <>
          <AppText variant="title">Welcome to healthsync</AppText>
          <AppText>
            healthsync brings your glucose, sleep, activity and meals together, and lets you ask
            Claude about them. Setup takes about two minutes.
          </AppText>
          <View style={styles.row}>
            <Button title="Next" onPress={next} disabled={finishing} />
            <Button
              title="Skip setup"
              variant="secondary"
              onPress={() => void finish()}
              loading={finishing}
            />
          </View>
        </>
      ) : null}
      {current === 'profile' ? (
        me ? (
          <AboutYou me={me} onSaved={reloadMe} onNext={next} />
        ) : (
          <AppText tone="secondary">Loading your profile.</AppText>
        )
      ) : null}
      {current === 'source' ? <ConnectData onNext={next} /> : null}
      {current === 'claude' ? (
        <UseInClaude onFinish={() => void finish()} finishing={finishing} />
      ) : null}
    </Screen>
  );
}

/** Each step opens at its top, wherever the last one was left. */
function TopOnStepChange({ index }: { index: number }) {
  const toTop = useScrollToTop();
  const shown = useRef(index);
  useEffect(() => {
    if (shown.current === index) return;
    shown.current = index;
    toTop();
  }, [index, toTop]);
  return null;
}

function AboutYou({
  me,
  onSaved,
  onNext,
}: {
  me: Me;
  onSaved: () => Promise<void>;
  onNext: () => void;
}) {
  const { api } = useAuth();
  const [sex, setSex] = useState(me.sex as '' | 'female' | 'male');
  const [birthDate, setBirthDate] = useState(me.birth_date);
  const [height, setHeight] = useState(() => cmToFeetInches(me.height_cm));
  // A new account starts on UTC. The phone usually knows better.
  const [timezone, setTimezone] = useState(() =>
    me.timezone === 'UTC' || !me.timezone ? phoneTimeZone() || me.timezone : me.timezone,
  );
  const [busy, setBusy] = useState(false);
  const [feedback, setFeedback] = useState<Feedback>(null);

  async function save() {
    setFeedback(null);
    const heightCm = feetInchesToCm(height.feet, height.inches);
    if (heightCm === null) {
      setFeedback({ ok: false, message: HEIGHT_ERROR });
      return;
    }
    // Only what changed, so a field left alone is never cleared or rounded to the half inch.
    const saved = cmToFeetInches(me.height_cm);
    const heightChanged =
      height.feet.trim() !== saved.feet || height.inches.trim() !== saved.inches;
    const body: Partial<ProfilePatch> = {};
    if (sex !== me.sex) body.sex = sex;
    if (birthDate.trim() !== me.birth_date) body.birth_date = birthDate.trim();
    if (heightChanged && heightCm !== me.height_cm) body.height_cm = heightCm;
    if (timezone && timezone !== me.timezone) body.timezone = timezone;
    if (!Object.keys(body).length) {
      onNext();
      return;
    }
    setBusy(true);
    try {
      await unwrap(api.PATCH('/api/v1/me', { body: body as ProfilePatch }));
      await onSaved();
      onNext();
    } catch (err) {
      setFeedback({ ok: false, message: errorMessage(err) });
    } finally {
      setBusy(false);
    }
  }

  return (
    <>
      <AppText variant="title">About you</AppText>
      <AppText tone="secondary">
        These set your healthy ranges, for example how much sleep counts as enough. Each one is
        optional.
      </AppText>
      <Card>
        <AppText variant="small" bold>
          Sex
        </AppText>
        <ChoiceChips label="Sex" options={SEXES} value={sex} onChange={setSex} />
        <TextField
          label="Birth date"
          value={birthDate}
          onChangeText={setBirthDate}
          hint="YYYY-MM-DD"
          autoCapitalize="none"
        />
        <HeightField value={height} onChange={setHeight} />
        <TimezonePicker value={timezone} onChange={setTimezone} />
      </Card>
      <FeedbackBanner value={feedback} />
      <View style={styles.row}>
        <Button title="Next" onPress={() => void save()} loading={busy} />
        <Button title="Skip" variant="secondary" onPress={onNext} disabled={busy} />
      </View>
    </>
  );
}

function ConnectData({ onNext }: { onNext: () => void }) {
  const { api } = useAuth();
  const { data, error, reload } = useApi((a) => unwrap(a.GET('/api/v1/connections')));
  return (
    <>
      <AppText variant="title">Connect your data</AppText>
      <AppText tone="secondary">
        Connect what you use. You can add more later under More, Connections.
      </AppText>
      {error ? <ErrorBanner message={error} onRetry={() => reload()} /> : null}
      {data ? (
        <>
          {/* Apple Health or Health Connect read this phone, so they are offered only on one. */}
          {phoneHealth().supported ? <HealthConnectCard data={data} onChange={reload} /> : null}
          <OuraCard data={data} api={api} onChange={reload} />
          <GarminCard data={data} api={api} onChange={reload} />
          <StravaCard data={data} api={api} onChange={reload} />
        </>
      ) : null}
      <Card>
        <AppText variant="subheading">Dexcom Clarity</AppText>
        <AppText variant="small" tone="secondary">
          Glucose and meals from a Stelo or other Dexcom sensor come as a Clarity export.
        </AppText>
        <Button
          title="Upload a Clarity file"
          variant="secondary"
          onPress={() => router.push('/setup-upload')}
        />
      </Card>
      <View style={styles.row}>
        <Button title="Next" onPress={onNext} />
        <Button title="Skip" variant="secondary" onPress={onNext} />
      </View>
    </>
  );
}

/** How often the Claude light is checked while this step is open. */
const CLAUDE_POLL_MS = 5000;

function UseInClaude({ onFinish, finishing }: { onFinish: () => void; finishing: boolean }) {
  const { data, error, reload } = useApi((a) => unwrap(a.GET('/api/v1/connections')));
  const [copied, setCopied] = useState(false);
  const connected = !!data?.claude.connected;

  // The light turns green once Claude signs in, which happens in another app.
  useEffect(() => {
    if (connected) return;
    const timer = setInterval(() => void reload(), CLAUDE_POLL_MS);
    return () => clearInterval(timer);
  }, [connected, reload]);

  async function copy() {
    if (!data) return;
    await Clipboard.setStringAsync(data.mcp_url);
    setCopied(true);
  }

  return (
    <>
      <AppText variant="title">Use it in Claude</AppText>
      <AppText tone="secondary">
        Add healthsync to Claude, then ask about your glucose, sleep and meals in plain words.
      </AppText>
      {error ? <ErrorBanner message={error} onRetry={() => reload()} /> : null}
      <Card>
        <View style={styles.head}>
          <AppText variant="subheading">Claude</AppText>
          <StatusLight
            level={connected ? 'ok' : 'off'}
            label={connected ? 'Connected' : 'Not connected'}
            prefix="Claude"
          />
        </View>
        {data ? (
          <>
            <AppText selectable variant="small">
              {data.mcp_url}
            </AppText>
            <Button
              title={copied ? 'Copied' : 'Copy address'}
              variant="secondary"
              onPress={() => void copy()}
            />
          </>
        ) : null}
        <AppText variant="small">1. Open Claude&apos;s connector settings.</AppText>
        <AppText variant="small">2. Add a custom connector with this address.</AppText>
        <AppText variant="small">3. Sign in with your healthsync email and password.</AppText>
      </Card>
      <View style={styles.row}>
        <Button title="Finish" onPress={onFinish} loading={finishing} />
        <Button title="Skip" variant="secondary" onPress={onFinish} disabled={finishing} />
      </View>
    </>
  );
}

const styles = StyleSheet.create({
  row: { flexDirection: 'row', gap: space.sm, flexWrap: 'wrap' },
  head: {
    flexDirection: 'row',
    justifyContent: 'space-between',
    alignItems: 'center',
    flexWrap: 'wrap',
    gap: space.sm,
  },
});
