// Config plugin: turn the intents MainActivity receives into links Expo Router can route.
//
// Shared files. "Open with" (ACTION_VIEW) carries the file in the intent's data, which React
// Native's Linking already reports, so Expo Router hands it to src/app/+native-intent.tsx. "Share"
// (ACTION_SEND) carries it in EXTRA_STREAM instead, which Linking never sees. This turns a shared
// file into the same VIEW intent before React Native reads it. The intent object is kept, so the
// read permission the sending app granted still applies. The intent filters themselves are in
// app.config.ts (android.intentFilters).
//
// Health Connect's privacy links. Health Connect opens the app with
// androidx.health.ACTION_SHOW_PERMISSIONS_RATIONALE (the privacy policy link in its permission
// dialog, Android 13 and earlier) or android.intent.action.VIEW_PERMISSION_USAGE (Android 14 and
// later, through the ViewPermissionUsageActivity alias). Neither carries a link, so both become a
// VIEW of healthsync://health-connect/privacy, the in-app screen that says why each type is read.
// The react-native-health-connect config plugin adds the intent filter and the alias.
//
// Both run in onCreate and onNewIntent. Nothing else changes.
const { withMainActivity } = require('expo/config-plugins');

const MARK = '// healthsync: incoming intents';

const HELPER = `
  ${MARK}
  private fun viewIncomingIntent(intent: android.content.Intent?) {
    if (intent == null) return
    if (intent.action == "androidx.health.ACTION_SHOW_PERMISSIONS_RATIONALE" ||
        intent.action == "android.intent.action.VIEW_PERMISSION_USAGE") {
      intent.action = android.content.Intent.ACTION_VIEW
      intent.data = android.net.Uri.parse("healthsync://health-connect/privacy")
      return
    }
    if (intent.action != android.content.Intent.ACTION_SEND) return
    @Suppress("DEPRECATION")
    val stream = intent.getParcelableExtra<android.net.Uri>(android.content.Intent.EXTRA_STREAM) ?: return
    intent.action = android.content.Intent.ACTION_VIEW
    intent.setDataAndType(stream, intent.type)
  }

  override fun onNewIntent(intent: android.content.Intent) {
    viewIncomingIntent(intent)
    super.onNewIntent(intent)
  }
`;

function addIncomingIntents(contents) {
  if (contents.includes(MARK)) return contents;
  if (contents.includes('override fun onNewIntent')) {
    throw new Error(
      'with-incoming-intents: MainActivity already overrides onNewIntent. Merge by hand.',
    );
  }
  const onCreate = /(override fun onCreate\([^)]*\)\s*\{)/;
  if (!onCreate.test(contents)) {
    throw new Error('with-incoming-intents: could not find onCreate in MainActivity.kt.');
  }
  const withCall = contents.replace(onCreate, '$1\n    viewIncomingIntent(intent)');
  // Add the helper and onNewIntent just inside the class body.
  return withCall.replace(/(class MainActivity\s*:\s*ReactActivity\(\)\s*\{)/, `$1\n${HELPER}`);
}

module.exports = function withIncomingIntents(config) {
  return withMainActivity(config, (mod) => {
    if (mod.modResults.language !== 'kt') {
      throw new Error('with-incoming-intents: expected a Kotlin MainActivity.');
    }
    mod.modResults.contents = addIncomingIntents(mod.modResults.contents);
    return mod;
  });
};

module.exports.addIncomingIntents = addIncomingIntents;
