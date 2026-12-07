import { StyleSheet, View } from 'react-native';

import type { Dose, SyncSource, UploadRecord } from '@/api/types';
import { AppText, Card, StatusLight } from '@/components/ui';
import { formatDate, formatDateTime, formatNumber } from '@/lib/format';
import { isRepeatMessage } from '@/lib/upload';
import { space, useTheme } from '@/theme';

function Row({ children }: { children: React.ReactNode }) {
  const theme = useTheme();
  return <View style={[styles.row, { borderBottomColor: theme.border }]}>{children}</View>;
}

export function DoseList({ doses }: { doses: Dose[] }) {
  return (
    <View>
      {doses.map((d, i) => (
        <Row key={`${d.ts}-${d.drug}-${i}`}>
          <View style={styles.grow}>
            <AppText bold>
              {d.drug}
              {d.dose_mg !== null ? ` ${formatNumber(d.dose_mg, 2)} mg` : ''}
            </AppText>
            {d.note ? (
              <AppText variant="small" tone="secondary">
                {d.note}
              </AppText>
            ) : null}
          </View>
          <AppText variant="small" tone="secondary">
            {formatDateTime(d.ts)}
          </AppText>
        </Row>
      ))}
    </View>
  );
}

/** Names for upload kinds when the caller has none from GET /uploads. */
const KIND_LABELS: Record<string, string> = {
  clarity_csv: 'Clarity CSV export',
  clarity_pdf: 'Clarity PDF report',
  labs_csv: 'Lab results CSV',
  unknown: 'Unrecognised file',
};

export function uploadKindLabel(kind: string, kinds?: Record<string, string>): string {
  const known = kinds?.[kind] ?? KIND_LABELS[kind];
  if (known) return known;
  const words = kind.replace(/_/g, ' ');
  return words.charAt(0).toUpperCase() + words.slice(1);
}

export function UploadList({
  uploads,
  kinds,
}: {
  uploads: UploadRecord[];
  kinds?: Record<string, string>;
}) {
  return (
    <View>
      {uploads.map((u, i) => (
        <Row key={`${u.uploaded_at}-${i}`}>
          <View style={styles.grow}>
            <AppText bold>{uploadKindLabel(u.kind, kinds)}</AppText>
            <AppText variant="small" tone="secondary" numberOfLines={2}>
              {u.status === 'ok' ? u.summary : u.error}
            </AppText>
            <AppText variant="caption" tone="secondary">
              {[u.filename, formatDateTime(u.uploaded_at)].filter(Boolean).join(' · ')}
            </AppText>
          </View>
          <StatusLight
            level={u.status === 'ok' ? 'ok' : 'error'}
            label={
              u.status !== 'ok'
                ? 'Failed'
                : isRepeatMessage(u.summary)
                  ? 'Already imported'
                  : 'Imported'
            }
          />
        </Row>
      ))}
    </View>
  );
}

/** One card per automatic source, with its light and what to do when it needs fixing. */
export function SyncCards({ sources }: { sources: SyncSource[] }) {
  return (
    <View style={styles.cards}>
      {sources.map((s) => (
        <Card key={s.source}>
          <View style={styles.head}>
            <AppText variant="subheading">{s.label}</AppText>
            <StatusLight
              level={s.health?.level ?? 'off'}
              label={s.health?.label ?? 'Unknown'}
              prefix={s.label}
            />
          </View>
          {s.brings ? (
            <AppText variant="small" tone="secondary">
              {s.brings}
            </AppText>
          ) : null}
          <AppText variant="small" tone="secondary">
            {s.last_success ? `Last sync ${formatDateTime(s.last_success)}` : 'Not synced yet'}
            {s.data_through ? `. Data through ${formatDate(s.data_through)}` : ''}
          </AppText>
          {s.last_error ? (
            <AppText variant="small" tone="danger">
              {s.fix || s.last_error}
            </AppText>
          ) : null}
        </Card>
      ))}
    </View>
  );
}

const styles = StyleSheet.create({
  row: {
    flexDirection: 'row',
    alignItems: 'center',
    gap: space.md,
    paddingVertical: space.sm,
    borderBottomWidth: StyleSheet.hairlineWidth * 2,
  },
  grow: { flex: 1, gap: 2 },
  cards: { gap: space.md },
  head: {
    flexDirection: 'row',
    justifyContent: 'space-between',
    alignItems: 'center',
    flexWrap: 'wrap',
    gap: space.sm,
  },
});
