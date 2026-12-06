import { ScrollView, StyleSheet, View } from 'react-native';

import { space, useTheme } from '@/theme';

import { AppText } from './AppText';

export type Column<T> = {
  key: string;
  label: string;
  render?: (row: T) => string;
  /** Right-aligned, for numbers. */
  numeric?: boolean;
  width?: number;
};

export function formatCell(value: unknown): string {
  if (value === null || value === undefined || value === '') return '';
  if (typeof value === 'number') {
    return Number.isInteger(value) ? String(value) : value.toFixed(1);
  }
  if (typeof value === 'boolean') return value ? 'Yes' : 'No';
  if (Array.isArray(value)) return value.map(formatCell).join(', ');
  if (typeof value === 'object') return JSON.stringify(value);
  return String(value);
}

/** Columns for rows of plain objects, taken from the first row's keys. */
export function columnsFor(
  rows: Record<string, unknown>[],
  max = 8,
): Column<Record<string, unknown>>[] {
  const first = rows[0];
  if (!first) return [];
  return Object.keys(first)
    .filter((k) => typeof first[k] !== 'object' || first[k] === null)
    .slice(0, max)
    .map((key) => ({
      key,
      label: key.replace(/_/g, ' '),
      numeric: typeof first[key] === 'number',
    }));
}

/** A plain table that scrolls sideways on narrow screens. */
export function DataTable<T>({
  columns,
  rows,
  caption,
}: {
  columns: Column<T>[];
  rows: T[];
  caption?: string;
}) {
  const theme = useTheme();
  const cell = (row: T, c: Column<T>) =>
    c.render ? c.render(row) : formatCell((row as Record<string, unknown>)[c.key]);
  return (
    <View>
      {caption ? (
        <AppText variant="caption" tone="secondary" style={styles.caption}>
          {caption}
        </AppText>
      ) : null}
      <ScrollView horizontal showsHorizontalScrollIndicator>
        <View accessibilityRole="list">
          <View style={[styles.row, { borderBottomColor: theme.border }]}>
            {columns.map((c) => (
              <AppText
                key={c.key}
                variant="small"
                bold
                style={[styles.cell, { width: c.width ?? 130 }, c.numeric && styles.numeric]}
              >
                {c.label}
              </AppText>
            ))}
          </View>
          {rows.map((row, i) => (
            <View
              key={i}
              style={[styles.row, { borderBottomColor: theme.border }]}
              accessible
              accessibilityLabel={columns.map((c) => `${c.label} ${cell(row, c)}`).join(', ')}
            >
              {columns.map((c) => (
                <AppText
                  key={c.key}
                  variant="small"
                  style={[styles.cell, { width: c.width ?? 130 }, c.numeric && styles.numeric]}
                >
                  {cell(row, c)}
                </AppText>
              ))}
            </View>
          ))}
        </View>
      </ScrollView>
    </View>
  );
}

const styles = StyleSheet.create({
  caption: { marginBottom: space.xs },
  row: { flexDirection: 'row', borderBottomWidth: StyleSheet.hairlineWidth * 2 },
  cell: { paddingVertical: space.sm, paddingHorizontal: space.xs },
  numeric: { textAlign: 'right' },
});
