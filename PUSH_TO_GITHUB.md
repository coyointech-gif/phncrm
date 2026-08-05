# Push to GitHub — Companion APK Rebuild

**Purpose:** After changes to `/app/companion-android/**` or
`/app/.github/workflows/companion-apk.yml`, push the repo to GitHub so the
CI pipeline (Actions) can compile a fresh APK.

## One-time (already done)
- The GitHub Action lives at `.github/workflows/companion-apk.yml`.
- `yarn.lock` at `companion-android/yarn.lock` is committed so caching + `--frozen-lockfile` works.

## Every time you change the companion app

1. In the Emergent web UI, click **"Save to GitHub"** in the chat input.
   That's it — the platform pushes `main` to your linked GitHub repo.

2. GitHub Actions automatically runs the workflow when any file inside
   `companion-android/` changes. Watch progress at
   `https://github.com/<your-org>/<your-repo>/actions`.

3. When the run finishes (~4-6 min), download the APK artifact:
   - Actions → latest run → **rescigo-phone-debug-apk** → Download.
   - Or install via `adb install rescigo-phone-debug-apk-<sha>.apk`.

## Manual trigger (skip auto-detect)

If you edited files that don't match the workflow's `paths:` filter but
still want to rebuild:

- Actions tab → **Build Rescigo Phone Companion APK** → **Run workflow**
  → pick branch `main` → **Run workflow**.

## What ships in this build (iter 145)

- **6-digit passcode login** — operators enter their phone/email + the
  passcode set by an admin from Web · Phone CRM → Passcodes.
- **30-day JWT** — no re-login until the token expires.
- **Auto call-log sync** every 2 minutes to `/api/crm/phone/sync`.
- **Rescigo-branded dark UI** with animated splash, blurred glass card,
  and stat tiles for last-sync results.
- **Auto sign-out** when the backend returns 401 (passcode revoked /
  token expired).

## Troubleshooting

| CI error | Fix |
|---|---|
| `cache-dependency-path yarn.lock not resolved` | Ensure `companion-android/yarn.lock` is committed (already done). |
| `Node 20 deprecated` | Workflow now targets Node 22 + `setup-java@v5`. |
| `capacitor-plugin-call-log Not found` | This bad dep was removed from `package.json` — do not re-add. |
| `Could not resolve entry module 'index.html'` | Vite requires `companion-android/index.html`, already committed. |
| Gradle failure | Paste the log — issue is almost always in `native/` Kotlin or a permission missing from `AndroidManifest.xml`. |

## Local (rare — you don't usually need this)

```bash
cd /app/companion-android
yarn install
yarn build        # Vite → dist/
npx cap add android   # first time only, creates android/
npx cap sync android
cd android && ./gradlew assembleDebug
# APK at app/build/outputs/apk/debug/app-debug.apk
```
