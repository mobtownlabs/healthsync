import { Stack, useLocalSearchParams } from 'expo-router';
import { useEffect, useState } from 'react';
import { StyleSheet, View } from 'react-native';

import type { LegalSection, LegalText } from '@/api/types';
import { AppText, ErrorBanner, Screen } from '@/components/ui';
import { apiBaseUrl, OFFLINE_LEGAL } from '@/config';
import { space } from '@/theme';

export type LegalDoc = 'terms' | 'privacy' | 'disclaimer';

export const LEGAL_TITLES: Record<LegalDoc, string> = {
  terms: 'Terms of Use',
  privacy: 'Privacy Policy',
  disclaimer: 'Disclaimer',
};

/** GET /api/v1/legal needs no token, so these pages open signed in or out. */
async function fetchLegal(): Promise<LegalText> {
  const res = await fetch(`${apiBaseUrl()}/api/v1/legal`, {
    headers: { Accept: 'application/json' },
  });
  if (!res.ok) throw new Error(String(res.status));
  return (await res.json()) as LegalText;
}

function Paragraphs({ items }: { items: LegalSection['paragraphs'] }) {
  return (
    <>
      {items.map((p, i) =>
        Array.isArray(p) ? (
          <View key={i} style={styles.list}>
            {p.map((li, j) => (
              <AppText key={j}>{`• ${li}`}</AppText>
            ))}
          </View>
        ) : (
          <AppText key={i}>{p}</AppText>
        ),
      )}
    </>
  );
}

export default function LegalScreen() {
  const params = useLocalSearchParams<{ doc?: string }>();
  const doc: LegalDoc =
    params.doc === 'privacy' || params.doc === 'disclaimer' ? params.doc : 'terms';
  const [text, setText] = useState<LegalText | null>(null);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    let live = true;
    fetchLegal()
      .then((t) => live && setText(t))
      .catch(() => live && setError(OFFLINE_LEGAL));
    return () => {
      live = false;
    };
  }, []);

  const sections: LegalSection[] =
    doc === 'disclaimer'
      ? [{ heading: '', paragraphs: text?.disclaimer ?? [] }]
      : ((doc === 'terms' ? text?.terms : text?.privacy) ?? []);

  return (
    <Screen title={LEGAL_TITLES[doc]} loading={!text && !error}>
      <Stack.Screen options={{ title: LEGAL_TITLES[doc] }} />
      {error ? <ErrorBanner message={error} /> : null}
      {text ? (
        <>
          <AppText variant="small" tone="secondary">
            Effective {text.effective_date}. Version {text.version}.
          </AppText>
          {sections.map((s, i) => (
            <View key={i} style={styles.section}>
              {s.heading ? <AppText variant="subheading">{s.heading}</AppText> : null}
              <Paragraphs items={s.paragraphs} />
            </View>
          ))}
        </>
      ) : null}
    </Screen>
  );
}

const styles = StyleSheet.create({
  section: { gap: space.sm, marginTop: space.md },
  list: { gap: space.xs, paddingLeft: space.sm },
});
