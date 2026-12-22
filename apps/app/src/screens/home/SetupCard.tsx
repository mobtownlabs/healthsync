import { router } from 'expo-router';
import { useState } from 'react';
import { Platform } from 'react-native';

import { unwrap } from '@/api/client';
import type { SetupItem, SetupStatus, SetupUpdate } from '@/api/types';
import { errorMessage } from '@/api/useApi';
import { useAuth } from '@/auth/AuthProvider';
import { AppText, Button, Card, ErrorBanner } from '@/components/ui';

/** The items to show. The phone item needs Health Connect, which the app offers only on Android. */
export function shownItems(status: SetupStatus): SetupItem[] {
  return status.items.filter((i) => i.key !== 'phone' || Platform.OS === 'android');
}

/** Whether the card is on Home: not hidden, and something left to do. */
export function cardVisible(status: SetupStatus | undefined): status is SetupStatus {
  if (!status || status.card_hidden || !Array.isArray(status.items)) return false;
  const items = shownItems(status);
  return items.length > 0 && items.some((i) => !i.done);
}

/** "Finish setting up", the open items as links into the walkthrough, and Hide. */
export function SetupCard({ status, onHidden }: { status: SetupStatus; onHidden: () => void }) {
  const { api } = useAuth();
  const [error, setError] = useState<string | null>(null);
  const items = shownItems(status);
  const next = items.find((i) => !i.done);
  const done = items.filter((i) => i.done).length;

  async function hide() {
    setError(null);
    try {
      await unwrap(api.POST('/api/v1/setup', { body: { card_hidden: true } as SetupUpdate }));
      onHidden();
    } catch (err) {
      setError(errorMessage(err));
    }
  }

  return (
    <Card testID="setup-card">
      <AppText bold>
        Finish setting up, {done} of {items.length} done
      </AppText>
      {next ? (
        <Button
          title={done === 0 ? 'Continue' : `Next, ${next.title}`}
          variant="link"
          onPress={() => router.push({ pathname: '/setup', params: { step: next.key } })}
          testID="setup-continue"
        />
      ) : null}
      {error ? <ErrorBanner message={error} /> : null}
      <Button title="Hide" variant="secondary" onPress={hide} testID="setup-hide" />
    </Card>
  );
}
