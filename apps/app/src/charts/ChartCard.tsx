import { useState } from 'react';
import {
  Linking,
  Pressable,
  ScrollView,
  StyleSheet,
  View,
  type LayoutChangeEvent,
} from 'react-native';

import { AppText, Card, DataTable, StatusLight, Tile } from '@/components/ui';
import { space } from '@/theme';

import { DumbbellChart } from './DumbbellChart';
import { HbarChart } from './HbarChart';
import { LineChart } from './LineChart';
import { fmt } from './scale';
import { ScatterChart } from './ScatterChart';
import type {
  AnySpec,
  DumbbellSpec,
  HbarSpec,
  LineSpec,
  ScatterSpec,
  TableData,
  TilesSpec,
} from './types';

/** Spec types this version draws. Anything else shows its title and its table. */
export const DRAWN_TYPES = ['line', 'hbar', 'dumbbell', 'scatter', 'tiles'] as const;

function hasData(spec: AnySpec): boolean {
  switch (spec.type) {
    case 'line':
      return (spec as LineSpec).series.some((s) =>
        s.points.some((p) => p[1] !== null && p[1] !== undefined),
      );
    case 'hbar':
    case 'dumbbell':
      return ((spec as HbarSpec | DumbbellSpec).rows ?? []).length > 0;
    case 'scatter':
      return ((spec as ScatterSpec).points ?? []).length > 0;
    case 'tiles':
      return ((spec as TilesSpec).tiles ?? []).length > 0;
    default:
      return false;
  }
}

function Drawn({ spec, width, now }: { spec: AnySpec; width: number; now?: Date }) {
  switch (spec.type) {
    case 'line':
      return <LineChart spec={spec as LineSpec} width={width} now={now} />;
    case 'hbar':
      return <HbarChart spec={spec as HbarSpec} width={width} />;
    case 'dumbbell':
      return <DumbbellChart spec={spec as DumbbellSpec} width={width} />;
    case 'scatter':
      return <ScatterChart spec={spec as ScatterSpec} width={width} />;
    case 'tiles':
      return <Tiles spec={spec as TilesSpec} />;
    default:
      return null;
  }
}

function Tiles({ spec }: { spec: TilesSpec }) {
  return (
    <View style={styles.tiles}>
      {spec.tiles.map((t) => {
        const status = typeof t.status === 'string' ? { label: t.status } : t.status;
        return (
          <Tile
            key={t.label}
            label={t.label}
            value={t.value}
            accessibilityLabel={[t.label, t.value, t.context, status?.label]
              .filter(Boolean)
              .join(', ')}
          >
            {t.context ? (
              <AppText variant="caption" tone="secondary">
                {t.context}
              </AppText>
            ) : null}
            {status?.label && status.level ? (
              <StatusLight level={status.level} label={status.label} />
            ) : status?.label ? (
              <AppText variant="caption" bold>
                {status.label}
              </AppText>
            ) : null}
          </Tile>
        );
      })}
    </View>
  );
}

function cell(c: unknown): string {
  if (c === null || c === undefined) return '';
  return typeof c === 'number' ? fmt(c) : String(c);
}

function NumbersTable({ table }: { table: TableData }) {
  return (
    <ScrollView style={styles.tableScroll} nestedScrollEnabled>
      <DataTable
        rows={table.rows}
        columns={table.columns.map((label, ci) => ({
          key: String(ci),
          label,
          numeric: table.rows.some((r) => typeof r[ci] === 'number'),
          render: (row: unknown[]) => cell(row[ci]),
        }))}
      />
    </ScrollView>
  );
}

function TableToggle({ table }: { table: TableData }) {
  const [open, setOpen] = useState(false);
  return (
    <View style={styles.toggleBlock}>
      <Pressable
        onPress={() => setOpen((o) => !o)}
        accessibilityRole="button"
        accessibilityState={{ expanded: open }}
        hitSlop={8}
        style={styles.toggle}
      >
        <AppText variant="small" tone="link">
          {open ? '▾ Hide the numbers' : '▸ Show the numbers'}
        </AppText>
      </Pressable>
      {open ? <NumbersTable table={table} /> : null}
    </View>
  );
}

