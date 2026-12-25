# Rescigo Customer — Android app

Thin Capacitor shell that opens https://rescigo.in/me/login (customer login).
Logged-in customers are redirected to /me automatically, so the app always shows
the latest live customer app without re-installing.

Build: GitHub → Actions → "Release Rescigo Customer APK (signed)" → Run workflow.
Uses the same 4 signing secrets as Rescigo Phone. Package id: `in.rescigo.customer`.
