import { File, Paths } from 'expo-file-system';
import { ImageManipulator, SaveFormat } from 'expo-image-manipulator';
import * as ImagePicker from 'expo-image-picker';
import { Platform } from 'react-native';

import { ApiError } from '@/api/client';
import { persistentBackend } from '@/auth/backend';

export type PhotoSource = 'camera' | 'library';

/** The longest side sent, the same as the server uses (src/healthsync/meal_photo.py). */
const MAX_EDGE = 1568;

/** An error whose sentence is shown as it is (any other kind reads as a lost connection). */
const problem = (message: string) => new ApiError(message, 0, 'photo');

/** Whether the camera can be used now, may be asked for, or was refused for good. */
export type CameraAccess = 'granted' | 'askable' | 'blocked';

function access(res: ImagePicker.PermissionResponse): CameraAccess {
  return res.granted ? 'granted' : res.canAskAgain ? 'askable' : 'blocked';
}

export async function cameraAccess(): Promise<CameraAccess> {
  return access(await ImagePicker.getCameraPermissionsAsync());
}

export async function requestCamera(): Promise<CameraAccess> {
  return access(await ImagePicker.requestCameraPermissionsAsync());
}

/** The address of a photo just taken or chosen, or null when the person went back. */
export async function pickPhoto(source: PhotoSource): Promise<string | null> {
  const open =
    source === 'camera' ? ImagePicker.launchCameraAsync : ImagePicker.launchImageLibraryAsync;
  const res = await open({ mediaTypes: ['images'], exif: false, base64: false }).catch(() => {
    throw problem(
      source === 'camera'
        ? 'The camera could not be opened. Choose a photo instead, or type the meal.'
        : 'This photo could not be opened. Try another one, or type the meal.',
    );
  });
  return res.canceled ? null : (res.assets[0]?.uri ?? null);
}

/**
 * The photo as a smaller JPEG in base64. It is drawn again, so its location and other metadata stay
 * on the device. The copies the picker and this step made are deleted.
 */
export async function shrinkPhoto(uri: string): Promise<string> {
  const made = [uri];
  try {
    const context = ImageManipulator.manipulate(uri, { maxWidth: MAX_EDGE, maxHeight: MAX_EDGE });
    const image = await context.renderAsync();
    const saved = await image.saveAsync({ base64: true, compress: 0.8, format: SaveFormat.JPEG });
    made.push(saved.uri);
    context.release();
    image.release();
    if (!saved.base64) throw new Error('no picture');
    return saved.base64;
  } catch {
    throw problem('This photo could not be opened. Try another one, or type the meal.');
  } finally {
    made.forEach(discard);
  }
}

/** Delete a temporary copy. A photo outside the app's own cache is never touched. */
function discard(uri: string): void {
  try {
    if (Platform.OS === 'web') {
      URL.revokeObjectURL(uri);
    } else if (uri.startsWith(Paths.cache.uri)) {
      const copy = new File(uri);
      if (copy.exists) copy.delete();
    }
  } catch {
    // The system clears the cache in time.
  }
}

/** Remembers on this device that a person has read where their photos go. */
const noticeKey = (userId: number) => `healthsync.mealPhotoNotice.${userId}`;

export async function hasSeenPhotoNotice(userId: number): Promise<boolean> {
  try {
    return (await persistentBackend().getItem(noticeKey(userId))) === '1';
  } catch {
    return false;
  }
}

export async function markPhotoNoticeSeen(userId: number): Promise<void> {
  try {
    await persistentBackend().setItem(noticeKey(userId), '1');
  } catch {
    // It is shown again next time.
  }
}