function ZoneSource({ spec }: { spec: AnySpec }) {
  if (!spec.zone_source) return null;
  const url = spec.zone_url && /^https:\/\//.test(spec.zone_url) ? spec.zone_url : null;
  return (
    <AppText variant="caption" tone="secondary">
      {'Zones from '}
      {url ? (
        <AppText
          variant="caption"
          tone="link"
          accessibilityRole="link"
          onPress={() => Linking.openURL(url)}
        >
          {spec.zone_source}
        </AppText>
      ) : (
        spec.zone_source
      )}
      {spec.zone_note ? `. ${spec.zone_note}` : ''}
    </AppText>
  );
}

/** A section title between groups of charts. */
export function ChartHeading({ title }: { title: string }) {
  return (
    <AppText
      variant="caption"
      tone="secondary"
      bold
      accessibilityRole="header"
      style={styles.heading}
    >
      {title.toUpperCase()}
    </AppText>
  );
}

/**
 * One chart spec as a card: title, subtitle, the chart, its notes, the zone source and a
 * "Show the numbers" table. `width` skips measuring, for tests; `now` fixes "(so far)" in tests.
 */
export function ChartCard({ spec, width, now }: { spec: AnySpec; width?: number; now?: Date }) {
  const [measured, setMeasured] = useState(0);
  const plotWidth = width ?? measured;
  if (spec.type === 'heading') return <ChartHeading title={spec.title ?? ''} />;
  const known = (DRAWN_TYPES as readonly string[]).includes(spec.type ?? '');
  const table = spec.table && spec.table.rows.length ? spec.table : null;
  const drawn = known && hasData(spec);
  const onLayout = (e: LayoutChangeEvent) => {
    const w = Math.floor(e.nativeEvent.layout.width);
    if (Math.abs(w - measured) >= 1) setMeasured(w);
  };
  return (
    <Card testID={spec.id ? `card-${spec.id}` : undefined}>
      {spec.title ? <AppText variant="subheading">{spec.title}</AppText> : null}
      {spec.subtitle ? (
        <AppText variant="small" tone="secondary">
          {spec.subtitle}
        </AppText>
      ) : null}
      {drawn ? (
        <View onLayout={width === undefined ? onLayout : undefined} style={styles.plot}>
          {plotWidth > 0 ? <Drawn spec={spec} width={Math.max(plotWidth, 240)} now={now} /> : null}
        </View>
      ) : known ? (
        <AppText variant="small" tone="secondary">
          {spec.empty || 'No data yet.'}
        </AppText>
      ) : null}
      {spec.note ? (
        <AppText variant="caption" tone="secondary">
          {spec.note}
        </AppText>
      ) : null}
      <ZoneSource spec={spec} />
      {table ? known ? <TableToggle table={table} /> : <NumbersTable table={table} /> : null}
    </Card>
  );
}

/** A tab's specs, in order: section titles and cards. */
/**
 * The charts of a tab. When `focus` names one of them (a home tile's chart), its position is passed
 * to `onFocusLayout` each time it moves, so the screen can scroll to it. Every card has the same
 * wrapper, so dropping `focus` does not draw the card again.
 */
export function ChartList({
  specs,
  now,
  focus,
  onFocusLayout,
}: {
  specs: AnySpec[];
  now?: Date;
  focus?: string;
  onFocusLayout?: (y: number) => void;
}) {
  return (
    <>
      {specs.map((spec, i) => (
        <View
          key={spec.id ?? i}
          testID={`chart-${spec.id ?? i}`}
          onLayout={
            focus && spec.id === focus && onFocusLayout
              ? (e) => onFocusLayout(e.nativeEvent.layout.y)
              : undefined
          }
        >
          <ChartCard spec={spec} now={now} />
        </View>
      ))}
    </>
  );
}

const styles = StyleSheet.create({
  plot: { width: '100%', gap: space.xs, zIndex: 2 },
  tiles: { flexDirection: 'row', flexWrap: 'wrap', gap: space.md },
  heading: { letterSpacing: 0.5, marginTop: space.md },
  toggleBlock: { gap: space.xs },
  toggle: { alignSelf: 'flex-start', paddingVertical: space.xs },
  tableScroll: { maxHeight: 360 },
});
