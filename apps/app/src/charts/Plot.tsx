import { useState, type ReactNode } from 'react';
import {
  Platform,
  StyleSheet,
  Text,
  View,
  type GestureResponderEvent,
  type LayoutChangeEvent,
  type PointerEvent,
} from 'react-native';
import Svg, { G } from 'react-native-svg';

import { useChartPalette } from './palette';

/** The system font on the web (SVG text would fall back to a serif); native uses its own. */
const CHART_FONT = Platform.select({
  web: "-apple-system, BlinkMacSystemFont, 'Segoe UI', Roboto, Helvetica, Arial, sans-serif",
  default: undefined,
});

export type Pointer = { x: number; y: number };

export type Tip = {
  /** Where the tooltip points, in plot coordinates. */
  x: number;
  y: number;
  /** The first line is the heading. */
  lines: string[];
};

/**
 * The frame every drawn chart shares: the static SVG, an overlay SVG for the crosshair and the
 * highlighted marks, a hit layer and the tooltip.
 *
 * Press and drag moves the crosshair and the tooltip; release hides them. A vertical swipe still
 * scrolls the screen, because the hit layer gives the touch up when the scroll view asks. On the web
 * a mouse hover works too.
 */
export function Plot({
  width,
  height,
  label,
  children,
  overlay,
  tip,
  onPointer,
  testID,
}: {
  width: number;
  height: number;
  label: string;
  children: ReactNode;
  overlay?: ReactNode;
  tip: Tip | null;
  onPointer: (p: Pointer | null) => void;
  testID?: string;
}) {
  const palette = useChartPalette();
  const [tipSize, setTipSize] = useState<{ w: number; h: number } | null>(null);
  const fromTouch = (e: GestureResponderEvent) =>
    onPointer({ x: e.nativeEvent.locationX, y: e.nativeEvent.locationY });
  const hover =
    Platform.OS === 'web'
      ? {
          onPointerMove: (e: PointerEvent) => {
            const n = e.nativeEvent as unknown as {
              pointerType?: string;
              offsetX?: number;
              offsetY?: number;
            };
            if (n.pointerType === 'touch') return;
            onPointer({ x: n.offsetX ?? 0, y: n.offsetY ?? 0 });
          },
          onPointerLeave: () => onPointer(null),
        }
      : {};

  let left = 0;
  let top = 0;
  if (tip && tipSize) {
    // Beside the pointer, kept inside the chart's width; above the finger, or below it near the top.
    left = Math.min(Math.max(tip.x + 12, 0), Math.max(width - tipSize.w - 2, 0));
    top = tip.y - tipSize.h - 14;
    if (top < -8) top = tip.y + 22;
  }
  return (
    <View style={{ width, height }} testID={testID}>
      {/* Labelled on a View: on the web an Svg passes native accessibility props to the DOM. */}
      <View accessible accessibilityRole="image" accessibilityLabel={label}>
        <Svg width={width} height={height}>
          <G fontFamily={CHART_FONT}>{children}</G>
        </Svg>
      </View>
      {overlay ? (
        <Svg width={width} height={height} style={StyleSheet.absoluteFill} pointerEvents="none">
          {overlay}
        </Svg>
      ) : null}
      <View
        style={[StyleSheet.absoluteFill, Platform.OS === 'web' && styles.crosshair]}
        testID={testID ? `${testID}-hit` : undefined}
        onStartShouldSetResponder={() => true}
        onResponderGrant={fromTouch}
        onResponderMove={fromTouch}
        onResponderRelease={() => onPointer(null)}
        onResponderTerminate={() => onPointer(null)}
        onResponderTerminationRequest={() => true}
        {...hover}
      />
      {tip ? (
        <View
          pointerEvents="none"
          testID={testID ? `${testID}-tip` : undefined}
          accessibilityLiveRegion="polite"
          onLayout={(e: LayoutChangeEvent) => {
            const { width: w, height: h } = e.nativeEvent.layout;
            if (!tipSize || Math.abs(tipSize.w - w) > 0.5 || Math.abs(tipSize.h - h) > 0.5) {
              setTipSize({ w, h });
            }
          }}
          style={[
            styles.tip,
            {
              left,
              top,
              maxWidth: Math.min(260, width),
              opacity: tipSize ? 1 : 0,
              backgroundColor: palette.surface,
              borderColor: palette.border,
            },
          ]}
        >
          {tip.lines
            .filter((l) => l)
            .map((line, i) => (
              <Text
                key={i}
                style={[
                  styles.tipLine,
                  { color: palette.text, fontWeight: i === 0 ? '600' : '400' },
                ]}
              >
                {line}
              </Text>
            ))}
        </View>
      ) : null}
    </View>
  );
}

const styles = StyleSheet.create({
  // A web-only style; react-native-web passes cursor through.
  crosshair: { cursor: 'crosshair' } as object,
  tip: {
    position: 'absolute',
    zIndex: 5,
    borderWidth: 1,
    borderRadius: 6,
    paddingHorizontal: 8,
    paddingVertical: 6,
    shadowColor: '#000',
    shadowOpacity: 0.12,
    shadowRadius: 8,
    shadowOffset: { width: 0, height: 2 },
    elevation: 3,
  },
  tipLine: { fontSize: 13, lineHeight: 18 },
});
