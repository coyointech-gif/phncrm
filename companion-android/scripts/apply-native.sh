#!/usr/bin/env bash
# ============================================================
# apply-native.sh — Merge Rescigo Phone native Kotlin code +
# AndroidManifest edits into the freshly-generated `android/`
# project after `npx cap add android`.
#
# CI runs this from the companion-android directory:
#   ./scripts/apply-native.sh
# ============================================================
set -euo pipefail

ROOT="$(cd "$(dirname "$0")/.." && pwd)"
ANDROID="$ROOT/android"
NATIVE="$ROOT/native"
SCRIPTS="$ROOT/scripts"
APP_PKG="in.rescigo.phonecrm"

log() { printf "  %s\n" "$*"; }
die() { printf "!! %s\n" "$*" >&2; exit 1; }

[ -d "$ANDROID" ] || die "android/ not found — run 'npx cap add android' first"
[ -d "$NATIVE"  ] || die "native/ folder missing"
command -v python3 >/dev/null || die "python3 required"

echo "→ Rescigo native patch (target: $APP_PKG)"

# 0. Regenerate launcher icons from the master logo so any commit
#    that updates `native/res/rescigo_logo_master.jpg` picks up
#    automatically (no committed PNGs to keep in sync manually).
if [ -f "$NATIVE/res/rescigo_logo_master.jpg" ]; then
  log "Regenerating launcher icons from master logo"
  python3 -c "import PIL" 2>/dev/null || pip install --quiet Pillow >/dev/null
  python3 "$SCRIPTS/generate-icons.py"
fi

# 1. Kotlin sources ------------------------------------------------
JAVA_DIR="$ANDROID/app/src/main/java/${APP_PKG//./\/}"
mkdir -p "$JAVA_DIR"
log "Copying Kotlin sources into $JAVA_DIR"
cp -f "$NATIVE/RescigoPhonePlugin.kt"           "$JAVA_DIR/"
cp -f "$NATIVE/IncomingCallOverlayService.kt"   "$JAVA_DIR/"
cp -f "$NATIVE/RescigoCallScreeningService.kt"  "$JAVA_DIR/"
cp -f "$NATIVE/RescigoInCallService.kt"         "$JAVA_DIR/"
cp -f "$NATIVE/MainActivity.kt"                 "$JAVA_DIR/MainActivity.kt"

# Delete Capacitor's default template MainActivity(.java|.kt) if it
# sits in a different sub-package (we're replacing it with ours).
# Our MainActivity is Kotlin, so any Java template MainActivity (same or other package) must go.
find "$ANDROID/app/src/main/java" -name "MainActivity.java" -delete 2>/dev/null || true
find "$ANDROID/app/src/main/java" -name "MainActivity.kt" \
     -not -path "$JAVA_DIR/*" -delete 2>/dev/null || true

# 2. Resources -----------------------------------------------------
log "Copying overlay resources"
mkdir -p "$ANDROID/app/src/main/res/layout" \
          "$ANDROID/app/src/main/res/drawable" \
          "$ANDROID/app/src/main/res/xml"
cp -f "$NATIVE/res/layout/overlay_incoming.xml" \
      "$ANDROID/app/src/main/res/layout/"
cp -f "$NATIVE/res/drawable/overlay_bg.xml" \
      "$ANDROID/app/src/main/res/drawable/"
cp -f "$NATIVE/res/xml/rescigo_file_paths.xml" \
      "$ANDROID/app/src/main/res/xml/"

# 2b. Launcher icons (Iter 212) -----------------------------------
# Overwrite Capacitor's default ic_launcher.* with the Rescigo Health
# red-R glyph icon set + adaptive-icon layers. `generate-icons.py`
# builds these from the master JPG at build time.
log "Copying launcher icons (ic_launcher, adaptive)"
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

# 3. AndroidManifest patches --------------------------------------
MANIFEST="$ANDROID/app/src/main/AndroidManifest.xml"
[ -f "$MANIFEST" ] || die "AndroidManifest.xml missing at $MANIFEST"
if grep -q "READ_CALL_LOG" "$MANIFEST"; then
  log "AndroidManifest already patched — skip"
else
  log "Injecting permissions + service into AndroidManifest.xml"
  python3 "$SCRIPTS/merge-manifest.py" \
          "$MANIFEST" "$NATIVE/AndroidManifest.additions.xml"
fi

# 4. Gradle patches (Kotlin plugin + OkHttp + core-ktx) -----------
log "Patching Gradle files"
python3 "$SCRIPTS/patch-gradle.py" "$ANDROID" "$APP_PKG"

echo "✔ Native patch applied successfully."
