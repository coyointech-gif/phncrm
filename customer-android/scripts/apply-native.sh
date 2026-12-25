#!/usr/bin/env bash
# ============================================================
# apply-native.sh — Rescigo
# Merges the icons + manifest additions into the freshly-generated
# `android/` project after `npx cap add android`.
#
# Usage (from /app/customer-android):
#   yarn build
#   npx cap add android
#   ./scripts/apply-native.sh
#   cd android && ./gradlew assembleRelease
# ============================================================
set -euo pipefail

ROOT="$(cd "$(dirname "$0")/.." && pwd)"
ANDROID="$ROOT/android"
NATIVE="$ROOT/native"
SCRIPTS="$ROOT/scripts"
APP_PKG="in.rescigo.customer"

log()  { printf "  %s\n" "$*"; }
die()  { printf "!! %s\n" "$*" >&2; exit 1; }

[ -d "$ANDROID" ] || die "android/ not found — run 'npx cap add android' first"
[ -d "$NATIVE"  ] || die "native/ folder missing"
command -v python3 >/dev/null || die "python3 required"

echo "→ Rescigo native patch (target: $APP_PKG)"

# 0. Regenerate launcher icons ------------------------------------
if [ -f "$NATIVE/res/rescigo_logo_master.jpg" ]; then
  log "Regenerating launcher icons from master logo"
  python3 -c "import PIL" 2>/dev/null || pip install --quiet Pillow >/dev/null
  python3 "$SCRIPTS/generate-icons.py"
fi

# 1. Kotlin source ------------------------------------------------
# Capacitor's default MainActivity.java is already an empty subclass
# of BridgeActivity — exactly what our thin shell needs — so we ship
# it as-is. Adding a MainActivity.kt without the Kotlin gradle plugin
# breaks compilation with "duplicate class" errors, so we skip it.
# (The `native/MainActivity.kt` file is kept in the repo only as a
# reference for future customisation.)
JAVA_DIR="$ANDROID/app/src/main/java/${APP_PKG//./\/}"
log "Using Capacitor's default MainActivity.java in $JAVA_DIR"

# 2. Launcher icons ------------------------------------------------
log "Copying launcher icons (legacy + adaptive)"
mkdir -p "$ANDROID/app/src/main/res/drawable"
cp -f "$NATIVE/res/drawable/ic_launcher_background.xml" \
      "$ANDROID/app/src/main/res/drawable/"
for d in mdpi hdpi xhdpi xxhdpi xxxhdpi; do
  mkdir -p "$ANDROID/app/src/main/res/mipmap-$d"
  cp -f "$NATIVE/res/mipmap-$d/ic_launcher.png"            "$ANDROID/app/src/main/res/mipmap-$d/"
  cp -f "$NATIVE/res/mipmap-$d/ic_launcher_round.png"      "$ANDROID/app/src/main/res/mipmap-$d/"
  cp -f "$NATIVE/res/mipmap-$d/ic_launcher_foreground.png" "$ANDROID/app/src/main/res/mipmap-$d/"
done
mkdir -p "$ANDROID/app/src/main/res/mipmap-anydpi-v26"
cp -f "$NATIVE/res/mipmap-anydpi-v26/ic_launcher.xml" \
      "$ANDROID/app/src/main/res/mipmap-anydpi-v26/"
cp -f "$NATIVE/res/mipmap-anydpi-v26/ic_launcher_round.xml" \
      "$ANDROID/app/src/main/res/mipmap-anydpi-v26/"

# 3. AndroidManifest patch ----------------------------------------
MANIFEST="$ANDROID/app/src/main/AndroidManifest.xml"
[ -f "$MANIFEST" ] || die "AndroidManifest.xml missing at $MANIFEST"
if grep -q "ACCESS_FINE_LOCATION" "$MANIFEST"; then
  log "AndroidManifest already patched — skip"
else
  log "Injecting permissions into AndroidManifest.xml"
  python3 "$SCRIPTS/merge-manifest.py" \
          "$MANIFEST" "$NATIVE/AndroidManifest.additions.xml"
fi

# 4. Strings & theme colour ---------------------------------------
STRINGS="$ANDROID/app/src/main/res/values/strings.xml"
if [ -f "$STRINGS" ]; then
  log "Setting app_name = 'Rescigo'"
  python3 - <<PY
import re, io
p = "$STRINGS"
s = io.open(p, encoding="utf-8").read()
s = re.sub(r'(<string\s+name="app_name">)([^<]*)(</string>)',
           r'\\1Rescigo\\3', s)
s = re.sub(r'(<string\s+name="title_activity_main">)([^<]*)(</string>)',
           r'\\1Rescigo\\3', s)
io.open(p, "w", encoding="utf-8").write(s)
PY
fi

STYLES="$ANDROID/app/src/main/res/values/styles.xml"
if [ -f "$STYLES" ]; then
  log "Recolouring launch splash → brand red"
  python3 - <<PY
import io, re
p = "$STYLES"
s = io.open(p, encoding="utf-8").read()
# Set windowBackground to the launcher background drawable.
if 'android:windowBackground' not in s:
    s = s.replace('</style>', '  <item name="android:windowBackground">@drawable/ic_launcher_background</item>\\n  </style>', 1)
io.open(p, "w", encoding="utf-8").write(s)
PY
fi

# 5. Play Store: target Android 15 (API 35), keep the classic status bar --
VARS="$ANDROID/variables.gradle"
if [ -f "$VARS" ]; then
  log "Targeting Android 15 (API 35)"
  sed -i -E 's/compileSdkVersion = [0-9]+/compileSdkVersion = 35/; s/targetSdkVersion = [0-9]+/targetSdkVersion = 35/' "$VARS"
  # API 35 needs Android Gradle Plugin 8.7+ (older aapt2 can't read android-35)
  sed -i "s#com.android.tools.build:gradle:[0-9.]*#com.android.tools.build:gradle:8.7.3#" "$ANDROID/build.gradle"
  sed -i "s#gradle-[0-9.]*-all.zip#gradle-8.9-all.zip#" "$ANDROID/gradle/wrapper/gradle-wrapper.properties"
  grep -q suppressUnsupportedCompileSdk "$ANDROID/gradle.properties" || echo "android.suppressUnsupportedCompileSdk=35" >> "$ANDROID/gradle.properties"
fi
if [ -f "$STYLES" ] && ! grep -q windowOptOutEdgeToEdgeEnforcement "$STYLES"; then
  python3 - <<PY
import io
p = "$STYLES"
s = io.open(p, encoding="utf-8").read()
s = s.replace('</style>', '  <item name="android:windowOptOutEdgeToEdgeEnforcement" tools:targetApi="35">true</item>\\n  </style>')
if 'xmlns:tools' not in s:
    s = s.replace('<resources>', '<resources xmlns:tools="http://schemas.android.com/tools">', 1)
io.open(p, "w", encoding="utf-8").write(s)
PY
fi

# 6. Firebase config for phone alerts ------------------------------
if [ -f "$NATIVE/google-services.json" ]; then
  log "Adding Firebase google-services.json (phone alerts on)"
  cp -f "$NATIVE/google-services.json" "$ANDROID/app/google-services.json"
fi

echo "✔ Rescigo native patch applied."
