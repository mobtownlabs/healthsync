import { useEffect, useState, type ReactNode } from 'react';
import { StyleSheet, View } from 'react-native';

import type { ScheduleStatus } from '@/api/types';
import { AppText, Button, Card, StatusLight } from '@/components/ui';
import { countdown, STATE_LEVEL, STATE_WORDS } from '@/lib/countdown';
import { formatDateTime, formatNumber } from '@/lib/format';
import { space, status, useTheme } from '@/theme';

import { ProgressRing } from './ProgressRing';

/** The time now, updated every `ms`, so countdown text ticks without reloading. */
export function useNow(ms = 30_000): number {
  const [now, setNow] = useState(() => Date.now());
  useEffect(() => {
    const id = setInterval(() => setNow(Date.now()), ms);
    return () => clearInterval(id);
  }, [ms]);
  return now;
}

/** One scheduled drug: time since the last dose, the next due time, a ring toward it, the state. */
export function DoseCountdownCard({
  row,
  loadedAt,
  now,
  onLogNow,
  logging,
  onEdit,
  children,
}: {
  row: ScheduleStatus;
  /** When the status was loaded (ms), so the countdown adds the time gone by since. */
  loadedAt: number;
  now: number;
  onLogNow: () => void;
  logging?: boolean;
  onEdit: () => void;
  children?: ReactNode;
}) {
  const theme = useTheme();
  const c = countdown(row, Math.max(0, (now - loadedAt) / 1000));
  const ringColor =
    c.state === 'ok' ? theme.series : c.state === 'due' ? status.warning : status.critical;
  return (
    <Card testID={`dose-card-${row.id}`}>
      <View style={styles.head}>
        <AppText variant="subheading" bold style={styles.grow}>
          {row.drug}
          {row.dose_mg !== null ? ` ${formatNumber(row.dose_mg, 2)} mg` : ''}
        </AppText>
        <StatusLight level={STATE_LEVEL[c.state]} label={STATE_WORDS[c.state]} />
      </View>
      <AppText variant="small" tone="secondary">
        {row.description}
      </AppText>
      <View style={styles.body}>
        {c.progress !== null ? <ProgressRing progress={c.progress} color={ringColor} /> : null}
        <View style={styles.grow}>
          <AppText bold>{c.nextText}</AppText>
          <AppText variant="small">{c.sinceText}</AppText>
          {row.last_dose ? (
            <AppText variant="caption" tone="secondary">
              {formatDateTime(row.last_dose)}
            </AppText>
          ) : null}
        </View>
      </View>
      <View style={styles.actions}>
        <Button title="Log dose now" onPress={onLogNow} loading={logging} />
        <Button title="Change schedule" variant="link" onPress={onEdit} />
      </View>
      {children}
    </Card>
  );
}

const styles = StyleSheet.create({
  head: { flexDirection: 'row', alignItems: 'center', gap: space.sm, flexWrap: 'wrap' },
  body: { flexDirection: 'row', alignItems: 'center', gap: space.md },
  grow: { flex: 1 },
  actions: { flexDirection: 'row', alignItems: 'center', gap: space.md, flexWrap: 'wrap' },
});
