import { File, Paths } from 'expo-file-system';
import * as Print from 'expo-print';
import * as Sharing from 'expo-sharing';

/** Phones can share the readout as a PDF. A browser saves one from its print dialog instead. */
export const canSharePdf = true;

/** Open the phone's print dialog. Closing it without printing is not an error. */
export async function printReadout(html: string): Promise<void> {
  try {
    await Print.printAsync({ html });
  } catch (err) {
    if (/did not complete|cancel/i.test(err instanceof Error ? err.message : '')) return;
    throw err;
  }
}

/**
 * Make a PDF on the phone and open the share sheet. Only the person's own choice there sends it
 * anywhere. The file has one fixed name in the cache, so each readout replaces the last one.
 */
export async function shareReadout(html: string): Promise<void> {
  if (!(await Sharing.isAvailableAsync())) throw new Error('This phone cannot share files.');
  const { uri } = await Print.printToFileAsync({ html });
  const dest = new File(Paths.cache, 'healthsync-readout.pdf');
  if (dest.exists) dest.delete();
  const made = new File(uri);
  await made.copy(dest);
  made.delete();
  await Sharing.shareAsync(dest.uri, {
    mimeType: 'application/pdf',
    UTI: 'com.adobe.pdf',
    dialogTitle: 'Share your readout',
  });
}
