import { useEffect, useRef, useState } from 'react';
import { StyleSheet, View } from 'react-native';

import { AppText } from '@/components/ui';
import { radius, space, useTheme } from '@/theme';

function carriesFiles(e: DragEvent): boolean {
  return Array.from(e.dataTransfer?.types ?? []).includes('Files');
}

/** The file buttons, in an area that also takes a CSV or PDF dragged from the desktop. */
export function DropZone({
  children,
  onFile,
  disabled,
}: {
  children: React.ReactNode;
  onFile: (file: File) => void;
  disabled?: boolean;
}) {
  const theme = useTheme();
  const ref = useRef<React.ComponentRef<typeof View>>(null);
  const [over, setOver] = useState(false);
  const latest = useRef({ onFile, disabled });

  useEffect(() => {
    latest.current = { onFile, disabled };
  });

  useEffect(() => {
    // On the web a View is a div, so the browser's drag events can be listened to directly.
    const node = ref.current as unknown as HTMLElement | null;
    if (!node?.addEventListener) return;
    const hover = (e: DragEvent) => {
      if (!carriesFiles(e) || latest.current.disabled) return;
      e.preventDefault();
      if (e.dataTransfer) e.dataTransfer.dropEffect = 'copy';
      setOver(true);
    };
    const leave = (e: DragEvent) => {
      if (!node.contains(e.relatedTarget as Node | null)) setOver(false);
    };
    const drop = (e: DragEvent) => {
      if (!carriesFiles(e)) return;
      e.preventDefault();
      setOver(false);
      const file = e.dataTransfer?.files?.[0];
      if (file && !latest.current.disabled) latest.current.onFile(file);
    };
    node.addEventListener('dragenter', hover);
    node.addEventListener('dragover', hover);
    node.addEventListener('dragleave', leave);
    node.addEventListener('drop', drop);
    return () => {
      node.removeEventListener('dragenter', hover);
      node.removeEventListener('dragover', hover);
      node.removeEventListener('dragleave', leave);
      node.removeEventListener('drop', drop);
    };
  }, []);

  return (
    <View
      ref={ref}
      style={[
        styles.zone,
        {
          borderColor: over ? theme.series : theme.inputBorder,
          backgroundColor: over ? theme.seriesBand : 'transparent',
        },
      ]}
    >
      {children}
      <AppText variant="small" tone="secondary" style={styles.hint}>
        {over ? 'Drop the file to choose it.' : 'Or drag a CSV or PDF here.'}
      </AppText>
    </View>
  );
}

const styles = StyleSheet.create({
  zone: {
    gap: space.sm,
    borderWidth: 2,
    borderStyle: 'dashed',
    borderRadius: radius.md,
    padding: space.xl,
  },
  hint: { textAlign: 'center' },
});
