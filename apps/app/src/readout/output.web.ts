export const canSharePdf = false;

/** Print only the readout, not the app around it, from a hidden frame. */
export function printReadout(html: string): Promise<void> {
  return new Promise((resolve, reject) => {
    const frame = document.createElement('iframe');
    frame.title = 'Readout to print';
    frame.setAttribute('aria-hidden', 'true');
    frame.style.cssText = 'position:fixed;right:0;bottom:0;width:0;height:0;border:0';
    frame.onload = () => {
      const win = frame.contentWindow;
      if (!win) {
        frame.remove();
        reject(new Error('The browser did not open the print dialog.'));
        return;
      }
      // Some browsers return from print() before the dialog closes, so wait for afterprint.
      win.addEventListener('afterprint', () => setTimeout(() => frame.remove(), 0));
      win.focus();
      win.print();
      resolve();
    };
    frame.srcdoc = html;
    document.body.appendChild(frame);
  });
}

export async function shareReadout(_html: string): Promise<void> {
  throw new Error('Choose Save as PDF in the print dialog.');
}
