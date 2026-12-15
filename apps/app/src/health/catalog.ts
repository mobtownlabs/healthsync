/**
 * The Health Connect data types healthsync reads, with the reason for each. The permission list in
 * app.config.ts, the explanation screen, the Connections card and the Google Play declaration in
 * store/google-play.md all follow this list. Read access only; healthsync never writes to Health
 * Connect.
 */

/** Health Connect record types, as react-native-health-connect names them. */
export type HcRecordType =
  | 'Steps'
  | 'Distance'
  | 'ActiveCaloriesBurned'
  | 'TotalCaloriesBurned'
  | 'HeartRate'
  | 'RestingHeartRate'
  | 'HeartRateVariabilityRmssd'
  | 'SleepSession'
  | 'ExerciseSession'
  | 'Weight'
  | 'BodyFat'
  | 'LeanBodyMass'
  | 'BloodPressure'
  | 'BloodGlucose'
  | 'OxygenSaturation'
  | 'RespiratoryRate'
  | 'Vo2Max'
  | 'Nutrition';

export type HcDataType = {
  recordType: HcRecordType;
  /** The Android permission, android.permission.health.READ_... */
  permission: string;
  /** What the person sees, such as "Heart rate". */
  label: string;
  /** Why healthsync reads it, one sentence. Shown in the app and used for Google's form. */
  reason: string;
  /**
   * Whether records of this type are sent to the server on their own. Distance and total calories
   * are not; they only fill in a workout's distance and energy.
   */
  sent: boolean;
};

export const HC_DATA_TYPES: readonly HcDataType[] = [
  {
    recordType: 'Steps',
    permission: 'android.permission.health.READ_STEPS',
    label: 'Steps',
    reason: 'Daily step counts for the activity charts and the home page.',
    sent: true,
  },
  {
    recordType: 'Distance',
    permission: 'android.permission.health.READ_DISTANCE',
    label: 'Distance',
    reason: 'The distance of each workout.',
    sent: false,
  },
  {
    recordType: 'ActiveCaloriesBurned',
    permission: 'android.permission.health.READ_ACTIVE_CALORIES_BURNED',
    label: 'Active calories',
    reason: 'Daily active energy for the activity charts, and the energy of each workout.',
    sent: true,
  },
  {
    recordType: 'TotalCaloriesBurned',
    permission: 'android.permission.health.READ_TOTAL_CALORIES_BURNED',
    label: 'Total calories',
    reason: 'The energy of a workout when the recording app gives no active calories.',
    sent: false,
  },
  {
    recordType: 'HeartRate',
    permission: 'android.permission.health.READ_HEART_RATE',
    label: 'Heart rate',
    reason: 'Your lowest and average heart rate overnight, a recovery measure.',
    sent: true,
  },
  {
    recordType: 'RestingHeartRate',
    permission: 'android.permission.health.READ_RESTING_HEART_RATE',
    label: 'Resting heart rate',
    reason: 'Resting heart rate trends on the charts and the home page.',
    sent: true,
  },
  {
    recordType: 'HeartRateVariabilityRmssd',
    permission: 'android.permission.health.READ_HEART_RATE_VARIABILITY',
    label: 'Heart rate variability',
    reason: 'Heart rate variability (RMSSD) trends, a recovery measure.',
    sent: true,
  },
  {
    recordType: 'SleepSession',
    permission: 'android.permission.health.READ_SLEEP',
    label: 'Sleep',
    reason: 'Sleep time and stages for the sleep charts and the home page.',
    sent: true,
  },
  {
    recordType: 'ExerciseSession',
    permission: 'android.permission.health.READ_EXERCISE',
    label: 'Exercise',
    reason: 'Your workouts, with their type, length, energy and distance.',
    sent: true,
  },
  {
    recordType: 'Weight',
    permission: 'android.permission.health.READ_WEIGHT',
    label: 'Weight',
    reason: 'Weight trends on the body charts.',
    sent: true,
  },
  {
    recordType: 'BodyFat',
    permission: 'android.permission.health.READ_BODY_FAT',
    label: 'Body fat',
    reason: 'Body fat trends on the body charts.',
    sent: true,
  },
  {
    recordType: 'LeanBodyMass',
    permission: 'android.permission.health.READ_LEAN_BODY_MASS',
    label: 'Lean body mass',
    reason: 'Lean mass trends on the body charts.',
    sent: true,
  },
  {
    recordType: 'BloodPressure',
    permission: 'android.permission.health.READ_BLOOD_PRESSURE',
    label: 'Blood pressure',
    reason: 'Blood pressure readings for the charts and the visit readout.',
    sent: true,
  },
  {
    recordType: 'BloodGlucose',
    permission: 'android.permission.health.READ_BLOOD_GLUCOSE',
    label: 'Blood glucose',
    reason: 'Glucose readings from your meter or CGM, for the glucose charts and meal responses.',
    sent: true,
  },
  {
    recordType: 'OxygenSaturation',
    permission: 'android.permission.health.READ_OXYGEN_SATURATION',
    label: 'Blood oxygen',
    reason: 'Blood oxygen (SpO2) trends, mostly overnight.',
    sent: true,
  },
  {
    recordType: 'RespiratoryRate',
    permission: 'android.permission.health.READ_RESPIRATORY_RATE',
    label: 'Respiratory rate',
    reason: 'Breathing rate trends, mostly overnight.',
    sent: true,
  },
  {
    recordType: 'Vo2Max',
    permission: 'android.permission.health.READ_VO2_MAX',
    label: 'VO2 max',
    reason: 'Cardio fitness (VO2 max) trends on the fitness charts.',
    sent: true,
  },
  {
    recordType: 'Nutrition',
    permission: 'android.permission.health.READ_NUTRITION',
    label: 'Nutrition',
    reason: 'Energy, carbohydrate, protein and fat you log, to set beside your glucose.',
    sent: true,
  },
];

/** Read data from before the 30 days Health Connect allows by default, for the first backfill. */
export const HISTORY_PERMISSION = 'android.permission.health.READ_HEALTH_DATA_HISTORY';
/** Read while the app is in the background, for the sync every 3 hours. */
export const BACKGROUND_PERMISSION = 'android.permission.health.READ_HEALTH_DATA_IN_BACKGROUND';

/** Every permission the app declares in its Android manifest. All are read permissions. */
export const HC_MANIFEST_PERMISSIONS: readonly string[] = [
  ...HC_DATA_TYPES.map((t) => t.permission),
  HISTORY_PERMISSION,
  BACKGROUND_PERMISSION,
];

export function dataType(recordType: HcRecordType): HcDataType | undefined {
  return HC_DATA_TYPES.find((t) => t.recordType === recordType);
}

/** Health Connect's package, for install and update links. */
export const HC_PACKAGE = 'com.google.android.apps.healthdata';
export const HC_PLAY_STORE_URL = `market://details?id=${HC_PACKAGE}&url=healthconnect%3A%2F%2Fonboarding`;
export const HC_PLAY_WEB_URL = `https://play.google.com/store/apps/details?id=${HC_PACKAGE}`;
