import * as Print from 'expo-print';
import * as Sharing from 'expo-sharing';
import { Platform } from 'react-native';

import { printReadout, shareReadout } from '@/readout/output';

jest.mock('expo-print', () => ({
  printAsync: jest.fn(async () => undefined),
  printToFileAsync: jest.fn(async () => ({ uri: 'file:///cache/made.pdf' })),
}));
jest.mock('expo-sharing', () => ({
  isAvailableAsync: jest.fn(async () => true),
  shareAsync: jest.fn(async () => undefined),
}));
jest.mock('expo-file-system', () => ({
  Paths: { cache: 'file:///cache' },
  File: class {
    uri: string;
    exists = false;
    constructor(...parts: string[]) {
      this.uri = parts.join('/');
    }
    delete() {}
    async copy() {}
  },
}));

const make = jest.mocked(Print.printToFileAsync);
/** What Android does when it throws away the hidden page that makes the PDF: no answer, ever. */
const stall = () => new Promise<never>(() => undefined);
const os = Platform.OS;

beforeEach(() => {
  jest.useFakeTimers();
  jest.clearAllMocks();
});
afterEach(() => {
  jest.useRealTimers();
  Platform.OS = os;
});

it('makes the PDF again when the first try never answers', async () => {
  make.mockImplementationOnce(stall);
  const shared = shareReadout('<p>x</p>');
  await jest.advanceTimersByTimeAsync(15_000);
  await shared;
  expect(make).toHaveBeenCalledTimes(2);
  expect(Sharing.shareAsync).toHaveBeenCalledTimes(1);
});

it('gives up with an error after three tries, so the screen does not wait forever', async () => {
  make.mockImplementationOnce(stall).mockImplementationOnce(stall).mockImplementationOnce(stall);
  const failed = expect(shareReadout('<p>x</p>')).rejects.toThrow('could not be made');
  await jest.advanceTimersByTimeAsync(60_000);
  await failed;
  expect(make).toHaveBeenCalledTimes(3);
  expect(Sharing.shareAsync).not.toHaveBeenCalled();
});

it('does not hide a real error or try it again', async () => {
  make.mockRejectedValueOnce(new Error('No space left'));
  await expect(shareReadout('<p>x</p>')).rejects.toThrow('No space left');
  expect(make).toHaveBeenCalledTimes(1);
});

it('prints a finished PDF on Android, where printing a page can stall the same way', async () => {
  Platform.OS = 'android';
  make.mockImplementationOnce(stall);
  const printed = printReadout('<p>x</p>');
  await jest.advanceTimersByTimeAsync(15_000);
  await printed;
  expect(Print.printAsync).toHaveBeenCalledWith({ uri: 'file:///cache/made.pdf' });
});
