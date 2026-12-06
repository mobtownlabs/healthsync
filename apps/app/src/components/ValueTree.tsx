import { StyleSheet, View } from 'react-native';

import { AppText, Card, DataTable, columnsFor, formatCell } from '@/components/ui';
import { space, useTheme } from '@/theme';

export function humanize(key: string): string {
  const words = key.replace(/_/g, ' ').trim();
  return words.charAt(0).toUpperCase() + words.slice(1);
}

function isPlainObject(v: unknown): v is Record<string, unknown> {
  return typeof v === 'object' && v !== null && !Array.isArray(v);
}

/**
 * Shows any JSON answer from the API as headings, label and value rows, and tables. Used by the
 * placeholder screens until each gets its own design.
 */
export function ValueTree({ value, depth = 0 }: { value: unknown; depth?: number }) {
  const theme = useTheme();
  if (Array.isArray(value)) {
    if (value.length === 0) {
      return (
        <AppText variant="small" tone="secondary">
          None
        </AppText>
      );
    }
    if (value.every(isPlainObject)) {
      return <DataTable rows={value} columns={columnsFor(value)} />;
    }
    if (value.every((v) => typeof v === 'string')) {
      return (
        <View style={styles.list}>
          {value.map((v, i) => (
            <AppText key={i} variant="small">
              {`• ${v}`}
            </AppText>
          ))}
        </View>
      );
    }
    return <AppText variant="small">{formatCell(value)}</AppText>;
  }
  if (isPlainObject(value)) {
    const entries = Object.entries(value);
    const simple = entries.filter(([, v]) => !isPlainObject(v) && !Array.isArray(v));
    const nested = entries.filter(([, v]) => isPlainObject(v) || Array.isArray(v));
    return (
      <View style={styles.block}>
        {simple.map(([k, v]) =>
          // Long text, such as a note or a source, reads better under its label than squeezed
          // into a right-aligned column.
          typeof v === 'string' && v.length > 40 ? (
            <View key={k} style={[styles.long, { borderBottomColor: theme.border }]}>
              <AppText variant="small" tone="secondary">
                {humanize(k)}
              </AppText>
              <AppText variant="small">{v}</AppText>
            </View>
          ) : (
            <View key={k} style={[styles.pair, { borderBottomColor: theme.border }]}>
              <AppText variant="small" tone="secondary" style={styles.key}>
                {humanize(k)}
              </AppText>
              <AppText variant="small" style={styles.val}>
                {formatCell(v) || 'None'}
              </AppText>
            </View>
          ),
        )}
        {nested.map(([k, v]) =>
          depth === 0 ? (
            <Card key={k}>
              <AppText variant="subheading">{humanize(k)}</AppText>
              <ValueTree value={v} depth={depth + 1} />
            </Card>
          ) : (
            <View key={k} style={styles.block}>
              <AppText variant="small" bold>
                {humanize(k)}
              </AppText>
              <ValueTree value={v} depth={depth + 1} />
            </View>
          ),
        )}
      </View>
    );
  }
  return <AppText variant="small">{formatCell(value)}</AppText>;
}

const styles = StyleSheet.create({
  block: { gap: space.sm },
  list: { gap: 2 },
  pair: {
    flexDirection: 'row',
    gap: space.md,
    paddingVertical: space.xs,
    borderBottomWidth: StyleSheet.hairlineWidth,
  },
  long: { gap: 2, paddingVertical: space.xs, borderBottomWidth: StyleSheet.hairlineWidth },
  key: { flex: 1 },
  val: { flex: 1, textAlign: 'right' },
});
