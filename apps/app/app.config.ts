import type { ConfigContext, ExpoConfig } from 'expo/config';

// Health Connect, read only: each data type healthsync reads, past data for the first backfill
// and background reading for the sync every 3 hours. Keep in step with src/health/catalog.ts
// (a test checks). Expo reads this file without the app's TypeScript, so the list is written out.
const HEALTH_CONNECT_PERMISSIONS = [
  'STEPS',
  'DISTANCE',
  'ACTIVE_CALORIES_BURNED',
  'TOTAL_CALORIES_BURNED',
  'HEART_RATE',
  'RESTING_HEART_RATE',
  'HEART_RATE_VARIABILITY',
  'SLEEP',
  'EXERCISE',
  'WEIGHT',
  'BODY_FAT',
  'LEAN_BODY_MASS',
  'BLOOD_PRESSURE',
  'BLOOD_GLUCOSE',
  'OXYGEN_SATURATION',
  'RESPIRATORY_RATE',
  'VO2_MAX',
  'NUTRITION',
  'HEALTH_DATA_HISTORY',
  'HEALTH_DATA_IN_BACKGROUND',
].map((name) => `android.permission.health.READ_${name}`);

// The server the app talks to. Set EXPO_PUBLIC_API_URL for your own server (see README.md).
// Real hostnames never go in this file, because the repository is public.
const apiUrl = process.env.EXPO_PUBLIC_API_URL ?? '';

// Android and iPhone refuse plain http in a release build, and it must stay that way: sign-in and
// health data go over the connection. Only the emulator test (.github/workflows/android.yml) and
// the simulator test sets this, to reach a server on the same machine.
function allowHttp(): boolean {
  if (process.env.HEALTHSYNC_ALLOW_HTTP_FOR_TESTS !== '1') return false;
  if (process.env.EAS_BUILD) {
    throw new Error(
      'HEALTHSYNC_ALLOW_HTTP_FOR_TESTS is for the emulator and simulator tests, never in an EAS build.',
    );
  }
  return true;
}

// Files other apps can send to healthsync ("Open in healthsync", Share). They open the Upload
// screen, where the person confirms before anything is uploaded (src/lib/incomingFile.ts).
const SHARED_MIME_TYPES = ['text/csv', 'text/comma-separated-values', 'application/pdf'];

