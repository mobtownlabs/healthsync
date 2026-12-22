import { canSeeAdmin, hrefForLink, visibleTabs } from '@/navigation/tabs';

const member = { role: 'member' as const, is_admin: false };
const admin = { role: 'admin' as const, is_admin: true };
const owner = { role: 'owner' as const, is_admin: true };

describe('Admin visibility', () => {
  it('shows Admin to owners and admins only', () => {
    expect(canSeeAdmin(owner)).toBe(true);
    expect(canSeeAdmin(admin)).toBe(true);
    expect(canSeeAdmin(member)).toBe(false);
    expect(canSeeAdmin(null)).toBe(false);
    expect(canSeeAdmin(undefined)).toBe(false);
  });

  it('honours is_admin even if the role says member', () => {
    expect(canSeeAdmin({ role: 'member', is_admin: true })).toBe(true);
  });

  it('puts Admin in the wide sidebar for admins and leaves it out for members', () => {
    expect(visibleTabs(owner, true)).toContain('admin');
    expect(visibleTabs(admin, true)).toContain('admin');
    expect(visibleTabs(member, true)).not.toContain('admin');
    expect(visibleTabs(null, true)).not.toContain('admin');
  });

  it('lists every section in the wide sidebar, with no More', () => {
    expect(visibleTabs(owner, true)).toEqual([
      'index',
      'charts',
      'meals',
      'doses',
      'connections',
      'profile',
      'admin',
      'readout',
      'upload',
    ]);
  });

  it('keeps the phone tab bar to five, with the rest under More', () => {
    for (const me of [owner, member, null]) {
      expect(visibleTabs(me, false)).toEqual(['index', 'charts', 'meals', 'doses', 'more']);
    }
  });
});

describe('hrefForLink', () => {
  it('maps highlight links to screens', () => {
    expect(hrefForLink('charts/glucose')).toEqual({
      pathname: '/charts',
      params: { tab: 'glucose' },
    });
    expect(hrefForLink('charts/body', 'hrv')).toEqual({
      pathname: '/charts',
      params: { tab: 'body', chart: 'hrv' },
    });
    expect(hrefForLink('charts/meals', 'meal-slots')).toBe('/meals');
    expect(hrefForLink('charts')).toBe('/charts');
    expect(hrefForLink('charts/meals')).toBe('/meals');
    expect(hrefForLink('doses')).toBe('/doses');
    expect(hrefForLink('uploads')).toBe('/upload');
  });

  it('ignores unknown or missing links', () => {
    expect(hrefForLink('somewhere/else')).toBeNull();
    expect(hrefForLink(null)).toBeNull();
    expect(hrefForLink('')).toBeNull();
  });
});
