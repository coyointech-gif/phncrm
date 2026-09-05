#!/usr/bin/env bash
# ============================================================
# apply-native.sh — Rescigo WM Partner
# Merges the icons + manifest additions into the freshly-generated
# `android/` project after `npx cap add android`.
#
# Usage (from /app/staff-android):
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
APP_PKG="in.rescigo.wmpartner"

log()  { printf "  %s\n" "$*"; }
die()  { printf "!! %s\n" "$*" >&2; exit 1; }

[ -d "$ANDROID" ] || die "android/ not found — run 'npx cap add android' first"
[ -d "$NATIVE"  ] || die "native/ folder missing"
command -v python3 >/dev/null || die "python3 required"

echo "→ Rescigo WM Partner native patch (target: $APP_PKG)"

# 0. Regenerate launcher icons ------------------------------------
if [ -f "$NATIVE/res/rescigo_logo_master.jpg" ]; then
  log "Regenerating launcher icons from master logo"
  python3 -c "import PIL" 2>/dev/null || pip install --quiet Pillow >/dev/null
  python3 "$SCRIPTS/generate-icons.py"
fi

# 1. Kotlin source ------------------------------------------------
JAVA_DIR="$ANDROID/app/src/main/java/${APP_PKG//./\/}"
mkdir -p "$JAVA_DIR"
log "Copying MainActivity.kt into $JAVA_DIR"
cp -f "$NATIVE/MainActivity.kt" "$JAVA_DIR/"
# Delete Capacitor's default template MainActivity(.java|.kt) if it
# sits in a different sub-package.
find "$ANDROID/app/src/main/java" -name "MainActivity.java" \
     -not -path "$JAVA_DIR/*" -delete 2>/dev/null || true
find "$ANDROID/app/src/main/java" -name "MainActivity.kt" \
     -not -path "$JAVA_DIR/*" -delete 2>/dev/null || true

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
  log "Setting app_name = 'Rescigo WM Partner'"
  python3 - <<PY
import re, io
p = "$STRINGS"
s = io.open(p, encoding="utf-8").read()
s = re.sub(r'(<string\s+name="app_name">)([^<]*)(</string>)',
           r'\\1Rescigo WM Partner\\3', s)
s = re.sub(r'(<string\s+name="title_activity_main">)([^<]*)(</string>)',
           r'\\1Rescigo WM Partner\\3', s)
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

echo "✔ Rescigo WM Partner native patch applied."
