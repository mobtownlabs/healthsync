import * as Linking from 'expo-linking';
import { useEffect, useRef, useState } from 'react';
import { ActivityIndicator, Platform, StyleSheet, View } from 'react-native';

import { unwrap } from '@/api/client';
import type { MealSuggestion } from '@/api/types';
import { errorMessage } from '@/api/useApi';
import { useAuth } from '@/auth/AuthProvider';
import { AppText, Button, ErrorBanner } from '@/components/ui';
import {
  cameraAccess,
  hasSeenPhotoNotice,
  markPhotoNoticeSeen,
  pickPhoto,
  requestCamera,
  shrinkPhoto,
  type PhotoSource,
} from '@/lib/mealPhoto';
import { radius, space, useTheme } from '@/theme';

export const PHOTO_NOTICE =
  'Your photo is sent to Anthropic, using your own API key, so Claude can describe the meal. healthsync does not store the photo. You check the description before anything is saved.';
export const CAMERA_NOTICE =
  'Your phone will ask to let healthsync use the camera. It is used only when you take a photo of a meal.';
const CAMERA_OFF =
  'healthsync may not use the camera, so no photo was taken. You can allow it in Settings, choose a photo instead, or type the meal.';

/** What to explain before going on. */
type Ask = { source: PhotoSource; privacy: boolean; camera: boolean };
type Problem = { message: string; settings?: boolean };

/**
 * Take or choose a photo of a meal and have Claude suggest a description. It only hands the
 * suggestion to the form. Nothing is saved here, and leaving the form stops the request.
 */
export function MealPhoto({ onSuggest }: { onSuggest: (suggestion: MealSuggestion) => void }) {
  const { api, me } = useAuth();
  const theme = useTheme();
  const [ask, setAsk] = useState<Ask | null>(null);
  const [step, setStep] = useState<'shrinking' | 'describing' | null>(null);
  const [problem, setProblem] = useState<Problem | null>(null);
  /** The photo being worked on. Cancelling or leaving aborts it, and its late answer is dropped. */
  const current = useRef<AbortController | null>(null);

  useEffect(() => () => current.current?.abort(), []);

  async function press(source: PhotoSource) {
    setProblem(null);
    try {
      const camera = source === 'camera' ? await cameraAccess() : 'granted';
      if (camera === 'blocked') {
        setProblem({ message: CAMERA_OFF, settings: true });
        return;
      }
      const privacy = !me || !(await hasSeenPhotoNotice(me.id));
      if (privacy || camera === 'askable') {
        setAsk({ source, privacy, camera: camera === 'askable' });
        return;
      }
      await open(source);
    } catch (err) {
      setProblem({ message: errorMessage(err) });
    }
  }

  async function agree({ source, privacy, camera }: Ask) {
    setAsk(null);
    try {
      if (privacy && me) void markPhotoNoticeSeen(me.id);
      if (camera) {
        const answer = await requestCamera();
        if (answer !== 'granted') {
          setProblem({ message: CAMERA_OFF, settings: answer === 'blocked' });
          return;
        }
      }
      await open(source);
    } catch (err) {
      setProblem({ message: errorMessage(err) });
    }
  }

  async function open(source: PhotoSource) {
    const uri = await pickPhoto(source);
    if (uri) void describe(uri);
  }

  async function describe(uri: string) {
    current.current?.abort();
    const run = new AbortController();
    current.current = run;
    setProblem(null);
    setStep('shrinking');
    try {
      const image = await shrinkPhoto(uri);
      if (run.signal.aborted) return;
      setStep('describing');
      const suggestion = await unwrap(
        api.POST('/api/v1/meals/describe-photo', { body: { image }, signal: run.signal }),
      );
      if (!run.signal.aborted) onSuggest(suggestion);
    } catch (err) {
      if (!run.signal.aborted) setProblem({ message: errorMessage(err) });
    } finally {
      if (current.current === run) {
        current.current = null;
        setStep(null);
      }
    }
  }

  function cancel() {
    current.current?.abort();
    current.current = null;
    setStep(null);
  }

  if (step) {
    return (
      <View style={styles.progress} accessibilityLiveRegion="polite" testID="photo-progress">
        <ActivityIndicator color={theme.series} />
        <AppText variant="small" style={styles.grow}>
          {step === 'shrinking'
            ? 'Preparing the photo.'
            : 'Claude is describing the photo. This can take up to a minute. You can keep typing.'}
        </AppText>
        <Button title="Stop" variant="link" onPress={cancel} accessibilityHint="Stop the photo" />
      </View>
    );
  }

  if (ask) {
    return (
      <View
        style={[styles.notice, { backgroundColor: theme.noticeBackground }]}
        testID="photo-notice"
      >
        {ask.privacy ? <AppText variant="small">{PHOTO_NOTICE}</AppText> : null}
        {ask.camera ? <AppText variant="small">{CAMERA_NOTICE}</AppText> : null}
        <View style={styles.row}>
          <Button title="Continue" onPress={() => void agree(ask)} />
          <Button title="Not now" variant="secondary" onPress={() => setAsk(null)} />
        </View>
      </View>
    );
  }

  return (
    <View style={styles.wrap}>
      <View style={styles.row}>
        {Platform.OS === 'web' ? null : (
          <Button title="Take a photo" variant="secondary" onPress={() => void press('camera')} />
        )}
        <Button title="Choose a photo" variant="secondary" onPress={() => void press('library')} />
      </View>
      {problem ? <ErrorBanner message={problem.message} /> : null}
      {problem?.settings ? (
        <Button title="Open settings" variant="link" onPress={() => void Linking.openSettings()} />
      ) : null}
    </View>
  );
}

const styles = StyleSheet.create({
  wrap: { gap: space.sm },
  row: { flexDirection: 'row', flexWrap: 'wrap', alignItems: 'center', gap: space.md },
  progress: { flexDirection: 'row', alignItems: 'center', gap: space.md, minHeight: 44 },
  grow: { flex: 1 },
  notice: { borderRadius: radius.sm, padding: space.md, gap: space.sm },
});
