import { useEffect, useRef, useState, type ComponentRef } from 'react';
import { Platform, View } from 'react-native';
import {
  usePanGesture,
  usePinchGesture,
  useSimultaneousGestures,
} from 'react-native-gesture-handler';

import { panWindow, zoomWindow, type Win } from './window';

/** A finger still this long before sliding reads values instead of panning. */
export const HOLD_MS = 300;

/**
 * Pinch zooms around the fingers, a sideways drag pans, both on the JS thread. A vertical swipe
 * fails the pan, so the page still scrolls. On the web the mouse wheel zooms.
 *
 * The pan leaves the chart's own press responder running (`cancelsJSResponder: false`), so a finger
 * held still for `HOLD_MS` and then slid moves the crosshair and the window stays put. A quick drag
 * pans, and `panning` tells the panels to hide the crosshair meanwhile.
 */
export function useTimeGestures(
  win: Win,
  now: number,
  left: number,
  plotW: number,
  onWindowChange: (w: Win) => void,
) {
  const current = useRef(win);
  const latest = useRef({ now, left, plotW, onWindowChange });
  useEffect(() => {
    current.current = win;
    latest.current = { now, left, plotW, onWindowChange };
  });
  const view = useRef<ComponentRef<typeof View>>(null);
  const [panning, setPanning] = useState(false);

  const move = (next: Win) => {
    current.current = next;
    latest.current.onWindowChange(next);
  };
  const timeAt = (x: number) => {
    const w = current.current;
    const { left: l, plotW: p } = latest.current;
    return w.start + ((x - l) / p) * (w.end - w.start);
  };

  // Each update moves the window by what changed since the last one, so pinch and pan compose.
  const last = useRef({ scale: 1, x: 0 });
  /** When the finger went down, and whether this drag pans (decided when it starts to move). */
  const touch = useRef<{ at: number; pans: boolean | null }>({ at: 0, pans: null });
  const pinch = usePinchGesture({
    runOnJS: true,
    testID: 'timeline-pinch',
    onBegin: () => {
      last.current.scale = 1;
    },
    onUpdate: (e) => {
      const change = e.scale / last.current.scale;
      last.current.scale = e.scale;
      if (change > 0 && Number.isFinite(change)) {
        move(zoomWindow(current.current, 1 / change, timeAt(e.focalX), latest.current.now));
      }
    },
  });
  const pan = usePanGesture({
    runOnJS: true,
    testID: 'timeline-pan',
    activeOffsetX: [-10, 10],
    failOffsetY: [-12, 12],
    cancelsJSResponder: false,
    onBegin: () => {
      last.current.x = 0;
      touch.current = { at: Date.now(), pans: null };
    },
    onUpdate: (e) => {
      if (touch.current.pans === null) {
        touch.current.pans = Date.now() - touch.current.at < HOLD_MS;
        if (touch.current.pans) setPanning(true);
      }
      if (!touch.current.pans) return;
      const dx = e.translationX - last.current.x;
      last.current.x = e.translationX;
      const w = current.current;
      move(panWindow(w, (-dx / latest.current.plotW) * (w.end - w.start), latest.current.now));
    },
    onFinalize: () => {
      touch.current.pans = null;
      setPanning(false);
    },
  });
  const gesture = useSimultaneousGestures(pinch, pan);

  useEffect(() => {
    if (Platform.OS !== 'web') return;
    const node = view.current as unknown as HTMLElement | null;
    if (!node?.addEventListener) return;
    const onWheel = (e: WheelEvent) => {
      e.preventDefault();
      const x = e.clientX - node.getBoundingClientRect().left;
      move(zoomWindow(current.current, Math.exp(e.deltaY * 0.0015), timeAt(x), latest.current.now));
    };
    node.addEventListener('wheel', onWheel, { passive: false });
    return () => node.removeEventListener('wheel', onWheel);
    // The handler reads everything through refs.
  }, []);

  return { gesture, view, panning };
}
