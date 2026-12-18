import { File, Paths } from 'expo-file-system';
import * as Print from 'expo-print';
import * as Sharing from 'expo-sharing';
import { Platform } from 'react-native';

/** Phones can share the readout as a PDF. A browser saves one from its print dialog instead. */
export const canSharePdf = true;

/** A PDF takes about a second. */
const PDF_WAIT_MS = 12_000;
const PDF_TRIES = 3;

/**
 * Make a PDF and return where it is. expo-print (58) draws it in a hidden web page that nothing
 * holds on to, so Android's memory clean-up can remove the page part way, and then the call never
 * answers. Each try therefore has a time limit, and a stalled one is started again.
 */
async function makePdf(html: string): Promise<string> {
  for (let tries = 0; tries < PDF_TRIES; tries += 1) {
    let timer: ReturnType<typeof setTimeout> | undefined;
    const stalled = new Promise<null>((resolve) => {
      timer = setTimeout(() => resolve(null), PDF_WAIT_MS);
    });
    try {
      const made = await Promise.race([Print.printToFileAsync({ html }), stalled]);
      if (made) return made.uri;
    } finally {
      clearTimeout(timer);
    }
  }
  throw new Error('The PDF could not be made.');
}

/** Open the phone's print dialog. Closing it without printing is not an error. */
export async function printReadout(html: string): Promise<void> {
  try {
    await Print.printAsync(Platform.OS === 'android' ? { uri: await makePdf(html) } : { html });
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
  const uri = await makePdf(html);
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
