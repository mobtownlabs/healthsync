import { useEffect, useRef, type ComponentRef } from 'react';
import { Platform, View } from 'react-native';
import {
  usePanGesture,
  usePinchGesture,
  useSimultaneousGestures,
} from 'react-native-gesture-handler';

import { panWindow, zoomWindow, type Win } from './window';

/**
 * Pinch zooms around the fingers, a sideways drag pans, both on the JS thread. A vertical swipe
 * fails the pan, so the page still scrolls. On the web the mouse wheel zooms.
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
    onBegin: () => {
      last.current.x = 0;
    },
    onUpdate: (e) => {
      const dx = e.translationX - last.current.x;
      last.current.x = e.translationX;
      const w = current.current;
      move(panWindow(w, (-dx / latest.current.plotW) * (w.end - w.start), latest.current.now));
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

  return { gesture, view };
}
