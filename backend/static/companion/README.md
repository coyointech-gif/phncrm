# Rescigo Phone — Web Bundle

**Auto-managed by `.github/workflows/companion-web.yml`.**

This folder holds the compiled Vite output of `/app/companion-android/`.
FastAPI serves it at `/api/companion/*` (see `server.py`), and the
Android APK loads it remotely on every launch (see
`companion-android/capacitor.config.json` → `server.url`).

**When you change JS in `companion-android/src/`:**
1. Push to GitHub (`Save to GitHub`).
2. The `companion-web` workflow rebuilds and commits back to this folder.
3. Redeploy the backend.
4. Operators get the new UI on next app open — **no APK reinstall.**

**Local publish** (skip CI): `bash scripts/publish-companion.sh`.
