import type { Href } from 'expo-router';

import type { Me } from '@/api/types';

/** Every screen in the (tabs) group, in sidebar order. */
export const TAB_ROUTES = [
  'index',
  'charts',
  'meals',
  'doses',
  'connections',
  'profile',
  'admin',
  'readout',
  'upload',
  'more',
] as const;

export type TabRoute = (typeof TAB_ROUTES)[number];

export const TAB_TITLES: Record<TabRoute, string> = {
  index: 'Home',
  charts: 'Charts',
  meals: 'Meals',
  doses: 'Doses',
  connections: 'Connections',
  profile: 'Profile',
  admin: 'Admin',
  readout: 'Readout',
  upload: 'Upload',
  more: 'More',
};

/** Screens wider than this get a sidebar with every section instead of a bottom tab bar. */
export const WIDE_BREAKPOINT = 900;

/** The wide-screen sidebar's width, enough for the longest label ("Connections") and its icon. */
export const SIDEBAR_WIDTH = 240;

/** Owners and admins see Admin. The API refuses everyone else anyway (403). */
export function canSeeAdmin(me: Pick<Me, 'role' | 'is_admin'> | null | undefined): boolean {
  if (!me) return false;
  return me.role === 'owner' || me.role === 'admin' || me.is_admin === true;
}

/**
 * Which screens appear in the tab bar or sidebar.
 *
 * Phones get five tabs (Home, Charts, Meals, Doses, More), because more than five labels do not
 * fit; Connections, Profile, Admin, Readout and Upload are one tap away under More. Wide screens
 * list every section in a sidebar and need no More. Admin appears only for owners and admins.
 */
export function visibleTabs(me: Pick<Me, 'role' | 'is_admin'> | null | undefined, wide: boolean) {
  const admin = canSeeAdmin(me);
  if (!wide) return ['index', 'charts', 'meals', 'doses', 'more'] as TabRoute[];
  return TAB_ROUTES.filter((r) => r !== 'more' && (r !== 'admin' || admin));
}

/**
 * Where a highlight's `link` key ("charts/body", "doses" and so on) goes, or null. A `chart` id
 * opens the charts tab scrolled to that chart.
 */
export function hrefForLink(link: string | null | undefined, chart?: string | null): Href | null {
  if (!link) return null;
  const [section, sub] = link.split('/');
  switch (section) {
    case 'charts':
      // The meals charts are on the Meals screen.
      if (sub === 'meals') return '/meals';
      if (!sub) return '/charts';
      // With a chart id, the tab opens scrolled to that chart.
      return { pathname: '/charts', params: chart ? { tab: sub, chart } : { tab: sub } };
    case 'meals':
      return '/meals';
    case 'doses':
      return '/doses';
    case 'connections':
      return '/connections';
    case 'readout':
      return '/readout';
    case 'upload':
    case 'uploads':
      return '/upload';
    case 'profile':
      return '/profile';
    default:
      return null;
  }
}
