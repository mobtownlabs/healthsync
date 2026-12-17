#!/usr/bin/env bash
# Build the Health Connect test writer with the Android SDK's own tools (API 35 has the Health
# Connect classes, so it needs no libraries and no Gradle).
#   health-writer/build.sh out/health-writer.apk
set -euo pipefail
HERE="$(cd "$(dirname "$0")" && pwd)"
APK="$(realpath -m "$1")"
TOOLS="$(find "$ANDROID_HOME/build-tools" -mindepth 1 -maxdepth 1 -name '3[5-9].*' | sort -V | tail -1)"
JAR="$ANDROID_HOME/platforms/android-35/android.jar"
WORK="$(mktemp -d)"
trap 'rm -rf "$WORK"' EXIT

javac -Xlint:-options -source 11 -target 11 -classpath "$JAR" -d "$WORK/classes" "$HERE/WriterActivity.java"
"$TOOLS/d8" --lib "$JAR" --min-api 34 --output "$WORK" "$WORK"/classes/ai/greenmountainsystems/healthsync/testwriter/*.class
"$TOOLS/aapt2" link -I "$JAR" --manifest "$HERE/AndroidManifest.xml" --min-sdk-version 34 --target-sdk-version 35 -o "$WORK/app.apk"
(cd "$WORK" && zip -q app.apk classes.dex)
mkdir -p "$(dirname "$APK")"
"$TOOLS/zipalign" -f 4 "$WORK/app.apk" "$APK"
keytool -genkeypair -keystore "$WORK/key" -storepass testonly -alias test -keyalg RSA -validity 30 -dname CN=test >/dev/null 2>&1
"$TOOLS/apksigner" sign --ks "$WORK/key" --ks-pass pass:testonly "$APK"
echo "Built $APK"
