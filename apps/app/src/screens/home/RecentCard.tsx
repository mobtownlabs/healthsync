import { router } from 'expo-router';
import { useState } from 'react';
import { Pressable, StyleSheet, useWindowDimensions, View } from 'react-native';

import type { RecentCard as Card, RecentWindow } from '@/api/types';
import { AppText, Sparkline } from '@/components/ui';
import { radius, space, status, useTheme } from '@/theme';

const ARROWS: Record<NonNullable<Card['verdict']>, string> = {
  better: '▲',
  worse: '▼',
  usual: '●',
  more: '▲',
  less: '▼',
};

const COLORS: Record<NonNullable<Card['verdict']>, string | null> = {
  better: status.good,
  worse: status.critical,
  usual: null,
  more: null,
  less: null,
};

/** Below this width, or with enlarged text, the cells sit two by two so no value wraps. */
const ROW_MIN_WIDTH = 560;
const ROW_MAX_FONT_SCALE = 1.15;

/** One row of cells on wide cards at normal text size, otherwise two columns. */
export function cellColumns(width: number, count: number, fontScale: number): number {
  if (count <= 2) return Math.max(count, 1);
  return width >= ROW_MIN_WIDTH && fontScale <= ROW_MAX_FONT_SCALE ? count : 2;
}

/** "▲ better", "▼ less than usual". The words always show, so colour is never the only signal. */
export function verdictLabel(card: Pick<Card, 'verdict' | 'verdict_text'>): string | null {
  if (!card.verdict) return null;
  return `${ARROWS[card.verdict]} ${card.verdict_text}`;
}

export function RecentCard({
  card,
  window,
  wide,
  now,
}: {
  card: Card;
  window: RecentWindow;
  /** The server's local now ("2026-12-21T13:40") when the card is opened, for the timeline. */
  now: () => string;
  /** Two cards to a row. */
  wide?: boolean;
}) {
  const theme = useTheme();
  const [sparkWidth, setSparkWidth] = useState(0);
  const [cellsWidth, setCellsWidth] = useState(0);
  const { fontScale } = useWindowDimensions();
  const cols = cellColumns(cellsWidth, card.cells.length, fontScale);
  const cellWidth = cellsWidth > 0 ? (cellsWidth - space.sm * (cols - 1)) / cols : undefined;
  const badge = verdictLabel(card);
  const color = card.verdict ? COLORS[card.verdict] : null;
  const label = [
    card.title,
    ...card.cells.map(
      (c, i) => `${c.label} ${c.display}${i === card.headline ? ', headline' : ''}`,
    ),
    card.verdict ? card.verdict_text : null,
    'Opens the timeline',
  ]
    .filter(Boolean)
    .join(', ');
  const open = () =>
    router.push({ pathname: '/timeline/[card]', params: { card: card.key, window, now: now() } });
  return (
    <Pressable
      testID={`recent-${card.key}`}
      onPress={open}
      accessibilityRole="button"
      accessibilityLabel={label}
      style={({ pressed }) => [
        styles.card,
        wide && styles.half,
        { backgroundColor: theme.surface, borderColor: theme.border },
        pressed && { opacity: 0.75 },
      ]}
    >
      <View style={styles.head}>
        <AppText variant="subheading">{card.title}</AppText>
        {badge ? (
          <View
            style={[
              styles.badge,
              { borderColor: color ?? theme.border, backgroundColor: theme.surfaceAlt },
            ]}
          >
            <AppText variant="caption" bold>
              {badge}
            </AppText>
          </View>
        ) : null}
      </View>
      <View
        style={styles.cells}
        testID={`recent-${card.key}-cells`}
        onLayout={(e) => setCellsWidth(Math.floor(e.nativeEvent.layout.width))}
      >
        {card.cells.map((c, i) => {
          const headline = i === card.headline;
          return (
            <View
              key={c.label}
              style={[
                styles.cell,
                { width: cellWidth, flexBasis: cellWidth ?? 70 },
                headline && { backgroundColor: theme.surfaceAlt, borderColor: theme.series },
              ]}
              accessibilityState={{ selected: headline }}
              testID={`recent-${card.key}-cell-${i}`}
            >
              <AppText variant="caption" tone="secondary">
                {c.label}
              </AppText>
              <AppText bold={headline}>{c.display}</AppText>
              {c.note ? (
                <AppText variant="caption" tone="secondary">
                  {c.note}
                </AppText>
              ) : null}
            </View>
          );
        })}
      </View>
      {(card.key === 'glucose' || card.key === 'sleep') && card.series.length > 1 ? (
        <View
          testID={`recent-${card.key}-spark`}
          onLayout={(e) => setSparkWidth(Math.floor(e.nativeEvent.layout.width))}
        >
          {sparkWidth > 0 ? (
            <Sparkline
              points={card.series as [string, number | null][]}
              width={sparkWidth}
              height={24}
            />
          ) : (
            <View style={{ height: 24 }} />
          )}
        </View>
      ) : null}
      {card.footnote ? (
        <AppText variant="caption" tone="secondary">
          {card.footnote}
        </AppText>
      ) : null}
    </Pressable>
  );
}

const styles = StyleSheet.create({
  card: {
    flexGrow: 1,
    flexBasis: 280,
    borderWidth: StyleSheet.hairlineWidth * 2,
    borderRadius: radius.md,
    padding: space.lg,
    gap: space.sm,
  },
  half: { flexBasis: '48%' },
  head: { flexDirection: 'row', justifyContent: 'space-between', alignItems: 'center', gap: 8 },
  badge: {
    borderWidth: 1,
    borderRadius: radius.pill,
    paddingHorizontal: space.sm,
    paddingVertical: 2,
    flexShrink: 1,
  },
  cells: { flexDirection: 'row', flexWrap: 'wrap', gap: space.sm },
  cell: {
    borderWidth: 1,
    borderColor: 'transparent',
    borderRadius: radius.sm,
    padding: space.sm,
    gap: 2,
  },
});