export default ({ config }: ConfigContext): ExpoConfig => ({
  ...config,
  name: 'healthsync',
  slug: 'healthsync',
  version: '0.10.0',
  orientation: 'default',
  icon: './assets/images/icon.png',
  // healthsync://auth/callback (sign-in) and healthsync://oura/callback (connecting Oura) depend on it.
  scheme: 'healthsync',
  userInterfaceStyle: 'automatic',
  ios: {
    bundleIdentifier: 'ai.greenmountainsystems.healthsync',
    supportsTablet: true,
    // Only standard HTTPS, so App Store Connect asks no export compliance question per build.
    config: { usesNonExemptEncryption: false },
    infoPlist: {
      CFBundleDocumentTypes: [
        {
          CFBundleTypeName: 'CSV file',
          CFBundleTypeRole: 'Viewer',
          LSHandlerRank: 'Alternate',
          LSItemContentTypes: ['public.comma-separated-values-text'],
        },
        {
          CFBundleTypeName: 'PDF document',
          CFBundleTypeRole: 'Viewer',
          LSHandlerRank: 'Alternate',
          LSItemContentTypes: ['com.adobe.pdf'],
        },
      ],
      // iOS copies an opened file into the app (Documents/Inbox) rather than lending the original.
      LSSupportsOpeningDocumentsInPlace: false,
      // Plain http to this machine, for the simulator test only. Never set in a store build.
      ...(allowHttp()
        ? {
            NSAppTransportSecurity: {
              NSAllowsArbitraryLoads: false,
              NSAllowsLocalNetworking: true,
            },
          }
        : {}),
    },
  },
  android: {
    package: 'ai.greenmountainsystems.healthsync',
    permissions: HEALTH_CONNECT_PERMISSIONS,
    adaptiveIcon: {
      backgroundColor: '#ffffff',
      foregroundImage: './assets/images/android-icon-foreground.png',
      backgroundImage: './assets/images/android-icon-background.png',
      monochromeImage: './assets/images/android-icon-monochrome.png',
    },
    intentFilters: [
      {
        action: 'VIEW',
        category: ['DEFAULT'],
        data: SHARED_MIME_TYPES.map((mimeType) => ({ mimeType })),
      },
      {
        action: 'SEND',
        category: ['DEFAULT'],
        data: SHARED_MIME_TYPES.map((mimeType) => ({ mimeType })),
      },
    ],
  },
  web: {
    // A single-page app. The healthsync server will serve it from its own origin.
    output: 'single',
    favicon: './assets/images/favicon.png',
    name: 'healthsync',
    themeColor: '#009640',
  },
  plugins: [
    'expo-router',
    'expo-secure-store',
    'expo-web-browser',
    // Health Connect. Adds the privacy rationale intent filter (ACTION_SHOW_PERMISSIONS_RATIONALE)
    // and the Android 14 VIEW_PERMISSION_USAGE activity alias, both to MainActivity.
    'react-native-health-connect',
    // Apple Health (HealthKit), read only. The plugin adds the HealthKit and background-delivery
    // entitlements and NSHealthShareUsageDescription. App Store Connect also requires
    // NSHealthUpdateUsageDescription for any HealthKit build (ITMS-90683), so it is set to say
    // healthsync never writes; the app never asks for write access.
    [
      '@kingstinct/react-native-healthkit',
      {
        NSHealthShareUsageDescription:
          'healthsync reads the health data you allow, such as steps, sleep, heart rate, workouts, weight, blood pressure and glucose, and sends it to your own healthsync server for your charts and your Claude connector.',
        NSHealthUpdateUsageDescription:
          'healthsync never writes to Apple Health. It only reads the data you allow.',
        background: true,
      },
    ],
    // The 3 hourly sync on iPhone. Adds UIBackgroundModes processing and the BGTask identifier.
    'expo-background-task',
    // Health Connect needs Android 8 (API 26) or later.
    //
    // R8 stays off. It removed the constructor of WorkManager's Room database, which Android
    // creates by name at startup, so 0.2.0 crashed on every launch. Room 2.6.1 (what WorkManager
    // 2.10.5 uses) keeps the class but not its constructor, and the Android Gradle plugin 9 takes
    // that literally. Before turning it on, run a release build on a phone.
    [
      'expo-build-properties',
      {
        android: {
          minSdkVersion: 26,
          enableMinifyInReleaseBuilds: false,
          ...(allowHttp() ? { usesCleartextTraffic: true } : {}),
        },
      },
    ],
    // Android Share sends the file in a way Linking cannot see; this hands it over as Open with.
    // It also sends Health Connect's privacy links to the in-app explanation screen.
    './plugins/with-incoming-intents',
    // Photos of meals (src/lib/mealPhoto.ts). The camera is asked for when Take a photo is pressed.
    // Choosing a photo needs no permission, and photos need no microphone, so that one is blocked.
    [
      'expo-image-picker',
      {
        cameraPermission:
          'healthsync uses the camera when you take a photo of a meal to describe it.',
        photosPermission: 'healthsync uses the photo of a meal you choose to describe it.',
        microphonePermission: false,
      },
    ],
    './plugins/with-optional-camera',
    // Local dose reminders (src/notifications). No push service is used.
    'expo-notifications',
    [
      'expo-splash-screen',
      {
        backgroundColor: '#ffffff',
        image: './assets/images/splash-icon.png',
        imageWidth: 96,
        dark: { backgroundColor: '#191919', image: './assets/images/splash-icon.png' },
      },
    ],
  ],
  experiments: {
    typedRoutes: false,
    reactCompiler: true,
  },
  // The Expo (EAS) project builds run under, owned by the company's Expo account.
  owner: 'green-mountain-systems-ai-inc',
  extra: {
    ...config.extra,
    apiUrl,
    publisher: 'Green Mountain Systems AI Inc.',
    eas: { projectId: '9cd85117-94ff-46a1-ade0-a2e2de9aaf1c' },
  },
});
