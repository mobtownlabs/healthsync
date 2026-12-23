#!/usr/bin/env bash
# Use a simulator build of the app on an iPhone simulator, against a real server with made-up data.
#
#   scripts/ios-e2e/run.sh path/to/healthsync.app
#
# Run from apps/app on a Mac with Xcode. Boots the newest iPhone simulator the installed Xcode
# supports, starts scripts/android-e2e/server.py on port 8099 (the port the build was made for),
# runs the Maestro flow signed-in.yaml and checks the server's database, then enrols Face ID and
# runs passkeys.yaml, which prints one line starting BRANCH (see the app's README). The passkeys
# flow runs even when the first one fails, and the run fails if either does. The app must be built
# with EXPO_PUBLIC_API_URL=http://localhost:8099 and HEALTHSYNC_ALLOW_HTTP_FOR_TESTS=1.
# Screenshots, Maestro's output, the server's log and, on a failure, the screen and the app's log
# go to $OUT (ios-test by default). They are public in CI, so the data is made up.
set -euo pipefail

APP_PATH=${1:?usage: run.sh path/to/healthsync.app}
MAESTRO_VERSION=${MAESTRO_VERSION:-2.14.0}
export MAESTRO_CLI_NO_ANALYTICS=1 MAESTRO_CLI_ANALYSIS_NOTIFICATION_DISABLED=true
PORT=8099
OUT=${OUT:-ios-test}
mkdir -p "$OUT"
OUT=$(cd "$OUT" && pwd)
UDID=""
SERVER_PID=""
MATCH_PID=""

# shellcheck disable=SC2329 # run by the EXIT trap below
finish() {
  local status=$?
  if [[ $status -ne 0 && -n $UDID ]]; then
    xcrun simctl io "$UDID" screenshot "$OUT/failed.png" || true
    xcrun simctl spawn "$UDID" log show --last 10m --style compact \
      --predicate 'process == "healthsync"' >"$OUT/app.log" 2>&1 || true
  fi
  if [[ -n $MATCH_PID ]]; then
    kill "$MATCH_PID" 2>/dev/null || true
  fi
  if [[ -n $SERVER_PID ]]; then
    kill "$SERVER_PID" 2>/dev/null || true
    wait "$SERVER_PID" 2>/dev/null || true
  fi
  exit "$status"
}
trap finish EXIT

