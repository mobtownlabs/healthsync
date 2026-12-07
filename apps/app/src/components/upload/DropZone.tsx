import { Card } from '@/components/ui';

/**
 * The card the file button sits in. On phones it is a plain card; the web build (DropZone.web.tsx)
 * also takes a file dropped onto it.
 */
export function DropZone({
  children,
}: {
  children: React.ReactNode;
  onFile: (file: File) => void;
  disabled?: boolean;
}) {
  return <Card>{children}</Card>;
}
