import * as Linking from 'expo-linking';

import { unwrap } from '@/api/client';
import { useApi } from '@/api/useApi';
import { UploadList } from '@/components/lists';
import {
  AppText,
  Button,
  Card,
  EmptyState,
  ErrorBanner,
  Notice,
  Screen,
  SectionHeader,
} from '@/components/ui';
import { apiBaseUrl } from '@/config';
import { formatDateTime } from '@/lib/format';

/**
 * Upload history and what can be uploaded. Choosing and sending a file from the app is task
 * hs-kuc.10 (POST /api/v1/uploads already accepts it). Until then the website's Upload page does it.
 */
export default function UploadScreen() {
  const { data, error, loading, refreshing, reload } = useApi((a) =>
    unwrap(a.GET('/api/v1/uploads', { params: { query: { limit: 50 } } })),
  );
  const kinds = (data?.kinds ?? {}) as Record<string, string>;
  const logKinds = (data?.log_kinds ?? {}) as Record<string, string>;

  return (
    <Screen
      title="Upload"
      subtitle="Clarity CSV and PDF exports, and lab results as CSV."
      loading={loading && !data}
      refreshing={refreshing}
      onRefresh={() => reload({ refreshing: true })}
    >
      <Notice message="Uploading from the app is coming soon. For now, upload on the website." />
      <Button
        title="Open the website's Upload page"
        variant="secondary"
        onPress={() => void Linking.openURL(`${apiBaseUrl()}/upload`)}
      />
      {error ? <ErrorBanner message={error} onRetry={() => reload()} /> : null}
      {data ? (
        <>
          <Card>
            <AppText variant="subheading">What you can upload</AppText>
            {Object.values(kinds).map((label) => (
              <AppText key={label} variant="small">
                {`• ${label}`}
              </AppText>
            ))}
            <AppText variant="caption" tone="secondary">
              Up to {data.max_mb} MB per file.
              {data.latest_glucose_reading
                ? ` Latest glucose reading ${formatDateTime(data.latest_glucose_reading)}.`
                : ''}
            </AppText>
          </Card>
          <SectionHeader title="History" />
          {data.uploads.length ? (
            <UploadList uploads={data.uploads} kinds={{ ...logKinds, ...kinds }} />
          ) : (
            <EmptyState title="No uploads yet" />
          )}
        </>
      ) : null}
    </Screen>
  );
}
