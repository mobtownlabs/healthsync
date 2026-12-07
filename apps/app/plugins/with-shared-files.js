// Config plugin: let Android's Share sheet send a CSV or PDF to healthsync.
//
// "Open with" (ACTION_VIEW) carries the file in the intent's data, which React Native's Linking
// already reports, so Expo Router hands it to src/app/+native-intent.tsx. "Share" (ACTION_SEND)
// carries it in EXTRA_STREAM instead, which Linking never sees. This turns a shared file into the
// same VIEW intent before React Native reads it, in onCreate and onNewIntent. The intent object is
// kept, so the read permission the sending app granted still applies. Nothing else changes.
//
// The intent filters themselves are in app.config.ts (android.intentFilters).
const { withMainActivity } = require('expo/config-plugins');

const MARK = '// healthsync: shared files';

const HELPER = `
  ${MARK}
  private fun viewSharedFile(intent: android.content.Intent?) {
    if (intent == null || intent.action != android.content.Intent.ACTION_SEND) return
    @Suppress("DEPRECATION")
    val stream = intent.getParcelableExtra<android.net.Uri>(android.content.Intent.EXTRA_STREAM) ?: return
    intent.action = android.content.Intent.ACTION_VIEW
    intent.setDataAndType(stream, intent.type)
  }

  override fun onNewIntent(intent: android.content.Intent) {
    viewSharedFile(intent)
    super.onNewIntent(intent)
  }
`;

function addSharedFiles(contents) {
  if (contents.includes(MARK)) return contents;
  if (contents.includes('override fun onNewIntent')) {
    throw new Error(
      'with-shared-files: MainActivity already overrides onNewIntent. Merge by hand.',
    );
  }
  const onCreate = /(override fun onCreate\([^)]*\)\s*\{)/;
  if (!onCreate.test(contents)) {
    throw new Error('with-shared-files: could not find onCreate in MainActivity.kt.');
  }
  const withCall = contents.replace(onCreate, '$1\n    viewSharedFile(intent)');
  // Add the helper and onNewIntent just inside the class body.
  return withCall.replace(/(class MainActivity\s*:\s*ReactActivity\(\)\s*\{)/, `$1\n${HELPER}`);
}

module.exports = function withSharedFiles(config) {
  return withMainActivity(config, (mod) => {
    if (mod.modResults.language !== 'kt') {
      throw new Error('with-shared-files: expected a Kotlin MainActivity.');
    }
    mod.modResults.contents = addSharedFiles(mod.modResults.contents);
    return mod;
  });
};

module.exports.addSharedFiles = addSharedFiles;
