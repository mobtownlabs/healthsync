import { DarkTheme, DefaultTheme, Stack, ThemeProvider } from 'expo-router';
import * as SplashScreen from 'expo-splash-screen';
import { StatusBar } from 'expo-status-bar';
import * as WebBrowser from 'expo-web-browser';
import { useEffect } from 'react';
import { SafeAreaProvider } from 'react-native-safe-area-context';

import { AuthProvider, useAuth } from '@/auth/AuthProvider';
import { useTheme } from '@/theme';

// On web, sign-in runs in a popup that returns to /auth/callback. This hands the result back to
// the page that opened it and closes the popup. Elsewhere it does nothing.
WebBrowser.maybeCompleteAuthSession();

void SplashScreen.preventAutoHideAsync().catch(() => undefined);

export default function RootLayout() {
  return (
    <SafeAreaProvider>
      <AuthProvider>
        <Navigation />
      </AuthProvider>
    </SafeAreaProvider>
  );
}

function Navigation() {
  const { state } = useAuth();
  const theme = useTheme();

  useEffect(() => {
    if (state !== 'loading') void SplashScreen.hideAsync().catch(() => undefined);
  }, [state]);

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

  if (state === 'loading') return null;
  const signedIn = state === 'signedIn';

  return (
    <ThemeProvider value={navTheme}>
      <StatusBar style={theme.scheme === 'dark' ? 'light' : 'dark'} />
      <Stack screenOptions={{ headerShown: false }}>
        <Stack.Protected guard={signedIn}>
          <Stack.Screen name="(tabs)" />
        </Stack.Protected>
        <Stack.Protected guard={!signedIn}>
          <Stack.Screen name="welcome" />
        </Stack.Protected>
        <Stack.Screen
          name="legal/[doc]"
          options={{ headerShown: true, title: 'healthsync', headerBackTitle: 'Back' }}
        />
        <Stack.Screen name="auth/callback" />
        <Stack.Screen name="oura/callback" />
      </Stack>
    </ThemeProvider>
  );
}
