import { act, fireEvent, render, screen } from '@testing-library/react-native';
import * as DocumentPicker from 'expo-document-picker';
import { SafeAreaProvider } from 'react-native-safe-area-context';

import { ApiError, createApiClient } from '@/api/client';
import type { UploadRecord } from '@/api/types';
import { AuthProvider } from '@/auth/AuthProvider';
import { Session } from '@/auth/session';
import { memoryBackend, TokenStore } from '@/auth/tokenStore';
import { clearIncomingFile, setIncomingFile } from '@/lib/incomingFile';
import { sendUpload, type UploadResult } from '@/lib/upload';
import UploadScreen from '@/screens/UploadScreen';

jest.mock('expo-document-picker', () => ({ getDocumentAsync: jest.fn() }));
jest.mock('expo-linking', () => ({ openURL: jest.fn() }));
jest.mock('@/lib/upload', () => ({
  ...jest.requireActual('@/lib/upload'),
  sendUpload: jest.fn(),
  discardInboxCopy: jest.fn(async () => undefined),
}));

const pickMock = DocumentPicker.getDocumentAsync as jest.Mock;
const sendMock = sendUpload as jest.Mock;

// All made-up data.
const OLD_UPLOAD: UploadRecord = {
  uploaded_at: '2026-12-01T09:00',
  kind: 'clarity_csv',
  filename: 'clarity-example.csv',
  size_bytes: 2048,
  status: 'ok',
  summary: 'Read 10 readings and 1 events: 10 new readings, 1 new events.',
  error: '',
};

function page(uploads: UploadRecord[]) {
  return {
    uploads,
    kinds: {
      clarity_csv: 'Clarity CSV export',
      clarity_pdf: 'Clarity PDF report',
      labs_csv: 'Lab results CSV',
    },
    log_kinds: { unknown: 'Unknown' },
    max_mb: 100,
    latest_glucose_reading: '2026-12-01T08:55',
    last_clarity_upload: '2026-12-01T09:00',
  };
}

let history: UploadRecord[];
let fetchFn: jest.Mock;

async function renderUpload() {
  const session = new Session(new TokenStore(memoryBackend()), 'http://test.invalid');
  fetchFn = jest.fn(async (req: Request) => {
    const payload = req.url.includes('/api/v1/uploads')
      ? page(history)
      : { name: 'Sam Example', role: 'member', is_admin: false };
    return new Response(JSON.stringify(payload), {
      status: 200,
      headers: { 'Content-Type': 'application/json' },
    });
  });
  const api = createApiClient('http://test.invalid', session, fetchFn);
  await render(
    <SafeAreaProvider
      initialMetrics={{
        frame: { x: 0, y: 0, width: 390, height: 844 },
        insets: { top: 0, left: 0, right: 0, bottom: 0 },
      }}
    >
      <AuthProvider session={session} api={api}>
        <UploadScreen />
      </AuthProvider>
    </SafeAreaProvider>,
  );
  await screen.findByText(/clarity-example\.csv/);
}

function historyCalls() {
  return fetchFn.mock.calls.filter(([req]) => (req as Request).url.includes('/api/v1/uploads'))
    .length;
}

async function chooseFile(name = 'clarity-new.csv') {
  pickMock.mockResolvedValueOnce({
    canceled: false,
    assets: [{ uri: `file:///cache/${name}`, name, mimeType: 'text/csv', size: 1234 }],
  });
  await fireEvent.press(screen.getByText('Choose file'));
  await screen.findByText('Ready to upload');
}

/** A sendUpload that waits until the test finishes it, reporting progress on the way. */
function controlledSend() {
  let finish!: (result: UploadResult) => void;
  let fail!: (err: unknown) => void;
  let progress!: (fraction: number) => void;
  sendMock.mockImplementationOnce(
    ({ onProgress }: { onProgress: (f: number) => void }) =>
      new Promise<UploadResult>((resolve, reject) => {
        finish = resolve;
        fail = reject;
        progress = onProgress;
      }),
  );
  return {
    finish: (r: UploadResult) => act(async () => finish(r)),
    fail: (e: unknown) => act(async () => fail(e)),
    progress: (f: number) => act(async () => progress(f)),
  };
}

beforeEach(() => {
  history = [OLD_UPLOAD];
  pickMock.mockReset();
  sendMock.mockReset();
  clearIncomingFile();
});

