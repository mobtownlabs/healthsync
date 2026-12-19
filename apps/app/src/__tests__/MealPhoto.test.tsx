import { act, fireEvent, render, screen } from '@testing-library/react-native';
import { Platform } from 'react-native';

import { createApiClient } from '@/api/client';
import { AuthProvider } from '@/auth/AuthProvider';
import { Session } from '@/auth/session';
import { memoryBackend, TokenStore } from '@/auth/tokenStore';
import { MealForm } from '@/components/meals/MealForm';
import { CAMERA_NOTICE, PHOTO_NOTICE } from '@/components/meals/MealPhoto';
import * as photos from '@/lib/mealPhoto';

const mockSeen = new Set<number>();
jest.mock('@/lib/mealPhoto', () => ({
  cameraAccess: jest.fn(),
  requestCamera: jest.fn(),
  pickPhoto: jest.fn(),
  shrinkPhoto: jest.fn(async () => 'QUJD'),
  hasSeenPhotoNotice: jest.fn(async (id: number) => mockSeen.has(id)),
  markPhotoNoticeSeen: jest.fn(async (id: number) => void mockSeen.add(id)),
}));

const SUGGESTED = { description: 'Two eggs and toast', note: 'Is there butter on the toast?' };
type Reply = { status: number; body: unknown };

/** The form, signed in as user 7. `answer` settles the describe request when the test says so. */
async function renderForm() {
  const sent: { image: string }[] = [];
  const signals: AbortSignal[] = [];
  const onSaveAll = jest.fn(async () => undefined);
  const estimate = jest.fn(async () => []);
  let answer: (reply: Reply) => void = () => undefined;
  const json = ({ status, body }: Reply) =>
    new Response(JSON.stringify(body), {
      status,
      headers: { 'Content-Type': 'application/json' },
    });
  const fetchFn = jest.fn(async (req: Request) => {
    if (req.url.endsWith('/api/v1/me')) return json({ status: 200, body: { id: 7 } });
    sent.push(JSON.parse(await req.clone().text()));
    signals.push(req.signal);
    return new Promise<Response>((resolve) => {
      answer = (reply) => resolve(json(reply));
    });
  });
  const store = new TokenStore(memoryBackend());
  await store.save({ accessToken: 'a', refreshToken: null, expiresAt: null });
  const session = new Session(store, 'http://test.invalid');
  const view = await render(
    <AuthProvider session={session} api={createApiClient('http://test.invalid', session, fetchFn)}>
      <MealForm photo onSaveAll={onSaveAll} estimate={estimate} onCancel={jest.fn()} />
    </AuthProvider>,
  );
  await act(async () => undefined);
  return {
    sent,
    signals,
    onSaveAll,
    estimate,
    unmount: view.unmount,
    answer: (reply: Reply) => act(async () => answer(reply)),
  };
}

const description = () => screen.getByLabelText('What you ate');
const choose = () => fireEvent.press(screen.getByText('Choose a photo'));

beforeEach(() => {
  jest.clearAllMocks();
  mockSeen.clear();
  jest.mocked(photos.pickPhoto).mockResolvedValue('file:///cache/a.jpg');
  jest.mocked(photos.cameraAccess).mockResolvedValue('granted');
});

it('says where the photo goes before the first one, and only once', async () => {
  const form = await renderForm();
  await choose();
  expect(await screen.findByText(PHOTO_NOTICE)).toBeTruthy();
  expect(screen.queryByText(CAMERA_NOTICE)).toBeNull();
  expect(photos.pickPhoto).not.toHaveBeenCalled();
  await fireEvent.press(screen.getByText('Not now'));
  expect(form.sent).toEqual([]);
  expect(mockSeen.size).toBe(0);

  await choose();
  await fireEvent.press(await screen.findByText('Continue'));
  expect(await screen.findByText(/Claude is describing the photo/)).toBeTruthy();
  expect(form.sent).toEqual([{ image: 'QUJD' }]);
  await form.answer({ status: 200, body: SUGGESTED });
  expect([...mockSeen]).toEqual([7]);

  await choose();
  expect(await screen.findByText(/Claude is describing the photo/)).toBeTruthy();
  expect(screen.queryByText(PHOTO_NOTICE)).toBeNull();
});