# The newest iPhone on the newest iOS runtime no newer than the SDK the app was built with.
SDK=$(xcrun --sdk iphonesimulator --show-sdk-version)
xcrun simctl list devices available -j >"$OUT/devices.json"
read -r UDID DEVICE < <(python3 -I -c '
import json, re, sys
sdk = tuple(int(n) for n in sys.argv[2].split("."))
found = []
for runtime, devices in json.load(open(sys.argv[1]))["devices"].items():
    m = re.search(r"\.iOS-(\d+)-(\d+)(?:-(\d+))?$", runtime)
    if not m:
        continue
    version = tuple(int(n or 0) for n in m.groups())
    if version[:2] > sdk[:2]:
        continue
    for i, d in enumerate(devices):
        if d.get("isAvailable") and d["name"].startswith("iPhone"):
            found.append((version, -i, d["udid"], d["name"] + " iOS " + ".".join(map(str, version))))
if not found:
    sys.exit("No available iPhone simulator for iOS " + sys.argv[2] + " or earlier.")
best = max(found)
print(best[2], best[3])
' "$OUT/devices.json" "$SDK") || true # an empty answer is caught below
[[ -n $UDID ]] || { echo "No iPhone simulator was chosen, see $OUT/devices.json."; exit 1; }
echo "Simulator: $DEVICE ($UDID), SDK $SDK"

xcrun simctl boot "$UDID" 2>/dev/null || true # already booted is fine
xcrun simctl bootstatus "$UDID" -b
xcrun simctl install "$UDID" "$APP_PATH"

python scripts/android-e2e/server.py --dir "$OUT/server" --port "$PORT" >"$OUT/server.log" 2>&1 &
SERVER_PID=$!
for _ in $(seq 120); do
  grep -q '^READY' "$OUT/server.log" && break
  kill -0 "$SERVER_PID" 2>/dev/null || { cat "$OUT/server.log"; echo "The test server stopped at start-up."; exit 1; }
  sleep 1
done
grep -q '^READY' "$OUT/server.log" || { cat "$OUT/server.log"; echo "The test server was not ready in 120 s."; exit 1; }
echo "Server ready on port $PORT"

if ! command -v maestro >/dev/null || [[ $(maestro --version 2>/dev/null | tail -1) != "$MAESTRO_VERSION" ]]; then
  curl -fsSL https://get.maestro.mobile.dev | MAESTRO_VERSION=$MAESTRO_VERSION bash
  export PATH="$HOME/.maestro/bin:$PATH"
fi
maestro --version

signed_in=0
maestro --device "$UDID" test scripts/ios-e2e/signed-in.yaml \
  --test-output-dir "$OUT/maestro" --debug-output "$OUT/maestro-debug" || signed_in=$?
if [[ $signed_in -eq 0 ]]; then
  python -I scripts/ios-e2e/check_server.py "$OUT/server" || signed_in=$?
fi
if [[ $signed_in -ne 0 ]]; then
  xcrun simctl io "$UDID" screenshot "$OUT/signed-in-failed.png" || true
fi

# Passkeys. Face ID is enrolled with the BiometricKit notification the simulator's Features menu
# sends, which has no simctl command of its own. Maestro cannot call xcrun, so a matching face is
# sent every 2 seconds while the flow runs; with no Face ID prompt on screen it does nothing.
# Every command and its output go to passkeys-simulator.txt.
sim_note() {
  echo "\$ $*" >>"$OUT/passkeys-simulator.txt"
  "$@" >>"$OUT/passkeys-simulator.txt" 2>&1 || echo "(exit $?)" >>"$OUT/passkeys-simulator.txt"
}
: >"$OUT/passkeys-simulator.txt"
sim_note xcrun simctl spawn "$UDID" notifyutil -s com.apple.BiometricKit.enrollmentChanged 1
sim_note xcrun simctl spawn "$UDID" notifyutil -p com.apple.BiometricKit.enrollmentChanged
sim_note xcrun simctl spawn "$UDID" notifyutil -g com.apple.BiometricKit.enrollmentChanged
STARTED=$(date +"%Y-%m-%d %H:%M:%S") # log show reads local time
(
  while true; do
    xcrun simctl spawn "$UDID" notifyutil -p com.apple.BiometricKit_Sim.pearl.match >/dev/null 2>&1 || true
    sleep 2
  done
) &
MATCH_PID=$!
echo "Face ID enrolled (see passkeys-simulator.txt), matching face sent every 2 s from $STARTED"

passkeys=0
maestro --device "$UDID" test scripts/ios-e2e/passkeys.yaml \
  --test-output-dir "$OUT/maestro-passkeys" --debug-output "$OUT/maestro-passkeys-debug" || passkeys=$?
kill "$MATCH_PID" 2>/dev/null || true
MATCH_PID=""
if [[ $passkeys -ne 0 ]]; then
  xcrun simctl io "$UDID" screenshot "$OUT/passkeys-failed.png" || true
fi
# What the system said about passkeys and Face ID while the flow ran.
xcrun simctl spawn "$UDID" log show --style compact --start "$STARTED" --predicate \
  'subsystem CONTAINS[c] "AuthenticationServices" OR subsystem CONTAINS[c] "webauthn" OR process CONTAINS[c] "Biometric" OR process CONTAINS[c] "AuthenticationServices" OR eventMessage CONTAINS[c] "passkey" OR eventMessage CONTAINS[c] "webauthn" OR eventMessage CONTAINS[c] "BiometricKit"' \
  >"$OUT/passkeys-system.log" 2>&1 || true
python -I scripts/ios-e2e/check_server.py passkeys "$OUT/server" "$OUT/maestro-passkeys" "$passkeys" \
  "$OUT/passkeys-outcome.json" || passkeys=1

if [[ $signed_in -ne 0 ]]; then
  echo "The signed-in flow or its server check failed (exit $signed_in)."
fi
exit $((signed_in || passkeys))
