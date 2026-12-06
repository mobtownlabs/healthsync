import { useCallback, useEffect, useRef, useState } from 'react';

import { useApiClient } from '@/auth/AuthProvider';

import { ApiError, OFFLINE_MESSAGE, type ApiClient } from './client';

export type ApiState<T> = {
  data: T | undefined;
  error: string | null;
  /** True on the first load, before there is any data or error. */
  loading: boolean;
  /** True while a pull to refresh is running. */
  refreshing: boolean;
  reload: (opts?: { refreshing?: boolean }) => Promise<void>;
};

export function errorMessage(err: unknown): string {
  if (err instanceof ApiError) return err.message;
  return OFFLINE_MESSAGE;
}

type Loaded<T> = { key: string; data?: T; error: string | null };

/**
 * Load something from the API when the screen mounts and whenever `key` changes, with reload for
 * pull to refresh and retry.
 */
export function useApi<T>(load: (api: ApiClient) => Promise<T>, key = ''): ApiState<T> {
  const api = useApiClient();
  const [loaded, setLoaded] = useState<Loaded<T> | null>(null);
  const [refreshing, setRefreshing] = useState(false);
  const loadRef = useRef(load);
  const live = useRef(true);

  useEffect(() => {
    loadRef.current = load;
  });

  useEffect(() => {
    live.current = true;
    return () => {
      live.current = false;
    };
  }, []);

  const run = useCallback(
    (forKey: string) =>
      loadRef.current(api).then(
        (data) => {
          if (live.current) setLoaded({ key: forKey, data, error: null });
        },
        (err: unknown) => {
          if (live.current) {
            setLoaded((prev) => ({
              key: forKey,
              data: prev?.key === forKey ? prev.data : undefined,
              error: errorMessage(err),
            }));
          }
        },
      ),
    [api],
  );

  useEffect(() => {
    void run(key);
  }, [run, key]);

  const reload = useCallback(
    async (opts?: { refreshing?: boolean }) => {
      if (opts?.refreshing) setRefreshing(true);
      try {
        await run(key);
      } finally {
        if (live.current) setRefreshing(false);
      }
    },
    [run, key],
  );

  const current = loaded?.key === key ? loaded : null;
  return {
    data: current?.data,
    error: current?.error ?? null,
    loading: current === null,
    refreshing,
    reload,
  };
}
