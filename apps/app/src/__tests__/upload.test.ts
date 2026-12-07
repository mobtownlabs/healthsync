import { ApiError } from '@/api/client';
import { isRepeatMessage, sendUpload } from '@/lib/upload';

type Reply = { status: number; body: unknown };

/** A stand-in for XMLHttpRequest that answers each request with the next reply. */
function fakeXhr(replies: Reply[]) {
  const sent: { headers: Record<string, string>; body: unknown }[] = [];
  class FakeXhr {
    status = 0;
    responseText = '';
    upload: { onprogress: ((e: ProgressEvent) => void) | null } = { onprogress: null };
    onload: (() => void) | null = null;
    onerror: (() => void) | null = null;
    ontimeout: (() => void) | null = null;
    private headers: Record<string, string> = {};
    open() {}
    setRequestHeader(name: string, value: string) {
      this.headers[name] = value;
    }
    send(body: unknown) {
      sent.push({ headers: this.headers, body });
      const reply = replies.shift();
      if (!reply) {
        this.onerror?.();
        return;
      }
      this.upload.onprogress?.({ lengthComputable: true, loaded: 5, total: 10 } as ProgressEvent);
      this.upload.onprogress?.({ lengthComputable: true, loaded: 10, total: 10 } as ProgressEvent);
      this.status = reply.status;
      this.responseText = JSON.stringify(reply.body);
      this.onload?.();
    }
  }
  (globalThis as { XMLHttpRequest: unknown }).XMLHttpRequest = FakeXhr;
  return sent;
}

function session(token = 'old') {
  let current = token;
  return {
    accessToken: jest.fn(async () => current),
    refresh: jest.fn(async () => {
      current = 'new';
      return 'refreshed' as const;
    }),
    expire: jest.fn(async () => undefined),
  };
}

const FILE = { uri: 'file:///cache/example.csv', name: 'example.csv', mimeType: 'text/csv' };
const realXhr = globalThis.XMLHttpRequest;
afterEach(() => {
  globalThis.XMLHttpRequest = realXhr;
});

describe('sendUpload', () => {
  it('sends the file with the token and reports progress', async () => {
    const sent = fakeXhr([
      { status: 200, body: { ok: true, message: 'Read 3 lab results: 3 new.', upload: null } },
    ]);
    const progress: number[] = [];
    const result = await sendUpload({
      baseUrl: 'http://test.invalid',
      session: session(),
      file: FILE,
      kind: 'labs_csv',
      onProgress: (f) => progress.push(f),
    });
    expect(result.ok).toBe(true);
    expect(progress).toEqual([0.5, 1]);
    expect(sent[0]?.headers.Authorization).toBe('Bearer old');
    expect(sent[0]?.body).toBeInstanceOf(FormData);
  });

  it('refreshes once on 401 and retries with the new token', async () => {
    const s = session();
    const sent = fakeXhr([
      { status: 401, body: { error: { code: 'unauthorized', message: 'Expired.' } } },
      { status: 200, body: { ok: false, message: 'Unknown upload type.', upload: null } },
    ]);
    const result = await sendUpload({ baseUrl: 'http://test.invalid', session: s, file: FILE });
    expect(s.refresh).toHaveBeenCalledTimes(1);
    expect(sent[1]?.headers.Authorization).toBe('Bearer new');
    expect(result).toEqual({ ok: false, message: 'Unknown upload type.', upload: null });
  });

  it('turns a refusal into an ApiError with the server message', async () => {
    fakeXhr([
      {
        status: 413,
        body: { error: { code: 'too_large', message: 'File is larger than the 100 MB limit.' } },
      },
    ]);
    await expect(
      sendUpload({ baseUrl: 'http://test.invalid', session: session(), file: FILE }),
    ).rejects.toEqual(new ApiError('File is larger than the 100 MB limit.', 413, 'too_large'));
  });

  it('reports a network failure as offline', async () => {
    fakeXhr([]);
    await expect(
      sendUpload({ baseUrl: 'http://test.invalid', session: session(), file: FILE }),
    ).rejects.toMatchObject({ code: 'offline' });
  });
});

describe('isRepeatMessage', () => {
  it('spots the server notice for a file uploaded before', () => {
    expect(isRepeatMessage('Same file as the Dec 01 upload. Re-imported, nothing new.')).toBe(true);
    expect(isRepeatMessage('Read 3 lab results: 3 new.')).toBe(false);
    expect(isRepeatMessage(null)).toBe(false);
  });
});
