import { router } from 'expo-router';
import { StyleSheet, View } from 'react-native';

import type { HighlightMetric } from '@/api/types';
import { AppText, Sparkline, StatusLight, Tile } from '@/components/ui';
import { formatNumber } from '@/lib/format';
import { hrefForLink } from '@/navigation/tabs';

type Change = Pick<HighlightMetric, 'change' | 'direction' | 'unit' | 'change_text'>;

/** The change in words, from the server when it wrote one, or from the number. */
function changeWords(m: Change): string {
  if (m.change_text) return m.change_text;
  const way = m.change! > 0 ? 'up' : m.change! < 0 ? 'down' : 'unchanged';
  return `${way} ${formatNumber(Math.abs(m.change!))}${m.unit ? ` ${m.unit}` : ''}`;
}

/**
 * "↓ down 4.5 mg/dL from your previous 4 weeks, better". The arrow shows the way the number
 * moved and the word says whether that is good, so neither colour nor symbol carries it alone.
 */
export function changeText(m: Change): string {
  if (m.change === null || m.change === undefined) return m.change_text || 'No baseline yet';
  // A change the server calls steady gets a level arrow, whichever way the number moved.
  const arrow = m.direction === 'steady' || m.change === 0 ? '→' : m.change > 0 ? '↑' : '↓';
  return `${arrow} ${changeWords(m)}${m.direction ? `, ${m.direction}` : ''}`;
}

/** The same change for a screen reader, without symbols. */
function spokenChange(m: Change): string {
  if (m.change === null || m.change === undefined) return m.change_text || 'no baseline yet';
  return `${changeWords(m)}${m.direction ? `, ${m.direction}` : ''}`;
}

export function HighlightTile({ metric }: { metric: HighlightMetric }) {
  const href = hrefForLink(metric.link, metric.chart);
  const label = [
    metric.label,
    metric.display,
    spokenChange(metric),
    metric.zone ? metric.zone.label : null,
    href ? 'Opens the details' : null,
  ]
    .filter(Boolean)
    .join(', ');
  return (
    <Tile
      testID={`highlight-${metric.key}`}
      label={metric.label}
      value={metric.display}
      accessibilityLabel={label}
      onPress={href ? () => router.push(href) : undefined}
    >
      <AppText variant="small" tone="secondary">
        {changeText(metric)}
      </AppText>
      {metric.zone ? <StatusLight level={metric.zone.level} label={metric.zone.label} /> : null}
      {metric.spark.length > 1 ? (
        <View style={styles.spark}>
          <Sparkline points={metric.spark} />
        </View>
      ) : null}
    </Tile>
  );
}

const styles = StyleSheet.create({
  spark: { marginTop: 2 },
});
