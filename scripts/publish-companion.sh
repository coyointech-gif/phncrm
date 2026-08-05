#!/usr/bin/env bash
# ============================================================
# publish-companion.sh — build the Rescigo Phone web bundle
# and copy it into backend/static/companion/ so the FastAPI
# server can serve it at /api/companion/.
#
# Run locally after JS/CSS edits, then commit + Save to GitHub
# + redeploy. Operators get the new UI on next app open — no
# APK reinstall.
# ============================================================
set -euo pipefail

ROOT="$(cd "$(dirname "$0")/../.." && pwd)"
COMP="$ROOT/companion-android"
DEST="$ROOT/backend/static/companion"

echo "→ Building Vite bundle in $COMP"
cd "$COMP"
if [ ! -d node_modules ]; then yarn install --frozen-lockfile; fi
yarn build

echo "→ Publishing to $DEST"
mkdir -p "$DEST"
rm -rf "$DEST"/*
cp -r "$COMP/dist/"* "$DEST/"

echo "✔ Companion bundle published."
echo "  Now: commit → Save to GitHub → redeploy the backend."
echo "  APK reinstall NOT needed — operators get the new UI on next launch."
