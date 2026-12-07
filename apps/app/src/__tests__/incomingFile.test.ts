import { redirectSystemPath } from '@/app/+native-intent';
import {
  clearIncomingFile,
  fileFromUrl,
  getIncomingFile,
  nameFromUri,
  routeSystemPath,
} from '@/lib/incomingFile';

beforeEach(() => clearIncomingFile());

describe('incoming files', () => {
  it('sends a file opened from another app on iOS to the Upload screen to confirm', () => {
    const url =
      'file:///var/mobile/Containers/Data/Application/X/Documents/Inbox/clarity-export.csv';
    expect(redirectSystemPath({ path: url, initial: true })).toBe('/upload');
    expect(getIncomingFile()).toEqual({ uri: url, name: 'clarity-export.csv' });
  });

  it('handles Android content addresses, also when the app is already open', () => {
    const url =
      'content://com.android.providers.downloads.documents/document/primary%3ADownload%2Fdaily-report.pdf';
    expect(redirectSystemPath({ path: url, initial: false })).toBe('/upload');
    expect(getIncomingFile()?.name).toBe('daily-report.pdf');
  });

  it('leaves sign-in, Oura and other links alone', () => {
    for (const url of [
      'healthsync://auth/callback?code=abc&state=xyz',
      'healthsync://oura/callback?code=abc&state=xyz',
      'healthsync://upload',
      'https://example.com/upload',
      '/charts',
    ]) {
      expect(routeSystemPath(url)).toBe(url);
    }
    expect(getIncomingFile()).toBeNull();
  });

  it('only treats file and content addresses as files', () => {
    expect(fileFromUrl(null)).toBeNull();
    expect(fileFromUrl('healthsync://auth/callback')).toBeNull();
    expect(fileFromUrl('FILE:///tmp/a.csv')?.name).toBe('a.csv');
  });

  it('makes a readable name, or a stand-in when the address has none', () => {
    expect(nameFromUri('file:///tmp/My%20Export.csv')).toBe('My Export.csv');
    expect(nameFromUri('content://media/external/file/')).toBe('Shared file');
    expect(nameFromUri('content://provider/doc/42?x=1')).toBe('42');
  });
});
