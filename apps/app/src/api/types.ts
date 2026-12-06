import type { components } from './schema';

type S = components['schemas'];

export type Me = S['Me'];
export type Role = Me['role'];
export type Dashboard = S['Dashboard'];
export type Dose = S['Dose'];
export type DoseLogged = S['DoseLogged'];
export type UploadRecord = S['UploadRecord'];
export type SyncSource = S['SyncSource'];
export type Light = S['Light'];
export type LightLevel = Light['level'];
export type Connections = S['Connections'];
export type AdminUser = S['AdminUser'];
export type AccountEvent = S['AccountEvent'];
export type PendingInvite = S['PendingInvite'];
export type LegalText = S['LegalText'];
export type LegalSection = S['LegalSection'];
export type ProfilePatch = S['ProfilePatch'];

/**
 * Home page highlights. The server adds `highlights` to GET /api/v1/dashboard; until the OpenAPI
 * document has it, the app declares the shape here and treats it as optional. Once
 * `npm run api:types` brings it in, this can become an alias of the generated type.
 */
export type HighlightDirection = 'better' | 'worse' | 'steady' | null;

export type HighlightMetric = {
  key: string;
  label: string;
  /** The value already formatted for display, for example "104 mg/dL". */
  display: string;
  unit: string;
  value: number | null;
  baseline: number | null;
  change: number | null;
  /** The change already written out by the server, when it sends one. */
  change_text?: string;
  /** The date of the latest value, when known. */
  as_of?: string | null;
  direction: HighlightDirection;
  zone: { label: string; level: string } | null;
  /** A tab or section key such as "charts/glucose", "charts/body" or "doses". */
  link: string | null;
  spark: [string, number | null][];
};

export type Highlights = {
  window: { recent_days: number; baseline_days: number };
  summary: { improving: number; worse: number; steady: number; total: number; text: string };
  metrics: HighlightMetric[];
};

export type DashboardWithHighlights = Dashboard & { highlights?: Highlights | null };
