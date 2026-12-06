import { Link, type Href } from 'expo-router';
import { StyleSheet, View } from 'react-native';

import { space } from '@/theme';

import { AppText } from './AppText';

/** A section title with an optional "See all" link to the full screen. */
export function SectionHeader({
  title,
  href,
  linkLabel = 'See all',
}: {
  title: string;
  href?: Href;
  linkLabel?: string;
}) {
  return (
    <View style={styles.row}>
      <AppText variant="heading" style={styles.title}>
        {title}
      </AppText>
      {href ? (
        <Link href={href} accessibilityLabel={`${linkLabel}, ${title}`} style={styles.link}>
          <AppText tone="link" variant="small" bold>
            {linkLabel}
          </AppText>
        </Link>
      ) : null}
    </View>
  );
}

const styles = StyleSheet.create({
  row: {
    flexDirection: 'row',
    alignItems: 'baseline',
    justifyContent: 'space-between',
    gap: space.md,
    marginTop: space.xl,
    marginBottom: space.sm,
  },
  title: { flexShrink: 1 },
  link: { paddingVertical: space.xs },
});