it('fills an empty description, and saves only when the person does', async () => {
  mockSeen.add(7);
  const form = await renderForm();
  await choose();
  await screen.findByText(/Claude is describing/);
  await form.answer({ status: 200, body: SUGGESTED });
  expect(description().props.value).toBe('Two eggs and toast');
  expect(screen.getByText(/Check it and change.*butter on the toast/)).toBeTruthy();
  expect(form.estimate).not.toHaveBeenCalled();
  await fireEvent.changeText(description(), 'Two eggs and rye toast');
  await fireEvent.press(screen.getByText('Read meal'));
  expect(await screen.findByText('Step 2 of 2: check and save')).toBeTruthy();
  expect(form.estimate).toHaveBeenCalledWith([{ description: 'Two eggs and rye toast' }]);
  expect(form.onSaveAll).not.toHaveBeenCalled();
});

it('keeps what was typed while the photo was being described', async () => {
  mockSeen.add(7);
  const form = await renderForm();
  await choose();
  await screen.findByText(/Claude is describing/);
  await fireEvent.changeText(description(), 'Eggs');
  await form.answer({ status: 200, body: SUGGESTED });
  expect(description().props.value).toBe('Eggs');
  expect(screen.getByText('Two eggs and toast')).toBeTruthy();
  await fireEvent.press(screen.getByText('Use this description'));
  expect(description().props.value).toBe('Two eggs and toast');
});

it('shows why a description failed and keeps the form', async () => {
  mockSeen.add(7);
  const form = await renderForm();
  await fireEvent.changeText(description(), 'Soup');
  await choose();
  await screen.findByText(/Claude is describing/);
  const message = 'No food could be seen in this photo.';
  await form.answer({ status: 400, body: { error: { code: 'no_food', message } } });
  expect(screen.getByText(message)).toBeTruthy();
  expect(description().props.value).toBe('Soup');
  expect(screen.getByText('Choose a photo')).toBeTruthy();
});

it('can be stopped, and drops an answer that comes later', async () => {
  mockSeen.add(7);
  const form = await renderForm();
  await choose();
  await screen.findByText(/Claude is describing/);
  await fireEvent.press(screen.getByText('Stop'));
  expect(form.signals[0]!.aborted).toBe(true);
  await form.answer({ status: 200, body: SUGGESTED });
  expect(description().props.value).toBe('');
  expect(screen.queryByText(/could not reach/i)).toBeNull();
});

it('stops the request when the form closes', async () => {
  mockSeen.add(7);
  const form = await renderForm();
  await choose();
  await screen.findByText(/Claude is describing/);
  await form.unmount();
  expect(form.signals[0]!.aborted).toBe(true);
});

it('explains the camera before the phone asks, and copes with a refusal', async () => {
  mockSeen.add(7);
  jest.mocked(photos.cameraAccess).mockResolvedValue('askable');
  jest.mocked(photos.requestCamera).mockResolvedValue('blocked');
  const form = await renderForm();
  expect(photos.cameraAccess).not.toHaveBeenCalled();
  await fireEvent.press(screen.getByText('Take a photo'));
  expect(await screen.findByText(CAMERA_NOTICE)).toBeTruthy();
  expect(photos.requestCamera).not.toHaveBeenCalled();
  await fireEvent.press(screen.getByText('Continue'));
  expect(await screen.findByText(/may not use the camera/)).toBeTruthy();
  expect(screen.getByText('Open settings')).toBeTruthy();
  expect(photos.pickPhoto).not.toHaveBeenCalled();
  expect(form.sent).toEqual([]);
});

it('does nothing when no photo is chosen, and offers only a file on the web', async () => {
  mockSeen.add(7);
  jest.mocked(photos.pickPhoto).mockResolvedValue(null);
  const form = await renderForm();
  await choose();
  expect(form.sent).toEqual([]);
  expect(screen.getByText('Choose a photo')).toBeTruthy();
  await form.unmount();

  const os = jest.replaceProperty(Platform, 'OS', 'web');
  await renderForm();
  expect(screen.queryByText('Take a photo')).toBeNull();
  expect(screen.getByText('Choose a photo')).toBeTruthy();
  os.restore();
});
