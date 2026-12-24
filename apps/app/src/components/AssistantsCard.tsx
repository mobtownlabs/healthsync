import * as Clipboard from 'expo-clipboard';
import { useState } from 'react';
import { Pressable, StyleSheet, View } from 'react-native';

import type { Connections } from '@/api/types';
import { AppText, Button, Card, StatusLight } from '@/components/ui';
import { space, useTheme } from '@/theme';

/** The light's words: which assistants are connected, by name when the server knows them. */
export function assistantsLabel(claude: Connections['claude']): string {
  if (!claude.connected) return 'Not connected';
  return claude.assistants.length ? `Connected, ${claude.assistants.join(', ')}` : 'Connected';
}

/**
 * Connecting AI assistants to healthsync's MCP server: the address to copy and how to add it to each
 * assistant. The steps come from the server (healthsync.assistants), the same ones the website shows.
 */
export function AssistantsCard({ data }: { data: Connections }) {
  const theme = useTheme();
  const [copied, setCopied] = useState(false);
  // The first guide starts open until an assistant is connected.
  const [open, setOpen] = useState<string | null>(
    data.claude.connected ? null : (data.assistant_guides[0]?.name ?? null),
  );

  async function copy() {
    await Clipboard.setStringAsync(data.mcp_url);
    setCopied(true);
  }

  return (
    <Card>
      <View style={styles.head}>
        <AppText variant="subheading">AI assistants</AppText>
        <StatusLight
          level={data.claude.connected ? 'ok' : 'off'}
          label={assistantsLabel(data.claude)}
          prefix="AI assistants"
        />
      </View>
      <AppText variant="small" tone="secondary">
        healthsync works with Claude, ChatGPT, Gemini, Grok, Meta Muse and other AI assistants that
        support MCP connectors. Add this address to any of them, or to several.
      </AppText>
      <AppText selectable variant="small">
        {data.mcp_url}
      </AppText>
      <Button
        title={copied ? 'Copied' : 'Copy address'}
        variant="secondary"
        onPress={() => void copy()}
      />
      {data.assistant_guides.map((g) => {
        const shown = open === g.name;
        return (
          <View key={g.name} style={[styles.guide, { borderColor: theme.border }]}>
            <Pressable
              accessibilityRole="button"
              accessibilityState={{ expanded: shown }}
              onPress={() => setOpen(shown ? null : g.name)}
              style={styles.guideHead}
            >
              <AppText bold>{g.name}</AppText>
              <AppText tone="secondary">{shown ? '−' : '+'}</AppText>
            </Pressable>
            {shown ? (
              <View style={styles.steps}>
                {g.steps.map((step, i) => (
                  <AppText key={step} variant="small">
                    {`${i + 1}. ${step}`}
                  </AppText>
                ))}
                {g.note ? (
                  <AppText variant="caption" tone="secondary">
                    {g.note}
                  </AppText>
                ) : null}
              </View>
            ) : null}
          </View>
        );
      })}
    </Card>
  );
}

const styles = StyleSheet.create({
  head: {
    flexDirection: 'row',
    justifyContent: 'space-between',
    alignItems: 'center',
    flexWrap: 'wrap',
    gap: space.sm,
  },
  guide: { borderTopWidth: StyleSheet.hairlineWidth, paddingTop: space.sm },
  guideHead: {
    flexDirection: 'row',
    justifyContent: 'space-between',
    alignItems: 'center',
    minHeight: 44,
  },
  steps: { gap: space.xs, paddingBottom: space.sm },
});
