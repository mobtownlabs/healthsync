import { ImageManipulator } from 'expo-image-manipulator';
import * as ImagePicker from 'expo-image-picker';

import { errorMessage } from '@/api/useApi';
import { cameraAccess, pickPhoto, shrinkPhoto } from '@/lib/mealPhoto';

const mockDeleted: string[] = [];
jest.mock('expo-file-system', () => ({
  Paths: { cache: { uri: 'file:///app/cache/' } },
  File: class {
    exists = true;
    delete: () => void;
    constructor(address: string) {
      this.delete = () => mockDeleted.push(address);
    }
  },
}));
jest.mock('expo-image-picker', () => ({
  launchCameraAsync: jest.fn(),
  launchImageLibraryAsync: jest.fn(),
  getCameraPermissionsAsync: jest.fn(),
}));
jest.mock('expo-image-manipulator', () => ({
  SaveFormat: { JPEG: 'jpeg' },
  ImageManipulator: { manipulate: jest.fn() },
}));

const saveAsync = jest.fn();
beforeEach(() => {
  mockDeleted.length = 0;
  saveAsync.mockResolvedValue({ uri: 'file:///app/cache/small.jpg', base64: 'QUJD' });
  jest.mocked(ImageManipulator.manipulate).mockReturnValue({
    renderAsync: async () => ({ saveAsync, release: jest.fn() }),
    release: jest.fn(),
  } as never);
});

it('draws the photo again as a smaller JPEG, then deletes both copies', async () => {
  expect(await shrinkPhoto('file:///app/cache/photo.heic')).toBe('QUJD');
  expect(ImageManipulator.manipulate).toHaveBeenCalledWith('file:///app/cache/photo.heic', {
    maxWidth: 1568,
    maxHeight: 1568,
  });
  expect(saveAsync).toHaveBeenCalledWith(expect.objectContaining({ base64: true, format: 'jpeg' }));
  expect(mockDeleted).toEqual(['file:///app/cache/photo.heic', 'file:///app/cache/small.jpg']);
});

it('never deletes a photo outside the app’s cache, and says when one cannot be opened', async () => {
  saveAsync.mockRejectedValue(new Error('native detail'));
  const err = await shrinkPhoto('content://gallery/1').catch((e: unknown) => e);
  expect(errorMessage(err)).toMatch(/photo could not be opened/);
  expect(mockDeleted).toEqual([]);
});

it('says when the camera cannot be opened', async () => {
  jest.mocked(ImagePicker.launchCameraAsync).mockRejectedValue(new Error('no camera app'));
  expect(errorMessage(await pickPhoto('camera').catch((e: unknown) => e))).toMatch(/camera could/);
});

it('opens the right picker and asks for no metadata', async () => {
  jest.mocked(ImagePicker.launchCameraAsync).mockResolvedValue({
    canceled: false,
    assets: [{ uri: 'file:///app/cache/a.jpg', width: 1, height: 1 }],
  });
  jest
    .mocked(ImagePicker.launchImageLibraryAsync)
    .mockResolvedValue({ canceled: true, assets: null });
  expect(await pickPhoto('camera')).toBe('file:///app/cache/a.jpg');
  expect(await pickPhoto('library')).toBeNull();
  expect(ImagePicker.launchCameraAsync).toHaveBeenCalledWith({
    mediaTypes: ['images'],
    exif: false,
    base64: false,
  });
});

it.each([
  [{ granted: true, canAskAgain: true }, 'granted'],
  [{ granted: false, canAskAgain: true }, 'askable'],
  [{ granted: false, canAskAgain: false }, 'blocked'],
])('reads the camera permission %j as %s', async (res, expected) => {
  jest.mocked(ImagePicker.getCameraPermissionsAsync).mockResolvedValue(res as never);
  expect(await cameraAccess()).toBe(expected);
});
