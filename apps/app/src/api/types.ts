import type { components } from './schema';

type S = components['schemas'];

export type Me = S['Me'];
export type Role = Me['role'];
export type Dashboard = S['Dashboard'];
export type Dose = S['Dose'];
export type DoseLogged = S['DoseLogged'];

/** One food of a meal, as estimated. */
export type MealFood = S['MealFood'];
export type SavedMeal = S['SavedMeal'];
export type SavedMeals = S['SavedMeals'];

/** A meal with the glucose around it, and what is sent to log one. */
export type MealResponse = S['MealResponse'];
export type MealIn = Omit<S['MealIn'], 'more_to_come' | 'timezone' | 'foods' | 'from_meal'> & {
  more_to_come?: boolean;
  /** An earlier meal this one repeats, so its food tags are reused. */
  from_meal?: number | null;
  timezone?: string | null;
  foods?: S['MealFoodIn'][] | null;
};
/** The request bodies as generated, where fields with defaults are required. Cast the overrides above to these. */
export type MealInWire = S['MealIn'];
export type MealPatchWire = S['MealPatch'];
/** What is sent to change a meal. Send only the fields to change. */
export type MealPatch = Omit<S['MealPatch'], 'foods'> & {
  foods?: S['MealFoodIn'][] | null;
};
/** One meal sent to be priced. */
export type EstimateItem = Omit<S['EstimateItem'], 'carbs_g' | 'foods'> & {
  carbs_g?: number | null;
  foods?: S['FoodName'][] | null;
};
/** The foods and sums found for one meal. Empty foods and null totals when there is no estimate. */
export type MealEstimated = S['MealEstimated'];
/** What one day's meals add up to. */
export type MealDay = S['MealDay'];
/** A meal read out of a sentence, for the person to check. */
export type MealRead = S['MealRead'];
/** What Claude makes of a meal photo, for the person to check. */
export type MealSuggestion = S['MealSuggestion'];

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

/** The first sign-in walkthrough and the Home checklist card. */
export type SetupStatus = S['SetupStatus'];
export type SetupItem = S['SetupItem'];
export type SetupKey = SetupItem['key'];
export type SetupUpdate = S['SetupUpdate'];

/** Medication schedules, the dose countdown and the reminder plan. */
export type Schedule = S['Schedule'];
export type ScheduleIn = S['ScheduleIn'];
export type SchedulePatch = S['SchedulePatch'];
export type ScheduleStatus = S['ScheduleStatus'];
export type ScheduleSuggestion = S['ScheduleSuggestion'];
export type DoseStatus = S['DoseStatus'];
export type DoseState = ScheduleStatus['state'];
export type Reminder = S['Reminder'];
export type NextDose = S['NextDose'];

/** Home page highlights: each key measure against the person's own baseline. */
export type Highlights = S['Highlights'];
export type HighlightMetric = S['HighlightMetric'];
export type HighlightDirection = HighlightMetric['direction'];

/**
 * The dashboard, with highlights and the next dose optional so the app still works against a
 * server from before they were added.
 */
export type DashboardWithHighlights = Omit<Dashboard, 'highlights' | 'next_dose'> & {
  highlights?: Highlights | null;
  next_dose?: NextDose | null;
};

/** The visit readout. A section with nothing in the period has only `has_data: false`. */
export type Readout = S['Readout'];
export type ReadoutMeal = S['ReadoutMeal'];

/** Visit reports for a clinician. The server makes the PDF. */
export type VisitReport = S['VisitReport'];
export type VisitReportFull = S['VisitReportFull'];
export type VisitReportIn = S['VisitReportIn'];
export type ReportBlock = S['ReportBlock'];

/** The recent view on Home: Today, 3 days or Week, as four cards. */
export type RecentView = S['RecentView'];
export type RecentCard = S['RecentCard'];
export type RecentWindow = RecentView['window'];

/** The zoomable timeline behind each Home card. */
export type Timeline = S['Timeline'];
export type TimelinePoint = S['TimelinePoint'];
export type TimelineSteps = S['TimelineSteps'];
export type TimelineMeal = S['TimelineMeal'];
export type TimelineWorkout = S['TimelineWorkout'];
export type TimelineNight = S['TimelineNight'];