describe('UploadScreen', () => {
  it('starts idle, with the Clarity steps, the lab note and the history', async () => {
    await renderUpload();
    expect(await screen.findByText('Choose file')).toBeTruthy();
    expect(screen.getByText(/In Dexcom Clarity on the web, choose Export/)).toBeTruthy();
    expect(screen.getByText(/open Reports, then Daily/)).toBeTruthy();
    expect(screen.getByText(/Upload the CSV first, then the PDF/)).toBeTruthy();
    expect(screen.getByText(/ask Claude with the healthsync connector/)).toBeTruthy();
    expect(screen.getByText('Using Claude with healthsync')).toBeTruthy();
    expect(await screen.findByText(/clarity-example\.csv/)).toBeTruthy();
    expect(screen.getByText('Imported')).toBeTruthy();
    expect(screen.queryByTestId('upload-progress')).toBeNull();
  });

  it('shows progress while uploading, then the result and the refreshed history', async () => {
    await renderUpload();
    await chooseFile();
    expect(screen.getByText('clarity-new.csv')).toBeTruthy();
    const send = controlledSend();

    await fireEvent.press(screen.getByTestId('upload-send'));
    expect(sendMock).toHaveBeenCalledWith(
      expect.objectContaining({
        kind: 'auto',
        file: expect.objectContaining({
          name: 'clarity-new.csv',
          uri: 'file:///cache/clarity-new.csv',
        }),
      }),
    );
    expect(screen.getByTestId('upload-progress')).toBeTruthy();
    await send.progress(0.4);
    expect(screen.getByText('Sending the file, 40%.')).toBeTruthy();
    await send.progress(1);
    expect(screen.getByText(/^Importing\./)).toBeTruthy();

    const before = historyCalls();
    history = [
      {
        ...OLD_UPLOAD,
        uploaded_at: '2026-12-06T10:00',
        filename: 'clarity-new.csv',
        summary: 'Read 20 readings and 2 events: 20 new readings, 2 new events.',
      },
      OLD_UPLOAD,
    ];
    await send.finish({
      ok: true,
      message: 'Read 20 readings and 2 events: 20 new readings, 2 new events.',
      upload: history[0] ?? null,
    });

    const result = await screen.findByTestId('upload-success');
    expect(result).toBeTruthy();
    expect(screen.getAllByText('Imported').length).toBeGreaterThan(0);
    expect(screen.queryByTestId('upload-progress')).toBeNull();
    // Back to idle, and the history was loaded again.
    expect(screen.getByText('Choose file')).toBeTruthy();
    expect(historyCalls()).toBeGreaterThan(before);
    expect(await screen.findAllByText(/clarity-new\.csv/)).toBeTruthy();
  });

  it('says so when the same file was imported before', async () => {
    await renderUpload();
    await chooseFile('clarity-example.csv');
    const send = controlledSend();
    await fireEvent.press(screen.getByTestId('upload-send'));
    await send.finish({
      ok: true,
      message: 'Same file as the Dec 01 upload. Re-imported, nothing new.',
      upload: null,
    });
    expect(await screen.findByTestId('upload-repeat')).toBeTruthy();
    expect(screen.getByText('Already imported')).toBeTruthy();
    expect(
      screen.getByText('Same file as the Dec 01 upload. Re-imported, nothing new.'),
    ).toBeTruthy();
  });

  it('shows a failed import and keeps the file to try again', async () => {
    await renderUpload();
    await chooseFile('notes.csv');
    const send = controlledSend();
    await fireEvent.press(screen.getByTestId('upload-send'));
    await send.finish({
      ok: false,
      message:
        'Could not tell what kind of file this is. Choose the type from the list and try again.',
      upload: null,
    });
    expect(await screen.findByTestId('upload-failure')).toBeTruthy();
    expect(screen.getByText('Failed')).toBeTruthy();
    expect(screen.getByText(/Could not tell what kind of file this is/)).toBeTruthy();
    // The file is still chosen, with the types to pick from.
    expect(screen.getByText('Ready to upload')).toBeTruthy();
    expect(screen.getAllByText('notes.csv').length).toBe(2);
    await fireEvent.press(screen.getByText('Lab results CSV'));
    const again = controlledSend();
    await fireEvent.press(screen.getByTestId('upload-send'));
    expect(sendMock).toHaveBeenLastCalledWith(expect.objectContaining({ kind: 'labs_csv' }));
    await again.finish({ ok: true, message: 'Read 3 lab results: 3 new.', upload: null });
    expect(await screen.findByTestId('upload-success')).toBeTruthy();
  });

  it('shows a refusal from the server, such as a file that is too large', async () => {
    await renderUpload();
    await chooseFile();
    const send = controlledSend();
    await fireEvent.press(screen.getByTestId('upload-send'));
    await send.fail(
      new ApiError('File is larger than the 100 MB limit. Nothing was imported.', 413, 'too_large'),
    );
    expect(await screen.findByTestId('upload-failure')).toBeTruthy();
    expect(
      screen.getByText('File is larger than the 100 MB limit. Nothing was imported.'),
    ).toBeTruthy();
  });

  it('does nothing when the picker is cancelled', async () => {
    await renderUpload();
    pickMock.mockResolvedValueOnce({ canceled: true, assets: null });
    await fireEvent.press(screen.getByText('Choose file'));
    expect(screen.getByText('Choose file')).toBeTruthy();
    expect(screen.queryByText('Ready to upload')).toBeNull();
  });

  it('waits for confirmation before uploading a file sent from another app', async () => {
    setIncomingFile({
      uri: 'file:///app/Documents/Inbox/clarity-shared.csv',
      name: 'clarity-shared.csv',
    });
    await renderUpload();
    expect(await screen.findByText('A file from another app')).toBeTruthy();
    expect(screen.getByText('clarity-shared.csv')).toBeTruthy();
    expect(sendMock).not.toHaveBeenCalled();

    const send = controlledSend();
    await fireEvent.press(screen.getByTestId('upload-send'));
    expect(sendMock).toHaveBeenCalledWith(
      expect.objectContaining({
        file: expect.objectContaining({ uri: 'file:///app/Documents/Inbox/clarity-shared.csv' }),
      }),
    );
    await send.finish({ ok: true, message: 'Read 5 readings and 0 events.', upload: null });
    expect(await screen.findByTestId('upload-success')).toBeTruthy();
    expect(screen.queryByText('A file from another app')).toBeNull();
  });

  it('lets the person put a file from another app aside', async () => {
    setIncomingFile({ uri: 'content://example.provider/doc/42', name: 'Shared file' });
    await renderUpload();
    expect(await screen.findByText('A file from another app')).toBeTruthy();
    await fireEvent.press(screen.getByText('Cancel'));
    expect(screen.queryByText('A file from another app')).toBeNull();
    expect(screen.getByText('Choose file')).toBeTruthy();
    expect(sendMock).not.toHaveBeenCalled();
  });
});
