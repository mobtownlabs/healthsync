import type { ConfigContext, ExpoConfig } from 'expo/config';

// The server the app talks to. Set EXPO_PUBLIC_API_URL for your own server (see README.md).
// Real hostnames never go in this file, because the repository is public.
const apiUrl = process.env.EXPO_PUBLIC_API_URL ?? '';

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
  },
  android: {
    package: 'ai.greenmountainsystems.healthsync',
    adaptiveIcon: {
      backgroundColor: '#ffffff',
      foregroundImage: './assets/images/android-icon-foreground.png',
      backgroundImage: './assets/images/android-icon-background.png',
      monochromeImage: './assets/images/android-icon-monochrome.png',
    },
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
  extra: {
    ...config.extra,
    apiUrl,
    publisher: 'Green Mountain Systems AI Inc.',
  },
});
