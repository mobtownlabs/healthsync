import { createContext, useCallback, useContext, useRef, type ComponentRef } from 'react';
import {
  ActivityIndicator,
  KeyboardAvoidingView,
  Platform,
  RefreshControl,
  ScrollView,
  StyleSheet,
  View,
} from 'react-native';
import { SafeAreaView } from 'react-native-safe-area-context';

import { maxContentWidth, space, useTheme } from '@/theme';

import { AppText } from './AppText';
import { Footer } from './Footer';

const ScrollToTop = createContext<() => void>(() => undefined);

/** For a screen that swaps its content in place, such as a list for one of its items. */
export function useScrollToTop(): () => void {
  return useContext(ScrollToTop);
}

/**
 * The frame of every screen: a scrolling column, capped in width on large screens, with pull to
 * refresh when `onRefresh` is given and the copyright footer at the end.
 */
export function Screen({
  title,
  subtitle,
  children,
  refreshing = false,
  onRefresh,
  loading,
}: {
  title?: string;
  subtitle?: string;
  children?: React.ReactNode;
  refreshing?: boolean;
  onRefresh?: () => void;
  /** Shows a spinner in place of the content. */
  loading?: boolean;
}) {
  const theme = useTheme();
  const scroll = useRef<ComponentRef<typeof ScrollView>>(null);
  const toTop = useCallback(() => scroll.current?.scrollTo({ y: 0, animated: false }), []);
  return (
    <SafeAreaView
      edges={['top', 'left', 'right']}
      style={[styles.safe, { backgroundColor: theme.background }]}
    >
      {/* Android draws the app behind the keyboard, so the page has to make room for it. */}
      <KeyboardAvoidingView
        style={styles.safe}
        behavior="padding"
        enabled={Platform.OS === 'android'}
      >
        <ScrollView
          ref={scroll}
          contentContainerStyle={styles.scroll}
          keyboardShouldPersistTaps="handled"
          refreshControl={
            onRefresh ? (
              <RefreshControl
                refreshing={refreshing}
                onRefresh={onRefresh}
                tintColor={theme.series}
              />
            ) : undefined
          }
        >
          <View style={styles.column}>
            {title ? <AppText variant="title">{title}</AppText> : null}
            {subtitle ? (
              <AppText tone="secondary" style={styles.subtitle}>
                {subtitle}
              </AppText>
            ) : null}
            {loading ? (
              <ActivityIndicator
                style={styles.spinner}
                color={theme.series}
                accessibilityLabel="Loading"
              />
            ) : (
              <ScrollToTop.Provider value={toTop}>{children}</ScrollToTop.Provider>
            )}
            <Footer />
          </View>
        </ScrollView>
      </KeyboardAvoidingView>
    </SafeAreaView>
  );
}

const styles = StyleSheet.create({
  safe: { flex: 1 },
  scroll: { paddingHorizontal: space.lg, paddingTop: space.lg, alignItems: 'center' },
  column: { width: '100%', maxWidth: maxContentWidth, gap: space.md },
  subtitle: { marginTop: -space.xs },
  spinner: { marginVertical: space.xxl },
});
