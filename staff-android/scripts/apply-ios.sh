#!/usr/bin/env bash
# ============================================================
# apply-ios.sh — Rescigo WM Partner
# Copies the generated AppIcon set + patches Info.plist with the
# permissions the field-staff web app needs (GPS + camera).
# Run after `npx cap add ios`.
# ============================================================
set -euo pipefail

ROOT="$(cd "$(dirname "$0")/.." && pwd)"
IOS="$ROOT/ios/App"
NATIVE="$ROOT/native"

[ -d "$IOS" ] || { echo "!! ios/App not found — run 'npx cap add ios' first" >&2; exit 1; }
command -v python3 >/dev/null || { echo "!! python3 required" >&2; exit 1; }

echo "→ Rescigo WM Partner iOS patch"

# 0. Regenerate icons so the AppIcon set is fresh
python3 -c "import PIL" 2>/dev/null || pip install --quiet Pillow >/dev/null
python3 "$ROOT/scripts/generate-icons.py"

# 1. AppIcon.appiconset --------------------------------------------
DEST="$IOS/App/Assets.xcassets/AppIcon.appiconset"
rm -rf "$DEST"
mkdir -p "$DEST"
cp -f "$NATIVE/res/AppIcon.appiconset/"*.png "$DEST/"
cp -f "$NATIVE/res/AppIcon.appiconset/Contents.json" "$DEST/"
echo "  Copied 9-image AppIcon set"

# 2. Info.plist — display name + usage strings ---------------------
PLIST="$IOS/App/Info.plist"
[ -f "$PLIST" ] || { echo "!! Info.plist missing at $PLIST" >&2; exit 1; }
PLIST="$PLIST" python3 - <<'PY'
import os, plistlib
p = os.environ["PLIST"]
with open(p, "rb") as f: d = plistlib.load(f)
d["CFBundleDisplayName"] = "Rescigo WM Partner"
d["CFBundleName"]        = "Rescigo WM Partner"
d["NSLocationWhenInUseUsageDescription"] = (
    "Rescigo WM Partner uses your location to route the day's pickups "
    "and log stop-by-stop progress.")
d["NSLocationAlwaysAndWhenInUseUsageDescription"] = (
    "Continuous location keeps the CRM's live map accurate for your "
    "supervisor while you're on-duty. Location is only recorded during "
    "an active shift.")
d["NSCameraUsageDescription"] = (
    "Rescigo WM Partner uses the camera to scan customer bag QR codes "
    "and to attach proof-of-collection photos to each stop.")
d["UIBackgroundModes"] = sorted(set(
    (d.get("UIBackgroundModes") or []) + ["location", "fetch"]))
with open(p, "wb") as f: plistlib.dump(d, f)
print("  Patched Info.plist (display name + usage strings + background modes)")
PY

echo "✔ Rescigo WM Partner iOS patch applied."
