import { render, screen } from '@testing-library/react-native';
import { StyleSheet, useColorScheme } from 'react-native';

import { Button } from '@/components/ui/Button';

jest.mock('react-native/Libraries/Utilities/useColorScheme', () => ({
  __esModule: true,
  default: jest.fn(),
}));

const mockScheme = useColorScheme as jest.Mock;

describe('Button', () => {
  it.each(['light', 'dark'])('confirm is green with dark text in %s mode', async (scheme) => {
    mockScheme.mockReturnValue(scheme);
    await render(
      <Button title="✓ Save meal" variant="confirm" onPress={jest.fn()} testID="save" />,
    );
    const button = StyleSheet.flatten(screen.getByTestId('save').props.style);
    expect(button).toMatchObject({ backgroundColor: '#0aac23', borderColor: '#0aac23' });
    const text = StyleSheet.flatten(screen.getByText('✓ Save meal').props.style);
    expect(text.color).toBe('#191919');
    expect(text.fontWeight).toBe('600');
  });
});
