# Rescigo Phone — Update Flow

## Two kinds of updates

| Change type                          | What ships              | Requires APK reinstall? |
|--------------------------------------|-------------------------|-------------------------|
| Backend API (Python)                 | Backend redeploy        | ❌ No                    |
| Companion **JS / CSS / UI**          | Backend redeploy        | ❌ No                    |
| Companion **native** (Kotlin, permissions, manifest, plugin methods) | New APK build           | ✅ Yes                   |

The Android APK is a **thin shell** — every launch it loads the JS
bundle from `https://rescigo.in/api/companion/`. That's the whole magic.

## Publishing a JS-only update

1. Edit files inside `/app/companion-android/src/` (or `index.html`,
    or `vite.config.js`).
2. Click **"Save to GitHub"** in Emergent.
3. GitHub Action **`companion-web`** automatically:
    - runs `yarn build`
    - copies `dist/` → `backend/static/companion/`
    - commits with `[skip ci]` and pushes back to `main`
4. **Redeploy the backend** (Emergent Deploy or `rescigo.in` redeploy button).
5. Operators close and re-open the Rescigo Phone app → they see the new UI.

**No APK rebuild. No reinstall. No app-store update.**

## Publishing a native update (rare)

1. Edit files inside `/app/companion-android/native/` (Kotlin) or the
    injection scripts / manifest additions / gradle patcher.
2. Save to GitHub.
3. GitHub Action **`companion-apk`** rebuilds the APK.
4. Download the APK artifact and reinstall on each phone (or ship via MDM).

## Publish locally (skip CI)

Rare — mostly for iterating without waiting for GitHub Actions:

```bash
bash /app/scripts/publish-companion.sh
git add backend/static/companion
git commit -m "companion: local publish"
# then Save to GitHub in Emergent + redeploy
```

## Troubleshooting

- **App shows an old UI after redeploy** → force-close the app on the phone
    (Recent apps → swipe up) and reopen. Android WebView caches HTML, but
    Capacitor picks up new assets on cold start.
- **App shows a white screen after install** → the phone has no network,
    or your DNS is blocking `rescigo.in`. The APK does not bundle a
    fallback web copy.
- **APK build fails** → open the failed GitHub Actions run, expand the red
    step, and share the log.
