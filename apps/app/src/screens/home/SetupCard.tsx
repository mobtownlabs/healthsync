import { router } from 'expo-router';
import { useState } from 'react';
import { Platform, StyleSheet, View } from 'react-native';

import { unwrap } from '@/api/client';
import type { SetupItem, SetupStatus, SetupUpdate } from '@/api/types';
import { errorMessage } from '@/api/useApi';
import { useAuth } from '@/auth/AuthProvider';
import { AppText, Button, Card, ErrorBanner, StatusLight } from '@/components/ui';
import { space } from '@/theme';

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
      <AppText variant="heading">Finish setting up</AppText>
      <AppText variant="small" tone="secondary">
        {done} of {items.length} done
      </AppText>
      <View style={styles.items}>
        {items
          .filter((i) => !i.done)
          .map((i) => (
            <Button
              key={i.key}
              title={i.title}
              variant="link"
              onPress={() => router.push({ pathname: '/setup', params: { step: i.key } })}
              testID={`setup-item-${i.key}`}
            />
          ))}
      </View>
      {items.some((i) => i.done) ? (
        <View style={styles.items}>
          {items
            .filter((i) => i.done)
            .map((i) => (
              <StatusLight key={i.key} level="ok" label={`${i.title}, done`} />
            ))}
        </View>
      ) : null}
      {error ? <ErrorBanner message={error} /> : null}
      <Button title="Hide" variant="secondary" onPress={hide} testID="setup-hide" />
    </Card>
  );
}

const styles = StyleSheet.create({
  items: { gap: space.xs, alignItems: 'flex-start' },
});
