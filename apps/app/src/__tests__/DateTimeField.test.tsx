import { DateTimePickerAndroid } from '@react-native-community/datetimepicker';
import { fireEvent, render, screen } from '@testing-library/react-native';
import { Platform } from 'react-native';

import { DateTimeField } from '@/components/ui';
import { dateFromLocalIso, localNowIso } from '@/lib/format';

jest.mock('@react-native-community/datetimepicker', () => {
  const { View } = jest.requireActual('react-native');
  return {
    __esModule: true,
    default: (props: object) => <View testID="ios-picker" {...props} />,
    DateTimePickerAndroid: { open: jest.fn() },
  };
});

const os = Platform.OS;
afterEach(() => {
  Platform.OS = os;
  jest.clearAllMocks();
});

it('reads a local time back as the same clock time', () => {
  expect(localNowIso(dateFromLocalIso('2026-12-05T08:07'))).toBe('2026-12-05T08:07');
  const fallback = new Date(2026, 0, 2, 3, 4);
  expect(dateFromLocalIso('', fallback)).toBe(fallback);
});

it('uses one date and time picker on iPhone', async () => {
  Platform.OS = 'ios';
  const onChange = jest.fn();
  await render(<DateTimeField label="When" value="2026-12-05T08:00" onChange={onChange} />);
  const picker = screen.getByTestId('ios-picker');
  expect(picker.props.mode).toBe('datetime');
  expect(localNowIso(picker.props.value)).toBe('2026-12-05T08:00');
  await fireEvent(picker, 'valueChange', {}, new Date(2026, 11, 4, 21, 30));
  expect(onChange).toHaveBeenCalledWith('2026-12-04T21:30');
});

it('opens separate dialogs on Android, each keeping the other half', async () => {
  Platform.OS = 'android';
  const onChange = jest.fn();
  await render(<DateTimeField label="When" value="2026-12-05T08:00" onChange={onChange} />);
  const open = jest.mocked(DateTimePickerAndroid.open);

  await fireEvent.press(screen.getByLabelText('When, date, Dec 5, 2026'));
  expect(open.mock.calls[0]![0].mode).toBe('date');
  open.mock.calls[0]![0].onValueChange!({} as never, new Date(2026, 11, 3, 0, 0));
  expect(onChange).toHaveBeenLastCalledWith('2026-12-03T08:00');

  await fireEvent.press(screen.getByLabelText('When, time, 08:00'));
  expect(open.mock.calls[1]![0].mode).toBe('time');
  open.mock.calls[1]![0].onValueChange!({} as never, new Date(2026, 0, 1, 19, 45));
  expect(onChange).toHaveBeenLastCalledWith('2026-12-05T19:45');
});
