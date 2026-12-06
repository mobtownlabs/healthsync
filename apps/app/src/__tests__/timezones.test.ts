import { matchZones } from '@/components/TimezonePicker';

const common = ['America/New_York', 'Europe/London', 'UTC'];
const all = [
  'Africa/Abidjan',
  'America/New_York',
  'America/North_Dakota/New_Salem',
  'Europe/London',
  'UTC',
];

describe('matchZones', () => {
  it('offers the common zones when nothing is typed', () => {
    expect(matchZones(common, all, '')).toEqual(common);
  });

  it('matches every typed word, spaces standing for underscores, common first, no repeats', () => {
    expect(matchZones(common, all, 'new york')).toEqual(['America/New_York']);
    expect(matchZones(common, all, 'new')).toEqual([
      'America/New_York',
      'America/North_Dakota/New_Salem',
    ]);
  });

  it('caps the list', () => {
    expect(matchZones(common, all, 'a', 2)).toHaveLength(2);
  });

  it('finds nothing for nonsense', () => {
    expect(matchZones(common, all, 'atlantis')).toEqual([]);
  });
});
