#!/usr/bin/env bash
# ============================================================
# apply-native.sh — Merge Rescigo Phone native Kotlin code +
# AndroidManifest edits into the freshly-generated `android/`
# project after `npx cap add android`.
#
# CI (see .github/workflows/companion-apk.yml) runs this script
# from the companion-android directory:
#
#   ./scripts/apply-native.sh
# ============================================================
set -euo pipefail

ROOT="$(cd "$(dirname "$0")/.." && pwd)"
ANDROID="$ROOT/android"
NATIVE="$ROOT/native"
APP_PKG="in.rescigo.phonecrm"

if [ ! -d "$ANDROID" ]; then
  echo "!! android/ not found — run 'npx cap add android' first" >&2
  exit 1
fi

echo "→ Rewriting applicationId + namespace to $APP_PKG"
JAVA_DIR="$ANDROID/app/src/main/java/${APP_PKG//./\/}"
mkdir -p "$JAVA_DIR"

# 1. Set applicationId + namespace in module gradle.
GRADLE="$ANDROID/app/build.gradle"
if grep -q "applicationId " "$GRADLE"; then
  sed -i -E "s|applicationId \"[^\"]+\"|applicationId \"$APP_PKG\"|" "$GRADLE"
fi
if grep -q "namespace " "$GRADLE"; then
  sed -i -E "s|namespace \"[^\"]+\"|namespace \"$APP_PKG\"|" "$GRADLE"
fi

# 2. Copy plugin + overlay service + patched MainActivity.
echo "→ Copying Kotlin sources into $JAVA_DIR"
cp -f "$NATIVE/RescigoPhonePlugin.kt"          "$JAVA_DIR/"
cp -f "$NATIVE/IncomingCallOverlayService.kt"  "$JAVA_DIR/"
cp -f "$NATIVE/MainActivity.kt"                "$JAVA_DIR/MainActivity.kt"

# Remove Capacitor's default template MainActivity (Java or Kotlin) if
# it lives in a different sub-package; we replace it with ours.
find "$ANDROID/app/src/main/java" -name "MainActivity.java" \
     -not -path "$JAVA_DIR/*" -delete || true
find "$ANDROID/app/src/main/java" -name "MainActivity.kt"   \
     -not -path "$JAVA_DIR/*" -delete || true

# 3. Copy overlay layout + drawable resources.
echo "→ Copying overlay resources"
mkdir -p "$ANDROID/app/src/main/res/layout" \
          "$ANDROID/app/src/main/res/drawable"
cp -f "$NATIVE/res/layout/overlay_incoming.xml" \
      "$ANDROID/app/src/main/res/layout/"
cp -f "$NATIVE/res/drawable/overlay_bg.xml" \
      "$ANDROID/app/src/main/res/drawable/"

# 4. Patch AndroidManifest.xml — insert permissions/queries/service.
MANIFEST="$ANDROID/app/src/main/AndroidManifest.xml"
if ! grep -q "READ_CALL_LOG" "$MANIFEST"; then
  echo "→ Injecting Rescigo permissions + service into AndroidManifest.xml"
  python3 "$NATIVE/../scripts/merge-manifest.py" "$MANIFEST" \
          "$NATIVE/AndroidManifest.additions.xml"
else
  echo "→ AndroidManifest already patched, skipping"
fi

# 5. Ensure Capacitor Kotlin support is enabled in root gradle.
ROOT_GRADLE="$ANDROID/build.gradle"
if ! grep -q "kotlin-android" "$ROOT_GRADLE" && \
   ! grep -q "kotlin-android" "$GRADLE"; then
  echo "→ Adding Kotlin gradle plugin to app/build.gradle"
  # Add classpath in root gradle
  sed -i -E "/classpath 'com.android.tools.build/a\\
        classpath \"org.jetbrains.kotlin:kotlin-gradle-plugin:1.9.24\"" "$ROOT_GRADLE"
  # Apply plugin in app gradle
  sed -i "1a apply plugin: 'kotlin-android'" "$GRADLE"
fi

# 6. Add OkHttp (used by IncomingCallOverlayService) if missing.
if ! grep -q "com.squareup.okhttp3" "$GRADLE"; then
  echo "→ Adding OkHttp dependency"
  sed -i -E "/^dependencies\s*\{/a\\
    implementation 'com.squareup.okhttp3:okhttp:4.12.0'" "$GRADLE"
fi

# 7. Ensure androidx.core Kotlin ext is present (already is via Capacitor,
#    but pin a safe version for ContextCompat).
if ! grep -q "androidx.core:core-ktx" "$GRADLE"; then
  echo "→ Adding androidx.core-ktx dependency"
  sed -i -E "/^dependencies\s*\{/a\\
    implementation 'androidx.core:core-ktx:1.13.1'" "$GRADLE"
fi

echo "✔ Native patch applied."
