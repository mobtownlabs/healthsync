import { DarkTheme, DefaultTheme, Stack, ThemeProvider } from 'expo-router';
import * as SplashScreen from 'expo-splash-screen';
import { StatusBar } from 'expo-status-bar';
import * as WebBrowser from 'expo-web-browser';
import { useEffect } from 'react';
import { Platform } from 'react-native';
import { GestureHandlerRootView } from 'react-native-gesture-handler';
import { SafeAreaProvider } from 'react-native-safe-area-context';

import { AuthProvider, useAuth } from '@/auth/AuthProvider';
import { useHealthConnectAutoSync } from '@/health/hooks';
// Defines the Health Connect background sync (Android). It must load with the bundle.
import '@/health/task';
import { useTheme } from '@/theme';

// On web, sign-in runs in a popup that returns to /auth/callback. This hands the result back to
// the page that opened it and closes the popup. Elsewhere it does nothing.
WebBrowser.maybeCompleteAuthSession();

void SplashScreen.preventAutoHideAsync().catch(() => undefined);

export default function RootLayout() {
  return (
    // The timeline's pinch and pan need the root view; it changes nothing for other screens.
    <GestureHandlerRootView style={{ flex: 1 }}>
      <SafeAreaProvider>
        <AuthProvider>
          <Navigation />
        </AuthProvider>
      </SafeAreaProvider>
    </GestureHandlerRootView>
  );
}

function Navigation() {
  const { state, me, meLoaded, setupWanted } = useAuth();
  const theme = useTheme();
  const signedIn = state === 'signedIn';
  // Signed in, the account decides between Home and setup, so wait for it rather than flash Home.
  const waiting = state === 'loading' || (signedIn && !meLoaded);

  useEffect(() => {
    if (!waiting) void SplashScreen.hideAsync().catch(() => undefined);
  }, [waiting]);

  useHealthConnectAutoSync(state === 'signedIn');

  const base = theme.scheme === 'dark' ? DarkTheme : DefaultTheme;
  const navTheme = {
    ...base,
    colors: {
      ...base.colors,
      primary: theme.series,
      background: theme.background,
      card: theme.surface,
      text: theme.text,
      border: theme.border,
    },
  };

  if (waiting) return null;
  // A new account goes through setup first, and so does a sign-in with a step still missing (this
  // phone's health data included). When the account could not be read, Home it is.
  const needsSetup = me?.setup_done === false || setupWanted;

  return (
    <ThemeProvider value={navTheme}>
      <StatusBar style={theme.scheme === 'dark' ? 'light' : 'dark'} />
      <Stack screenOptions={{ headerShown: false }}>
        <Stack.Protected guard={signedIn && !needsSetup}>
          <Stack.Screen name="(tabs)" />
        </Stack.Protected>
        <Stack.Protected guard={signedIn}>
          <Stack.Screen name="setup" />
          <Stack.Screen
            name="setup-upload"
            options={{ headerShown: true, title: 'Set up healthsync', headerBackTitle: 'Back' }}
          />
        </Stack.Protected>
        <Stack.Protected guard={!signedIn}>
          <Stack.Screen name="welcome" />
        </Stack.Protected>
        <Stack.Screen
          name="legal/[doc]"
          options={{ headerShown: true, title: 'healthsync', headerBackTitle: 'Back' }}
        />
        <Stack.Screen
          name="health-connect/privacy"
          options={{
            headerShown: true,
            title:
              Platform.OS === 'ios'
                ? 'Apple Health and your privacy'
                : 'Health Connect and your privacy',
            headerBackTitle: 'Back',
          }}
        />
        <Stack.Screen name="auth/callback" />
        <Stack.Screen name="oura/callback" />
        <Stack.Screen name="strava/callback" />
        <Stack.Screen name="passkeys/done" />
      </Stack>
    </ThemeProvider>
  );
}
