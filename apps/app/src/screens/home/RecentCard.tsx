import { router } from 'expo-router';
import { useState } from 'react';
import { Pressable, StyleSheet, View } from 'react-native';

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
      <View style={styles.cells}>
        {card.cells.map((c, i) => {
          const headline = i === card.headline;
          return (
            <View
              key={c.label}
              style={[
                styles.cell,
                headline && { backgroundColor: theme.surfaceAlt, borderColor: theme.series },
              ]}
              accessibilityState={{ selected: headline }}
              testID={`recent-${card.key}-cell-${i}`}
            >
              <AppText variant="caption" tone="secondary" numberOfLines={1}>
                {c.label}
              </AppText>
              <AppText
                bold={headline}
                numberOfLines={1}
                adjustsFontSizeToFit
                minimumFontScale={0.7}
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
              height={36}
            />
          ) : (
            <View style={{ height: 36 }} />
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
    flexGrow: 1,
    flexBasis: 70,
    borderWidth: 1,
    borderColor: 'transparent',
    borderRadius: radius.sm,
    padding: space.sm,
    gap: 2,
  },
});
