import { router } from 'expo-router';
import { Platform, StyleSheet, View } from 'react-native';

import { AppText, Button, Card, Screen } from '@/components/ui';
import { HC_DATA_TYPES } from '@/health/catalog';
import { openHealthConnectSettings } from '@/health/service';
import { space } from '@/theme';

/**
 * Why healthsync reads each Health Connect data type. Health Connect opens this screen from its
 * permission dialog ("privacy policy") and from Android's permission usage settings, through the
 * intents in plugins/with-incoming-intents.js. It opens signed in or out.
 */
export default function HealthConnectPrivacyScreen() {
  return (
    <Screen
      title="Health Connect and your privacy"
      subtitle="healthsync only reads from Health Connect. It never writes, changes or deletes anything there."
    >
      <Card>
        <AppText variant="subheading">What healthsync does with it</AppText>
        <AppText>
          New records are sent to your own healthsync server over an encrypted connection, so your
          charts, home page, visit readout and Claude connector include them. Nothing is sold,
          shared with advertisers or used for anything else. You can download or delete everything
          from Profile at any time.
        </AppText>
        <AppText>
          healthsync reads the last 30 days when you connect (90 if you allow past data), then only
          what is new, when you open the app and about every 3 hours in the background if you allow
          it.
        </AppText>
      </Card>
      <Card>
        <AppText variant="subheading">What it reads and why</AppText>
        {HC_DATA_TYPES.map((t) => (
          <View key={t.recordType} style={styles.item}>
            <AppText bold>{t.label}</AppText>
            <AppText variant="small" tone="secondary">
              {t.reason}
            </AppText>
          </View>
        ))}
        <View style={styles.item}>
          <AppText bold>Past data</AppText>
          <AppText variant="small" tone="secondary">
            Up to 90 days from before you connected, so your charts start full.
          </AppText>
        </View>
        <View style={styles.item}>
          <AppText bold>Background access</AppText>
          <AppText variant="small" tone="secondary">
            Lets healthsync sync about every 3 hours without being opened.
          </AppText>
        </View>
      </Card>
      <Card>
        <AppText variant="subheading">Your choice</AppText>
        <AppText>
          Every type is optional. Allow only what you want, and change it any time in Health
          Connect. To stop syncing, tap Disconnect on the Connections screen.
        </AppText>
        <View style={styles.row}>
          <Button
            title="Privacy Policy"
            variant="secondary"
            onPress={() => router.push('/legal/privacy')}
          />
          {Platform.OS === 'android' ? (
            <Button
              title="Health Connect settings"
              variant="secondary"
              onPress={openHealthConnectSettings}
            />
          ) : null}
        </View>
      </Card>
    </Screen>
  );
}

const styles = StyleSheet.create({
  item: { gap: space.xs },
  row: { flexDirection: 'row', gap: space.sm, flexWrap: 'wrap' },
});
