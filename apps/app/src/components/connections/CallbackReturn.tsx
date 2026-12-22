import { Redirect, router, useCanGoBack, type Href } from 'expo-router';
import { useEffect } from 'react';

import { useAuth } from '@/auth/AuthProvider';

/** Where a connect callback goes when there is nothing to go back to. */
export function callbackHref(setupDone: boolean | undefined): Href {
  // Before setup is done the tabs are closed, so Connections would land on setup's first step.
  return setupDone === false ? '/setup?step=source' : '/connections';
}

/**
 * The Oura and Strava callbacks. The connect card's auth session already has the code, so when the
 * system also opens the link, return to where the person was: the walkthrough or Connections.
 */
export function CallbackReturn() {
  const { me } = useAuth();
  const back = useCanGoBack();
  useEffect(() => {
    if (back) router.back();
  }, [back]);
  return back ? null : <Redirect href={callbackHref(me?.setup_done)} />;
}
