import { router } from 'expo-router';
import { useState } from 'react';
import { Platform, Pressable, StyleSheet, useWindowDimensions, View } from 'react-native';

import type { RecentCard as Card, RecentWindow } from '@/api/types';
import { AppText, Sparkline } from '@/components/ui';
import { radius, space, status, type, useTheme } from '@/theme';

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

/**
 * Average glyph width as a share of the font size. On phones the real text layout corrects a wrong
 * guess (see RecentCard), so the guess can be near. The web cannot measure, so it errs wide.
 */
const GLYPH = Platform.OS === 'web' ? 0.75 : 0.62;
const CELL_PAD = (space.sm + 1) * 2;

/**
 * One row when every cell is wide enough for its longest value and label at the current text size,
 * otherwise two columns. Values are never cut short.
 */
export function cellColumns(
  width: number,
  cells: Pick<Card['cells'][number], 'label' | 'display'>[],
  fontScale: number,
  glyph = GLYPH,
): number {
  const n = cells.length;
  if (n <= 2 || width <= 0) return Math.min(n, 2) || 1;
  const widest = Math.max(
    ...cells.map(
      (c) =>
        Math.max(c.display.length * type.body, c.label.length * type.caption) * glyph * fontScale,
    ),
  );
  const each = (width - space.sm * (n - 1)) / n - CELL_PAD;
  return each >= widest ? n : 2;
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
  // Where the real text layout found a line wrap at one row. Any width up to it stays in two columns.
  const [wrapped, setWrapped] = useState<{ width: number; fontScale: number } | null>(null);
  const estimate = cellColumns(cellsWidth, card.cells, fontScale);
  const stuck = wrapped && wrapped.fontScale === fontScale && cellsWidth <= wrapped.width;
  const cols = stuck ? 2 : estimate;
  const checkLines = (e: { nativeEvent: { lines: unknown[] } }) => {
    if (cols > 2 && cellsWidth > 0 && e.nativeEvent.lines.length > 1) {
      setWrapped({ width: cellsWidth, fontScale });
    }
  };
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
              <AppText
                variant="caption"
                tone="secondary"
                testID={`recent-${card.key}-label-${i}`}
                onTextLayout={checkLines}
              >
                {c.label}
              </AppText>
              <AppText
                bold={headline}
                testID={`recent-${card.key}-value-${i}`}
                onTextLayout={checkLines}
              >
                {c.display}
              </AppText>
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
