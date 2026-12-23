import { act, fireEvent, render, screen } from '@testing-library/react-native';

import WelcomeScreen from '@/screens/WelcomeScreen';

const mockSignIn = jest.fn(async (_options?: { create?: boolean }) => ({ ok: true }) as const);

jest.mock('@/auth/AuthProvider', () => ({
  useAuth: () => ({ signIn: mockSignIn }),
}));

describe('WelcomeScreen', () => {
  beforeEach(() => mockSignIn.mockClear());

  it('signs in', async () => {
    await render(<WelcomeScreen />);
    await act(async () => {
      fireEvent.press(screen.getByTestId('sign-in'));
    });
    expect(mockSignIn).toHaveBeenCalledWith({ create: false });
  });

  it('creates an account without an invite', async () => {
    await render(<WelcomeScreen />);
    expect(screen.queryByText(/invite/i)).toBeNull();
    await act(async () => {
      fireEvent.press(screen.getByText('Create an account'));
    });
    expect(mockSignIn).toHaveBeenCalledWith({ create: true });
  });

  it('shows why it failed, but not when the person closed the tab', async () => {
    mockSignIn.mockResolvedValueOnce({
      ok: false,
      cancelled: false,
      message: 'No connection.',
    } as never);
    await render(<WelcomeScreen />);
    await act(async () => {
      fireEvent.press(screen.getByTestId('create-account'));
    });
    expect(screen.getByText('No connection.')).toBeTruthy();
    mockSignIn.mockResolvedValueOnce({
      ok: false,
      cancelled: true,
      message: 'Cancelled.',
    } as never);
    await act(async () => {
      fireEvent.press(screen.getByTestId('create-account'));
    });
    expect(screen.queryByText('Cancelled.')).toBeNull();
  });
});
