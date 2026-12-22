#!/usr/bin/env bash
# Install a release build on a running emulator or phone and use it the way a person would first:
# open it, leave and come back, close and reopen it, and open the Health Connect privacy screen.
# Fails if the app crashes, freezes or does not show what it should.
#   scripts/android-launch-test.sh path/to/app.apk
set -euo pipefail
APK="$1"
APP=ai.greenmountainsystems.healthsync
OUT="${OUT:-launch-test}"
mkdir -p "$OUT"

fail() {
  echo "FAILED: $1"
  adb exec-out screencap -p > "$OUT/failed.png" || true
  adb logcat -d > "$OUT/logcat.txt" || true
  echo "--- crash log"
  adb logcat -b crash -d | tail -60
  exit 1
}

# Fail at once on a crash, so a restart by Android cannot hide it.
no_crash() {
  if adb logcat -b crash -d | grep -q "$APP"; then fail "the app crashed $1"; fi
  if adb logcat -d -s ActivityManager:E | grep -q "ANR in $APP"; then fail "the app froze $1"; fi
}

# The emulator's own launcher sometimes stops responding on a slow CI machine, and its dialog
# covers the app. It is not this app (no_crash catches an ANR in the app itself), so wait it out.
wait_out_other_app() { # wait_out_other_app "dumped ui xml"
  case "$1" in
    *"t responding"*) # isn't, written as isn&apos;t in the dump
      local bounds
      bounds=$(printf '%s' "$1" | grep -o 'text="Wait"[^>]*bounds="\[[0-9]*,[0-9]*\]\[[0-9]*,[0-9]*\]"' | grep -o '\[[0-9]*,[0-9]*\]\[[0-9]*,[0-9]*\]' | head -1)
      if [ -n "$bounds" ]; then
        set -- $(printf '%s' "$bounds" | tr '[],' '   ')
        echo "note: another app was not responding, tapping Wait"
        adb shell input tap $(( ($1 + $3) / 2 )) $(( ($2 + $4) / 2 ))
      fi
      ;;
  esac
}

shows() { # shows "text" "when"
  for _ in $(seq 30); do
    no_crash "$2"
    adb shell uiautomator dump /sdcard/ui.xml >/dev/null 2>&1 || true
    local ui
    ui=$(adb shell cat /sdcard/ui.xml 2>/dev/null || true)
    wait_out_other_app "$ui"
    if printf '%s' "$ui" | grep -q "$1"; then
      echo "ok: shows \"$1\" $2"
      return
    fi
    sleep 2
  done
  fail "\"$1\" did not appear $2"
}

open_app() { adb shell am start -W -n "$APP/.MainActivity" >/dev/null; }

adb uninstall "$APP" >/dev/null 2>&1 || true
adb install -r "$APK"
adb logcat -b all -c || true

open_app
shows "Sign in" "on first launch"
sleep 10 # startup work that runs after the first screen
no_crash "soon after first launch"

adb shell input keyevent KEYCODE_HOME
sleep 2
open_app
shows "Sign in" "after coming back"

adb shell am force-stop "$APP"
open_app
shows "Sign in" "after closing and reopening"

adb shell am start -W -a androidx.health.ACTION_SHOW_PERMISSIONS_RATIONALE -n "$APP/.MainActivity" >/dev/null
shows "Health Connect and your privacy" "from Health Connect's privacy link"
no_crash "by the end"
adb exec-out screencap -p > "$OUT/passed.png" || true
echo "PASSED"
