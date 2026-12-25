# Rescigo — Google Play listing pack

Everything you need to publish the **Rescigo** customer app (package `in.rescigo.customer`) on Google Play.

| File | Use it for |
|---|---|
| `rescigo-customer-v<version>.aab` (from GitHub Releases) | Play Console → Release → **App bundle** |
| `icon-512.png` | Store listing → **App icon** (512 × 512) |
| `feature-graphic-1024x500.png` | Store listing → **Feature graphic** |
| `screenshot-1-login.png` … `screenshot-6-alerts.png` | Store listing → **Phone screenshots** (1080 × 1920) |
| `listing-en.md`, `listing-ml.md` | Store listing text (English default + Malayalam translation) |
| `data-safety.md` | App content → **Data safety** form answers |

Links you'll be asked for:
- Privacy policy: `https://rescigo.in/privacy`
- Account deletion: `https://rescigo.in/delete-account`
- Website: `https://rescigo.in` · Support email: `support@rescigo.in`

Phone alerts in the app need `customer-android/native/google-services.json` from your Firebase project
(Android app with package name `in.rescigo.customer`). Without it the build still works, just without phone alerts.
