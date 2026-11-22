#!/usr/bin/env bash
# Build the Android APK, and prove afterwards that no secret went into it.
#
# The release page is public, so keys must never be compiled in. By default this
# clears any baked keys first, even if they happen to be in the environment.
# The voice model id is not a secret, so it is still baked and saved you typing it.
# Set SHACK_BAKE_KEYS=1 only when you deliberately want a private build with keys.
set -euo pipefail
cd "$(dirname "$0")"

if [ "${SHACK_BAKE_KEYS:-0}" = "1" ]; then
  echo "baking keys on purpose (private build)"
  python3 tools/bake_key.py
else
  env -u SHACK_BUILTIN_KEY -u FISH_AUDIO_API_KEY python3 tools/bake_key.py
fi

export JAVA_HOME=/usr/lib/jvm/java-17-openjdk-amd64
export PATH="$JAVA_HOME/bin:$PATH"
buildozer android debug "$@"

APK=$(ls -t bin/shack-*-debug.apk | head -1)
echo "checking $APK for secrets"
python3 tools/check_no_keys.py "$APK"
