# /findgps — Universal Live GPS Tracker for Superadmin

A superadmin-only live map that shows the real-time location of every logged-in staff member, partner, and actively-engaged customer across the ecosystem.
Pairs with a platform-wide location-permission requirement so no logged-in session can go "dark" on the map.

## Who it's for
- Superadmins who need a single pane to see where field staff, partners, and in-flight customers are at any moment — for dispatch, safety, auditing, and SOS response.
- Indirectly affects every logged-in user (staff, partner, customer), because enabling location becomes a precondition to use the app.

## Core features and experience
- A dedicated `/findgps` route, visible and reachable only to superadmins. Anyone else hitting the URL is redirected or shown "not authorized".
- A single live map (Leaflet) with colour-coded pins per role: field staff, partner user, customer-with-active-booking.
- Everyone currently logged in appears on the map. Customers appear only while they have at least one active booking or service request.
- Live cadence: each client sends its position every 30 seconds while the app/tab is open; the map refreshes on the same beat.
- Top bar on `/findgps`:
  - Search box: free-text match on name, phone, user ID, or linked SR/booking ID.
  - Role filter chips: All / Staff / Partner / Customer.
  - Online / Offline toggle: online = last ping within 2 minutes; offline = seen earlier today but not pinging now.
  - City / region filter (reverse-geocoded from last ping, cached).
  - Count badges per filter so the superadmin sees "48 online, 12 offline" at a glance.
- Click a pin or a row in the side list → opens a profile drawer: name, role, phone, last ping time, accuracy, current activity (shift / SR / booking), and buttons to open their full history/replay (reuses the existing 30-day trail + 60× replay already built for staff).
- History + replay parity: partners and customers get the same 30-day retention, trail, idle/moving segmentation, and replay already shipped for staff.
- Alerts strip (reused): stale pings, permission revoked mid-session, SOS triggers surface here.
- CSV export of the current filtered view (same pattern as existing live ops export).

### Mandatory location permission at login (all users)
- At login, every user — customer, partner, staff — is asked for browser/device location permission.
- If permission is denied or unavailable, login is hard-blocked with a clear screen: "Location access is required to use RISE. Enable location in your browser/device settings and try again." A retry button re-prompts.
- If permission is later revoked mid-session, the user is signed out at the next ping failure and must re-grant on next login.
- A short in-screen explainer tells users why: safety, dispatch, SOS, and compliance.

## User flow

Superadmin
1. Logs in → opens `/findgps` from the superadmin nav (also directly via URL).
2. Sees a full map with every eligible logged-in user pinned, plus a filter bar and a sortable side list.
3. Types a name/phone/ID or taps a role chip → map + list filter in place.
4. Clicks a pin → drawer with details, "Open history", "Open replay", "Call", "Message".
5. Exports the filtered view as CSV when needed.

Any logged-in user (staff / partner / customer)
1. Enters credentials and submits login.
2. Browser prompts for location permission.
3. On allow → login completes, a background ticker sends a position every 30 seconds while the app/tab is open.
4. On deny or unavailable → login is blocked with instructions to enable it; no partial access.
5. Customers additionally only appear on `/findgps` while they have at least one active booking/SR; outside that window their pings aren't shown even if they're logged in.

## UI/UX feel
- Mission-control, not consumer-cute: dark base canvas, high-contrast tiles, dense but calm. Matches the existing Live Operations aesthetic so superadmins don't context-switch.
- Role colour system: three distinct, accessible hues for staff / partner / customer, each with an "offline" desaturated variant. A legend chip stays visible.
- Filter bar is sticky at the top; side list is a scrollable column on the left; map takes the rest. Mobile collapses the list into a bottom sheet.
- Micro-animations: pin pulse when a new ping lands, soft fade when a user goes offline, 150 ms transitions on filter changes.
- The permission-required login screen is deliberately firm but friendly: large icon, one-sentence why, one primary action ("Enable location"), one secondary ("Learn more").
- No emoji; icon set from the existing Lucide library.

## Implementation phases

### Phase 1 — MVP (built now)
- `/findgps` route, superadmin-gated.
- Live map showing staff, partners, and customers-with-active-booking, each colour-coded.
- 30-second ping cadence from a shared client ticker that runs for every logged-in user.
- Filters: role chips, online/offline, free-text search (name / phone / ID / SR).
- Side list with counts, pin → drawer with details and links into the existing staff history + 60× replay (extended to work for partners and customers using the same trail data).
- CSV export of the current filtered view.
- Hard-block location permission at login for all user types, with a dedicated permission-required screen and mid-session revocation handling.
- 30-day history retention for partners and customers (same TTL rules as staff).

### Phase 2 — Operational depth (later)
- Geofences and zones with enter/leave alerts on `/findgps`.
- Proximity queries ("nearest 5 staff to this SR") directly from the map.
- Heatmap overlay (dwell density) toggle.
- Battery / signal / app-state badges per pin.
- Push notifications to superadmins for stale-ping, SOS, permission-revoked events.

### Phase 3 — Compliance, mobile, and intelligence (later)
- Native-grade background tracking for installed mobile app shells (vs tab-only today).
- Audit log + consent ledger: who granted/denied/revoked permission, when, from which device.
- Role-based scoped views (e.g., a regional ops lead sees only their city) alongside the superadmin global view.
- Anomaly detection: "staff off-route", "customer stationary too long post-pickup", "partner outside service area".
- Export API and webhooks for downstream BI / insurance / regulator reporting.

## Assumptions
- "All logged-in users" means authenticated web sessions through the existing React app; mobile-browser PWA counts, native apps are out of scope for Phase 1.
- Customers are considered "active" when at least one of their bookings/SRs is in an in-progress status; outside that window, their pings are stored (same retention) but hidden from `/findgps`.
- Partners' location is tracked at the individual user level (the person logged in), not an aggregate per partner org.
- Online vs offline threshold: last ping ≤ 2 minutes = online; otherwise offline (same session only — logged-out users don't appear).
- The 30-second cadence applies while the tab/app is in the foreground; backgrounded tabs may slow due to browser throttling and that is acceptable for Phase 1.
- The hard-block login applies to every role on every device. Users who physically cannot grant location (e.g., kiosk, broken GPS) cannot use the product in Phase 1; an exception/allow-list process is Phase 2+.
- Reverse-geocoding for city/region filter uses a lightweight cached lookup from the last known coordinates; occasional "Unknown" cells are acceptable.
- Existing staff history, idle/moving segmentation, and 60× replay are reused as-is and extended to the partner/customer collections without a redesign.
- No new third-party integrations are introduced for Phase 1; Leaflet, the existing GPS pings service, and Mongo TTL indexes carry the load.
- Superadmin-only access is enforced both in the frontend route guard and in every backend endpoint powering `/findgps`.
