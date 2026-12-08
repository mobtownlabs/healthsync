import type { ConfigContext, ExpoConfig } from 'expo/config';

// The server the app talks to. Set EXPO_PUBLIC_API_URL for your own server (see README.md).
// Real hostnames never go in this file, because the repository is public.
const apiUrl = process.env.EXPO_PUBLIC_API_URL ?? '';

// Files other apps can send to healthsync ("Open in healthsync", Share). They open the Upload
// screen, where the person confirms before anything is uploaded (src/lib/incomingFile.ts).
const SHARED_MIME_TYPES = ['text/csv', 'text/comma-separated-values', 'application/pdf'];

export default ({ config }: ConfigContext): ExpoConfig => ({
  ...config,
  name: 'healthsync',
  slug: 'healthsync',
  version: '0.1.0',
  orientation: 'default',
  icon: './assets/images/icon.png',
  // healthsync://auth/callback (sign-in) and healthsync://oura/callback (connecting Oura) depend on it.
  scheme: 'healthsync',
  userInterfaceStyle: 'automatic',
  ios: {
    bundleIdentifier: 'ai.greenmountainsystems.healthsync',
    supportsTablet: true,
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
    },
  },
  android: {
    package: 'ai.greenmountainsystems.healthsync',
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
    // Android Share sends the file in a way Linking cannot see; this hands it over as Open with.
    './plugins/with-shared-files',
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
