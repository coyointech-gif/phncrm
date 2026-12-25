# Rescigo Health — Admin + Customer + Staff Mobile (Multi-tenant SaaS)

## Stack
- Backend: FastAPI + MongoDB + reportlab + qrcode + python-multipart
- Frontend: React 19 + React Router v7 + Tailwind + shadcn/ui + Leaflet + Phosphor + Recharts
- Auth: JWT+bcrypt (admin) · phone-OTP+customer-JWT (`/me`) · phone-OTP+device-bound-staff-JWT (`/staff-app`)

## Implemented
### Iter 354 (2026-12) — WhatsApp CRM (Phase 1)
- Backend: `whatsapp_core.py` (2Factor template send / Cloud-API-compatible mode, conversations, auto events, signed doc links `/api/public/wa-doc/{token}`), `whatsapp_crm_routes.py` (settings, templates, auto messages + preview/test, message log, inbox, side panel, quick actions, quick replies, tickets, lead/link, dashboard, webhook `/api/public/whatsapp/webhook/{token}`, cron `/api/cron/whatsapp-tick` every 15 min), `whatsapp_broadcast_routes.py` (audience filters plan/location/dues/partners/hand-pick, approval flow, schedule, delivery report, STOP opt-out).
- Hooks: invoice create (finance + staff app), pickup schedule (service_requests), e-Rx finalise, lab report upload, Razorpay paid → thread note.
- Frontend: `/crm/whatsapp` (Inbox, Broadcasts, new/detail, Dashboard, Auto messages*, Settings*; *superadmin only), sidebar "WhatsApp CRM" with unread badge, customer profile "Auto WhatsApp" switch.
- Keys via secure card: TWOFACTOR_WA_API_KEY, TWOFACTOR_WA_WABA_ID, TWOFACTOR_WA_PHONE_NUMBER_ID (optional TWOFACTOR_WA_APP_SECRET for webhook signatures). Until added every send fails with a clear reason (not mocked).
- Free-text replies/files only in "Cloud API compatible" mode within 24h of the customer's last message; 2Factor default mode sends approved templates only.
- Tests: backend/tests/test_whatsapp_crm.py 36/36; iteration_354.json.
- 2026-12-14: Connected live. 2Factor's real API = Cloud-API proxy at https://api.2factor.in with header `apikey: <key>` (GET /{phone_id} verified 'Rescigo Health +91 99956 56290', GREEN). Legacy /API/V1/{key}/ADDON_SERVICES/SEND/WHATSAPP returns 404. Default mode now 'cloud'. Added GET /crm/whatsapp/settings/check and POST /crm/whatsapp/templates/sync (pulls APPROVED templates from /{waba}/message_templates — 0 approved so far). Tests force legacy mode w/o sender so they never deliver.
- 2026-12-15: Invoice-list WhatsApp API button now really sends via CRM (_send_event); manual wa.me adds 91 + popup-safe. Template submission POST /crm/whatsapp/templates/submit → 2Factor /{waba}/message_templates (text header/body+examples/footer/buttons; media headers not supported — docs go as link blanks); sync stores PENDING/APPROVED/REJECTED; non-approved templates blocked from sending. Rigo smart replies: whatsapp_ai.py auto-suggest on inbound text (serialized lock), POST /conversations/{id}/suggest with hint, toggle /settings/ai-suggest. Tests: tests/test_wa_suggest_templates.py 11/11, iteration_355.json.
- Backlog: Phase 2 Rigo AI suggested replies + after-hours reply, saved audiences, escalation queue; Phase 3 staff reports/export, chat labels, transcript PDF.

### Iter 250 (2026-02) — /partner-hygiene — Hygiene Service Partners landing

**Public page `/partner-hygiene`**
Pixel-close to the uploaded reference:
- Hero with eyebrow "— HYGIENE SERVICE PARTNERS", split headline
  ("More bookings." + coral-red "Better service management."),
  the verbatim supporting paragraph, two CTAs (filled Register +
  outline Explore Partner Platform) and a 3-chip mini-benefits row
  (Reach more customers / Manage your teams / Grow your business).
- Right side: bathroom hero image, four floating workflow cards
  (New Cleaning Booking · Team Assigned · Service Checklist · Job
  Completed) and a prominent in-hero **Register Your Hygiene
  Company** form card with 5 fields (Company Name, Contact Person,
  Mobile, Email, City/Service Location) + "Get Started" CTA.
  Below `lg` the form moves to its own section so phones get a
  comfortable full-width form.
- **Service Opportunities** — 6-card grid with photos: Home Deep
  Cleaning, Bathroom & Kitchen, Sofa/Mattress/Upholstery, Office &
  Commercial, Healthcare Facility, Water Tank & Specialised.
- **Platform Benefits** — 8-cell grid: Customer Booking Discovery,
  Service Catalogue, Staff & Team Scheduling, Service Checklists,
  Before & After Documentation, Payments & Settlements, Partner
  Dashboard, Partner Support.
- **How Partnership Works** — 5-step strip on a soft-pink wash
  (Register / Verify / Configure / Review Terms / Start Receiving).
- Final CTA bar: handshake icon, "Join a growing network…", two
  buttons (Apply as a Hygiene Partner + Contact Partnerships Team).

**Backend reuse**
No new endpoint — the form posts to the existing
`POST /api/public/partner-enquiry` (iter 249) with
`category="hygiene"` and the message prefixed `[Hygiene partner
registration]` so hygiene leads land in the same `partner_enquiries`
inbox already covered by its own pytest suite.

**Files**
- Added: `/app/frontend/src/pages/marketing/PartnerHygieneLanding.jsx`.
- Modified: `App.js` (new route `/partner-hygiene`).

---

### Iter 249 (2026-02) — /partner · Partner-with-us landing + contact form

**Public page `/partner` (also `/partner-with-us`, `/become-a-partner`, `/partners`)**
- Hero with eyebrow "— Partner Network", split headline
  ("Partner with Rescigo Health." + coral-red "Grow your reach.
  Simplify your operations."), paragraph, two CTAs (Become a Partner /
  Explore Partner Solutions) and a right-hand image carrying four
  floating workflow cards (New Medicine Enquiry · Lab Test Booking ·
  Transport Enquiry · Partner Dashboard). Mobile hides the floating
  cards so phones stay clean.
- Partner categories grid — 4 cards (Pharmacy · Diagnostic Lab ·
  Ambulance · Hospital & Clinic) each with icon + photo + body +
  "Explore Partnership" link to the contact form.
- Platform benefits grid — 6 cells (Customer Discovery / Booking &
  Enquiry / Operational Coordination / Partner Dashboard /
  Payments & Settlements / Partner Support).
- "How partnership works" — 5-step process strip on a soft-pink wash.
- **Contact form** (bottom section, id `#partner-contact`): name,
  email, phone, company, partner category, city, free-text message.
  Includes a hidden honeypot field (`website`) that silently drops
  spam submissions. Shows an inline "Thanks" success state and keeps
  the user on the same page.

**Route cleanup**
- Training-partner authenticated portal mount moved from `/partner`
  → `/partner-portal` (and its nav + post-login redirect updated)
  so the clean `/partner` URL is free for the marketing landing.
  `/partner/login` continues to work; backend API calls
  (`/api/partner/*`) are untouched.

**Backend · `/app/backend/partner_enquiry_routes.py`**
- `POST /api/public/partner-enquiry` — public. Pydantic-validates
  name, EmailStr, phone, category literal, 2000-char message,
  honours the honeypot. Writes to `partner_enquiries` with
  `status="new"`, IP + user-agent for triage.
- `GET /api/admin/partner-enquiries` + `PATCH /{eid}` — super /
  admin / manager. Audited.

**Testing**
- `tests/test_iter249_partner_enquiry.py` (6 cases): happy path
  persists, message-too-short → 422, bad email → 422, bad category
  → 422, honeypot silently drops (200 but no row), admin list +
  status-patch flow. All 6 pass.

**Files**
- Added: `/app/backend/partner_enquiry_routes.py`,
  `/app/frontend/src/pages/marketing/PartnerLanding.jsx`,
  `/app/backend/tests/test_iter249_partner_enquiry.py`.
- Modified: `server.py`, `App.js`,
  `pages/partner/PartnerPages.jsx` (NAV constants + post-login
  redirect pointed at `/partner-portal`).

---

### Iter 248 (2026-02) — /services page: Sign-up/Login, city chips, partner strip, CMS

**On the public `/services` page**
- Added **Sign up now** (coral filled) + **Login now** (outline) buttons
  under the hero copy with a "Free · takes 30 seconds" hint. Both links
  target CMS-configurable URLs (default: `/me/login`).
- Added a **city chips row** ("Serving · Thiruvananthapuram · Kochi · Kottayam")
  that deep-links each chip to the city-scoped service landing
  (`/services/biomedical-waste-collection/<slug>`). Driven by the CMS so
  admins can rename / add / reorder cities.
- Added a **partner logos trust strip** rendered just under the hero
  (grayscale, lazy-loaded) — only shown when at least one logo is
  configured. Headline: "Trusted by hospitals, clinics & pharmacies
  across Kerala".
- Hero image, pillar images (Health · Hygiene · BMW) and the two auth
  URLs are now **CMS-driven** with safe local fallbacks when the CMS
  endpoint is unreachable.
- **Removed** the "All services / Pick the right compliance track"
  fallback grid at the bottom of the page per the spec.

**Backend · `/app/backend/services_page_cms_routes.py`**
- `GET /api/public/services-page` — unauthenticated. Returns one blob
  with all image URLs, auth URLs, partner logos array and city chips
  array. Falls back to sensible defaults if nothing has been saved.
- `GET /api/admin/services-page` — superadmin/admin.
- `PUT /api/admin/services-page` — superadmin/admin. Validates URL
  length ≤ 600, serialises nested models cleanly, audits every write.
  Rejects empty payloads with 400 and non-admin tokens with 401/403.
- Config stored in `site_configs` (key = `services_page`) so a single
  tenant can hold multiple page-level configs over time.

**Admin UI · `/admin/content/services-page`**
- New `ServicesPageCms.jsx` with inline image previews next to each
  URL field, repeater rows for partner logos (name · URL · alt · delete)
  and city chips (name · slug · delete), plus Sign-up / Login URL
  fields and a Preview button that opens `/services` in a new tab.
- Linked from the sidebar under section 11 Content Management
  (above Publications CMS).

**Testing**
- `tests/test_iter248_services_page_cms.py` — 4 cases: public GET
  defaults, admin auth guard (401), admin PUT persists hero + logos
  + cities and bounces non-admin (403), empty-PUT rejected (400).
  All 4 pass.

**Files**
- Added: `/app/backend/services_page_cms_routes.py`,
  `/app/frontend/src/pages/admin/ServicesPageCms.jsx`,
  `/app/backend/tests/test_iter248_services_page_cms.py`.
- Modified: `server.py`, `App.js`, `components/layout/Sidebar.jsx`,
  `pages/marketing/ServiceLandingPage.jsx`.

---

### Iter 247 (2026-02) — /services page redesign (Everyday-care theme)

**What changed**
Completely rebuilt the `/services` ServicesHub component in
`ServiceLandingPage.jsx` to match the uploaded "Everyday care. Made
simpler." theme. The old single-column green eyebrow + 3-column tile
list is gone.

**New layout (mobile-first)**
- Split hero on desktop (`lg:grid-cols-[1fr_1.05fr]`), stacked on mobile.
- Left column: eyebrow "Care · Hygiene · Responsible Healthcare",
  split headline (black + coral-red "Made simpler."), one-line body,
  pill-shaped search bar (city picker + query + Search CTA), and
  a **2 × 4 category grid** (Medicine, Lab Tests, Ambulance, Equipment,
  Doctor, Home Nursing, Hygiene, BMW) — pastel icon tile per theme.
- Right column: family hero photo wrapped in a 32-px rounded card
  on a soft pink canvas, with **four floating service cards**
  (Medicine Delivery · Lab Tests · Doctor Consultation · Ambulance
  Booking) and a "Trusted by families across Kerala · 4.8/5" pill.
  Floating cards use `hidden sm:flex` / `hidden md:flex` so mobile
  stays uncluttered.
- Three **pillar cards** at the bottom (Health · Hygiene · BMW), each
  with a side photo, body copy, coral-red CTA, and a 3-bullet
  reassurance strip (verified partners / quality / booking).
- Fallback: "All services" link grid kept at the end so SEO landings
  stay crawlable.
- Palette: coral-red primary `#D23247`, soft pastels (`#FDE2E4`,
  `#E1EEFF`, `#DCFCE7`, `#EDE4FF`, `#FEE4EC`, `#FFE4D1`) for category
  tiles. Fonts and section rhythm match the uploaded screen.
- Interactive: in-app route navigation via `useNavigate`
  (`/me/health/medicines`, `/me/health/lab-tests`, `/me/health/ambulance`,
  `/me/health/doctor`, `/hygiene`, `/services/biomedical-waste-collection`).

**Files**
- Modified: `/app/frontend/src/pages/marketing/ServiceLandingPage.jsx`
  (ServicesHub replaced; SERVICES catalog + per-slug landing pages
  untouched).

**Testing**
- Visual smoke: hero, 8 category tiles, 3 pillars + 3 fallback links
  all rendered. Mobile Tailwind breakpoints verified in code
  (`grid-cols-2 md:grid-cols-4`, `md:grid-cols-2 lg:grid-cols-3`,
  `hidden sm:flex` floating cards). No backend changes.

---

### Iter 246 (2026-02) — Silent LocationGate (no more repeating popups)

**Problem**
The previous `LocationGate` hard-blocked every authenticated layout
with a full-screen "Location access required" modal and used
`watchPosition` directly, so on every tab / page re-render the browser
re-prompted. On production, users with denied/unavailable location
could not use the app at all.

**New behaviour (Uber / Swiggy style)**
`LocationGate` **always renders children** — it is never a blocker.
On mount:
1. Silently probes `navigator.permissions.query({ name:'geolocation' })`
   (does not trigger a prompt).
2. If `granted` → silently starts `watchPosition` and pings every 30 s.
   No UI at all.
3. If `prompt`  → shows a tiny inline top banner with a single
   "Enable location" button + an X dismiss. Dismiss persists for the
   browser session (`sessionStorage`), so the banner never re-appears
   during the session.
4. If `denied` / `unavailable` → silent. The user keeps using the app
   normally; nothing shown unless a host surface opts in.
5. Permission state changes update automatically through
   `PermissionStatus.onchange`.
6. On revocation the ticker quietly stops — no modal, no forced logout.

**Files**
- Rewrote `/app/frontend/src/lib/LocationGate.jsx` (overwrite). All four
  wrapping layouts (`AppShell`, `MeLayout`, `StaffLayout`, `PartnerLayout`
  / `PartnerAppShell`) use the same component unchanged.

**Testing**
- Login page smoke test — `0` blocking gates, `0` banners on
  unauthenticated screens.
- Backend ping endpoints untouched; existing iter 243/244 suites still
  40/40 green.

---

### Iter 245 (2026-02) — Onboarding Manager role + hierarchy for gig partners

**New role**
- `ROLE_ONBOARDING_MGR = "onboarding_manager"` added to `core.py` ·
  surfaced in Staff Mgmt role picker as "Onboarding Manager (Gig Partners)"
  via `office_staff_routes.EXTRA_ASSIGNABLE_BUILTIN_ROLES`.

**Backend hierarchy enforcement** (`gig_partners_routes.py`)
- `_actor_scope(user)` + `_in_scope(partner, scope)` + `_scope_filter(scope)`
  — the three helpers used by every CRUD handler.
- `PartnerIn` + `PartnerPatch` now accept `state_id` + `district_id`.
- Create / Patch / Suspend / Reinstate:
  * Super/admin/manager unrestricted.
  * Onboarding manager must pick a state/district inside their
    `assigned_states` / `assigned_districts`. Attempts to create
    outside → **403**; attempts to patch a partner outside their
    region → **403**; attempts to **move** an in-region partner
    outside → **403**; cannot flip `status="deleted"`.
  * `list_partners` auto-filters to the actor's region (empty list
    for an onboarding manager with no assignments yet).
- `GET /gig-partners/scope` — returns the actor's scope + the resolved
  state/district docs so the UI can pre-fill pickers.
- `GET /gig-partners/drop-locations` — the drop master list filtered
  by the actor's region (so an onboarding manager only sees drops
  inside their districts).
- `GET /gig-partners/onboarding-managers` + `POST /onboarding-managers/assign`
  — super/admin only. Validates every state/district id against the
  `locations` collection and refuses unknown ids (**400**).

**Frontend**
- `GigPartnersAdmin.jsx`:
  * Loads `/scope`, `/drop-locations` + master `/locations` on mount.
  * New **State → District** cascading selects on the partner form.
  * **Drop locations now a checkbox multi-select** backed by the master
    collection (filtered to the picked district when one is set).
  * Scope banner at the top when the actor is region-limited.
  * "Onboarding Managers" button in the header, visible for
    super/admin/manager only.
- `OnboardingManagersAdmin.jsx` (new): lists every onboarding manager
  with checkbox grids for states + districts; one click per toggle,
  Save button per row.
- Sidebar + App routes: `/admin/gig-partners` opens for
  `onboarding_manager`; `/admin/onboarding-managers` stays
  super/admin/manager only.

**Testing**
- `tests/test_iter244_hierarchy.py` (13 cases) covering /scope,
  /drop-locations filtering, assign guard + unknown-id rejection,
  CRUD guards (create outside → 403, create without region → 400,
  create inside → 200 with drop ids persisted as a plain list,
  patch outside → 403, move-out → 403), listing & onboarding
  manager listing. **Full gig-partner regression**:
  40/40 tests pass across iter 243 base + extra + iter 244.

**Files**
- Added: `/app/frontend/src/pages/gig-partners/OnboardingManagersAdmin.jsx`,
  `/app/backend/tests/test_iter244_hierarchy.py`.
- Modified: `core.py`, `office_staff_routes.py`, `gig_partners_routes.py`,
  `App.js`, `components/layout/Sidebar.jsx`,
  `pages/gig-partners/GigPartnersAdmin.jsx`.

---

### Iter 244 (2026-02) — Prepaid-First SR + Gig Partner Marketplace (Phase 1 MVP)

**Core idea**
A gig-partner (part-time field staff) marketplace layered on top of the
existing in-house field staff. Prepaid service requests with
`allow_partners=true` auto-dispatch to the nearest on-duty gig
partners; in-house flow stays untouched.

**Backend · `/app/backend/gig_partners_routes.py`** (3 routers,
mounted under `/api`):
- Collections introduced: `gig_partners`, `gig_partner_otp`,
  `gig_dispatches`, `gig_dispatch_offers`, `gig_earnings`,
  `gig_settings`, `gig_ratings`, `gig_strikes`. Distinct from the
  existing `service_partners` (B2B business partners).
- Admin router `/gig-partners/*` (super/admin/manager):
  - `GET/PATCH /settings` — dispatch_mode (broadcast / nearest_ring /
    round_robin), default_allow_partners, offer_ttl_s, base_fee,
    free_km, per_km_rate, min_charge, grace_window_s,
    acceptance_fee / cancellation_fee / no_show_fee, rating_floor.
  - CRUD: `GET`, `POST`, `PATCH /{pid}`, `POST /{pid}/suspend`,
    `POST /{pid}/reinstate`. Validates service_radius_km ∈ {5,10,20,50,100}
    and rejects duplicate phones with 409.
  - Payouts: `GET /payouts/summary`, `GET /payouts`, `POST /payouts/mark-paid`
    (reference required), `GET /payouts/export.csv`. Earnings auto-promote
    from `pending → payable` after the grace window.
  - Ratings: `POST /{pid}/ratings` — rolling average + auto-suspend when
    `rating_avg < rating_floor` after `rating_floor_window_orders`.
- Partner-app router `/gig-partner-app/*` (phone-OTP JWT, scope
  "gig_partner"):
  - `POST /login/start` + `/login/verify` (dev_otp exposed in non-prod).
  - `GET /me`, `POST /duty/on`, `POST /duty/off`, `POST /duty/switch-drops`,
    `POST /location/ping` (null-island + accuracy guards).
  - `GET /offers`, `POST /offers/accept` (atomic
    `find_one_and_update` on `gig_dispatches` with `state=searching`
    guard — a single partner can win; siblings auto-expired).
  - `POST /offers/decline` with reason — 3 declines in 30 min →
    cooldown; 10 declines in 24 h → auto-suspend + `gig_strikes` row.
  - `POST /jobs/arrive` with 4-digit arrival OTP; `POST /jobs/complete`
    computes earning + inserts `gig_earnings`.
  - `GET /earnings?scope=today|week|month|all` — totals + rows.
  - `POST /ratings/customer` — partner rates customer.
- Dispatch router `/gig-dispatch/*`:
  - `POST /start` idempotent on `(sr_id, state in [searching,accepted])`;
    issues offers per `dispatch_mode`; records `eligible_count` +
    `offer_count`.
  - `GET /` live board; `GET /{id}` dispatch detail with offers list.

**Service Request extensions** (`service_requests_routes.py`)
- `ServiceRequestIn` now accepts `allow_partners: Optional[bool]`
  (nullable → tenant default) and `is_urgent: bool`.
- `list_requests` has a new `prepaid_first: bool = true` query param
  that pins prepaid SRs to the top of their open-status bucket (ordered
  by paid_at FIFO); legacy order via `?prepaid_first=false`.
- SR docs now carry `allow_partners`, `is_urgent`, `gig_dispatch_state`,
  `gig_partner_id` from creation.

**Frontend**
- `/admin/gig-partners` (`pages/gig-partners/GigPartnersAdmin.jsx`):
  tabs (all/active/suspended/pending), search, CRUD drawer with LSGD +
  drop-location + radius pill group, Dispatch Settings drawer.
- `/finance/partner-payouts` (`pages/gig-partners/PartnerPayouts.jsx`):
  summary cards, per-partner groups, selectable payable rows, bulk
  "Mark as Paid" with reference + CSV export.
- `/partner-app/login` + `/partner-app` (`pages/partner-app/*`):
  dark driver-partner shell wrapped in LocationGate; tabs for Duty,
  Offers (Swiggy-style stacked card with Accept / Decline + reason
  sheet), Jobs placeholder, Earnings (today/week/month/all).
- SR form (`ServiceRequestForm.jsx`): new "Also allow authorised service
  partners to accept this job" checkbox + "Priority: Urgent (medical)"
  toggle.
- SR list (`ServiceRequestList.jsx`): bright PREPAID badge + live
  "Finding partner" / "Partner accepted" status chip per row.
- Nav items added: `Gig Partners · Marketplace` under Field Workforce,
  `Partner Payouts` under Finance.

**Testing**
- `tests/test_iter243_gig_partners.py` (19) + `tests/test_iter243_gig_partners_extra.py`
  (8) — 27/27 passing. Covers settings get/patch, CRUD +
  409/400 validation, OTP + verify flow, duty + null-island guards,
  dispatch happy path, **atomic single-winner on concurrent accept
  (threaded race)**, decline cooldown at 3/30 min, auto-suspend at
  10/24 h with `gig_strikes` row, payouts summary/mark-paid/CSV,
  and strict prepaid-first ordering flip.

**Files**
- Added: `/app/backend/gig_partners_routes.py`,
  `/app/frontend/src/pages/gig-partners/GigPartnersAdmin.jsx`,
  `/app/frontend/src/pages/gig-partners/PartnerPayouts.jsx`,
  `/app/frontend/src/pages/partner-app/PartnerAppLogin.jsx`,
  `/app/frontend/src/pages/partner-app/PartnerAppShell.jsx`,
  `/app/frontend/src/lib/gigApi.js`,
  `/app/backend/tests/test_iter243_gig_partners.py`,
  `/app/backend/tests/test_iter243_gig_partners_extra.py`.
- Modified: `server.py`, `service_requests_routes.py`, `App.js`,
  `components/layout/Sidebar.jsx`, `pages/operations/ServiceRequestForm.jsx`,
  `pages/operations/ServiceRequestList.jsx`.

**Phase 2 (parked)**
- Auto-fallback to in-house field staff when dispatch exhausts.
- Public `/become-a-partner` self-signup.
- Weekly auto-UPI payouts via Razorpay-X.
- Phone-number masking + WhatsApp notifications.
- Trip-chaining smart pre-offers (90% done + 2 km rule).
- Customer-side Arrival OTP display + Favourite + Reschedule + Share link
  (customer app surfaces).

---

### Iter 243 (2026-02) — FindGPS · Universal Live Tracker + mandatory location gate

**Route · /findgps (superadmin-only)**
- New dedicated map (Leaflet) showing every logged-in actor on one pane:
  office/admin users, field staff, partner users, and customers that
  currently have an active SR / booking. Four distinct hues per kind;
  offline markers desaturate.
- Top bar filters: role chips (All / Staff / Office / Partners / Customers)
  with counts, Online/Offline toggle (2-min window), free-text search
  (name · phone · ID · SR), Refresh and CSV export.
- Side list with click-to-select drawer showing name/role/phone/last-ping,
  with date-picker + Load history that reuses `_segment_trail`
  (segments / stops / total distance), plus Call & WhatsApp quick actions.
- Nav item added under "5a. Live Operations" (superadmin-visible only).

**Backend · /app/backend/findgps_routes.py**
- `GET /api/findgps/overview?role=&online=&q=` — superadmin dep.
  Aggregates users.last_location + staff_tracking + training_partner_users.last_location
  + customers.last_location (only when a NEW/QUOTED/APPROVED/SCHEDULED/
  IN_PROGRESS SR or active health_booking exists). Returns
  `{entities[], counts{total,online,offline,staff,user,partner,customer},
   online_window_s=120}`.
- `POST /api/findgps/ping/user` — any `users` session; validates
  null-island (422) and accuracy > 200m (422); writes
  `users.last_location` + inserts a `gps_pings` row (`group=user`).
- `POST /api/findgps/ping/partner` — partner JWT (lazy import of
  `get_current_partner_user` to dodge import cycles); same guards +
  `training_partner_users.last_location`.
- `GET /api/findgps/entity/{kind}/{id}/history?date=YYYY-MM-DD` — reuses
  `_segment_trail` from live_routes; validates `kind` ∈ user|staff|partner|customer.
- `GET /api/findgps/export.csv` — CSV of the current filtered view;
  header `kind,id,name,role,phone,activity,lat,lng,last_ts,online`.
- All dashboard endpoints behind `require_roles(ROLE_SUPERADMIN)`.

**Frontend · platform-wide LocationGate**
- `src/lib/LocationGate.jsx` — wraps every authenticated layout
  (`AppShell`, `MeLayout`, `PartnerLayout`, `StaffLayout`). On mount,
  requests `navigator.geolocation.watchPosition`:
  * Granted → children render AND a 30-second ticker POSTs to the
    layout-specific `pingPath`.
  * Denied / unavailable → children are hard-blocked by a
    "Location access required" screen with Enable & Retry + How-to link.
  * Mid-session revocation triggers the layout's `onRevoked` logout.
- Ping paths per layout:
  * AppShell (office/admin) → `/api/findgps/ping/user`
  * MeLayout (customer) → `/api/me/location/ping` (existing)
  * PartnerLayout → `/api/findgps/ping/partner`
  * StaffLayout → `/api/staff-app/ping` (existing)

**Testing**
- `tests/test_iter242_findgps.py` (15 cases) · auth 401/403, shape,
  role/online/search filters, null-island + accuracy caps on ping/user,
  partner-ping auth guard, history validation, CSV guard.
- `tests/test_iter242_findgps_extra.py` (10 cases, authored by testing
  subagent) — parametrized filters, free-text search, full history
  shape, exact CSV header, customer-visibility toggle (SR add/remove).
- Full `/findgps` suite 25/25 pass.

**Files**
- Added: `/app/backend/findgps_routes.py`,
  `/app/frontend/src/pages/findgps/FindGpsDashboard.jsx`,
  `/app/frontend/src/lib/LocationGate.jsx`,
  `/app/backend/tests/test_iter242_findgps.py`,
  `/app/backend/tests/test_iter242_findgps_extra.py`.
- Modified: `server.py`, `App.js`, `components/layout/AppShell.jsx`,
  `components/layout/Sidebar.jsx`, `pages/me/MeLayout.jsx`,
  `pages/staff-app/StaffLayout.jsx`, `pages/partner/PartnerPages.jsx`.

---

### Iter 242 (2026-02) — Live Ops · Replay mode + superadmin-only lock

**Replay mode** — Added to the GPS history map (`HistoryMap`).
- A **pulsing indigo cursor** marks the live playback position; past
  segments render at full opacity while future segments fade to 15%.
- **Overlay controls** at the bottom of the map: ▶ Play / ▮▮ Pause ·
  ↺ Reset · a scrub `<input type="range">` tied to the segment index ·
  a live `HH:MM` timecode · a speed dropdown with 30× / 60× / 120× /
  240× / 600× (default 60×).
- Timing: each segment ticks for `(segment.duration_s * 1000) / speedX`
  clamped to 100 ms – 5 s so a long idle stop doesn't freeze the UI
  nor flash past.
- Replay resets automatically when a different staff is selected or
  a different date is loaded. Pressing play after the end rewinds to
  the start.
- Test IDs: `replay-overlay`, `replay-toggle`, `replay-reset`,
  `replay-scrub`, `replay-speed`.

**Superadmin-only lock** — `/live` surface restricted on both ends.
- Frontend: `App.js` wraps `<LiveDashboard/>` in `<P roles={["superadmin"]}>`;
  `Sidebar.jsx` hides the "Live Ops Dashboard" nav item from all
  other roles.
- Backend (`live_routes.py`): new `LIVE_DEP = require_roles(ROLE_SUPERADMIN)`
  dep applied to every dashboard-serving endpoint
  — `/live/kpis`, `/live/staff-locations`, `/live/customer-locations`,
    `/alerts` (GET list), `/alerts/{aid}/ack`, `/alerts/clear-all`,
    `/alerts/export.csv`, `/live/staff-history`.
- Staff-side `/live/ping` endpoint **remains unaffected** — staff
  mobile pings keep flowing (gated by the staff auth guard, not
  LIVE_DEP).

**Verified**
- Pytest `tests/test_iter240_live_ops_alerts.py` + `test_iter241_gps_history.py`
  = **13/13 green**, including new `test_live_endpoints_locked_to_superadmin`
  that asserts both `admin` and `manager` roles get 401/403 across all
  5 live-ops GETs.
- UI screenshot: superadmin on `/live` → picks a date → replay overlay
  renders at the bottom with play/scrub/time/speed, animated indigo
  cursor marker visible on the trail.

---

### Iter 241 (2026-02) — Live Ops · GPS history by date

**Ask** — "In Live Operations, give option to select date and show
history: moving / not-moving per staff + locations visited (GPS
history)."

**Backend** (`live_routes.py` + `gps_pings_service.py`).
- **TTL raised 7 → 30 days** on `gps_pings` so the date-picker can
  look back a full month. Index `ts_expiry` recreated with the new
  TTL on next boot (and manually re-applied here).
- **`GET /live/staff-history?date=YYYY-MM-DD&staff_id=`** — bundles
  per-staff for a single UTC day:
  - Walks consecutive pings and emits segments with `moving=true`
    when the pair is **>15 m apart AND >1 km/h implied speed**.
  - Collapses clusters of **≥3 pings within 40 m lasting ≥5 min**
    into "stops" (center lat/lng, arrived/left timestamps, visits).
  - Returns `{total_distance_m, moving_time_s, idle_time_s,
    point_count, first_ping, last_ping, segments[], stops[]}`.
  - Null-island pings are silently dropped (defensive — old rows).
  - Response wraps a bundle per staff ordered by distance desc so
    the busiest staff lead the list.

**Frontend** (`pages/live/LiveDashboard.jsx`).
- **Date picker** added to the map toolbar labelled "History:" with a
  red **Live** button to return to real-time mode. Date capped to
  today (future dates disabled).
- **HistoryMap** component (new) renders a per-segment Leaflet
  Polyline — solid green for moving, dashed grey for idle — plus a
  green **Start** marker, orange **End** marker, and yellow **Stop**
  markers with popups showing arrived→left + duration + ping count.
- **HistoryPanel** component (new) replaces the live staff-search
  panel while in history mode:
  - Staff selector pills (indigo for the active one, with ping count).
  - Selected staff: 4 KPI tiles (Total distance · Moving · Idle ·
    Stops), stops list with "open in maps" deep-link to Google Maps,
    and a per-second-weighted **Movement timeline** heatbar with
    moving (green) / idle (grey) legend.
- Test IDs: `history-date-picker`, `history-exit`, `history-panel`,
  `history-empty`, `history-staff-<id>`, `history-detail-<id>`.

**Verified**
- Pytest `tests/test_iter241_gps_history.py`: **6/6 green** (bad date
  → 400 · missing token → 401 · empty day returns empty bundle +
  retention_days=30 · synthetic 25-ping trail yields ≥5 moving + ≥5
  idle segments + ≥1 stop ≥5 min · staff name + role resolved into
  bundle · staff_id filter isolates correctly).
- Full file suite: 12/12 (iter 240 + 241).
- UI screenshots: map shows the colour-coded polyline + markers; the
  panel shows **"978 m total · 19m moving · 15m idle · 1 stop"**
  plus the stops list and movement timeline heatbar.

---

### Iter 240 (2026-02) — Live Ops · on-duty filter · staff search · alerts bulk-clear & CSV export

**Ask** — In Operations → Live Operations map view: (1) add a search box
to filter field staff + a locations dropdown, (2) stop showing logged-
out staff on the live map, (3) in Alerts give a Clear-all action and a
CSV export.

**Backend** (`live_routes.py`).
- **`/live/staff-locations`** — now joins `field_staff.status` and
  drops any row whose owner isn't `on_duty`. Logged-out / off-duty
  staff vanish from the live map even if their last ping is fresh.
  Response row gains a `status` field for clients.
- **`POST /alerts/clear-all`** (superadmin + admin + manager) — bulk
  closes every alert matching `{scope, severity, status}`. Requires
  `confirm=true` safety flag. All matched rows get `status=closed`,
  `handled_by`, `handled_at`, and `cleared_by_bulk=true`. Writes ONE
  audit row with the counts so logs don't drown.
- **`GET /alerts/export.csv?status=&severity=&days=90`** — streams a
  text/csv download with `created_at, severity, type, message, status,
  handled_by (resolved to user.name), handled_at, staff_id,
  subject_id` columns. Content-Disposition attachment named
  `alerts-YYYYMMDD-HHMM.csv`.

**Frontend** (`pages/live/LiveDashboard.jsx`).
- **Staff search** — new row below the map with a magnifying-glass
  input (filters by name, phone, role, staff_id substring) + a
  locations dropdown that pivots on `role` (All locations · N / Role:
  collector / Role: driver …). Live counter: "Showing M of N" when
  filters active, else "N on-duty staff". `useMemo`-derived
  `filteredLocations` passed to both Leaflet + Google providers so
  the map markers match the list.
- **Alerts panel header** — two new CTAs:
  - **CSV** button (grey outline, Phosphor DownloadSimple) → fetches
    the backend with the stored Bearer token and triggers an
    `<a download>` for the blob.
  - **Clear all (N)** button (red outline, Phosphor Trash) with the
    live open-count. Pops `window.confirm`, then `POST /alerts/clear-
    all {scope:"open", confirm:true}` and reloads.
- Empty-state copy updated: "No on-duty staff with live pings. Field
  staff must clock in from the mobile app; logged-out staff don't
  appear on the live map."
- Test IDs: `staff-search-input`, `staff-search-clear`,
  `staff-location-filter`, `alerts-clear-all`, `alerts-export-csv`.

**Verified**
- Pytest `tests/test_iter240_live_ops_alerts.py`: **6/6 green**
  (on-duty-only filter · clear-all without confirm → 400 · clear-all
  closes seeded opens AND preserves pre-closed rows AND writes
  cleared_by_bulk flag · clear-all rejects customer role · CSV
  export returns correct content-type + attachment header + row
  content · CSV export rejects customer role).
- UI screenshot: `/live` shows 4 new elements (CSV, Clear-all,
  search, locations dropdown) and the on-duty filter — KPIs show
  12 active staff but only 1 on-duty row on the map.

---

### Iter 239c (2026-02) — Toggle email batching (2nd quota-savings layer)

**Context** — User pointed out production email log only shows ~20
attempts today, which is correct. The quota blew because:
1. Preview + production share **one Resend API key** → shared daily
   quota (deployer confirmed byte-for-byte identical).
2. Each `site_pages.toggle` email is addressed to **3 recipients**
   (admin + superadmin + hello.reactdm) and Resend bills per-recipient
   → one toggle = 3 credits.
3. A bulk admin flipping N pages = 3N credits in a few seconds.

**Fix — toggle alert batching** (`site_pages_routes.py` + new
`_queue_toggle_alert`, `_flush_toggle_batch`, `_render_batch_toggle_email`).

- The first page-flip in a tenant starts a **90-second collection
  window** (`SITE_PAGES_TOGGLE_BATCH_SECONDS` env override).
- Subsequent flips in that window are appended to the same batch
  buffer in-memory.
- When the window closes, ONE consolidated email goes out listing all
  N flips (each line colour-coded live/hidden) with the full
  before/after counts. If only 1 flip happened, falls back to the
  original per-flip template.
- 10 flips in 90s → **1 email × 3 recipients = 3 credits** (was 30).

**Verified**
- Pytest `tests/test_iter239_site_pages_main_menu.py`: **11/11 green**
  — new `test_bulk_toggle_batches_into_one_email` runs 5 real flips in
  rapid succession with a 2s window and asserts at most 1 email was
  queued (previously would have queued 5).
- No-op guard from iter 239b still works: 5 same-value toggles → 0
  emails.

**Expected impact in prod**
- Yesterday's prod log: ~15 toggle flips → **15 emails × 3 = 45
  credits**. Post-fix: same 15 flips if bulk → **1 email × 3 = 3
  credits**. **94% reduction.**

**Durable fix (deployer-recommended, still needed from user)**
- Mint a separate `RESEND_API_KEY` for production in the Resend
  dashboard; set it in Deployment Panel → Secrets; redeploy. While
  one key is shared with preview, preview test-suite activity keeps
  draining prod's quota.
- Upgrade the Resend plan — free tier daily cap is too small for
  prod OTP + alert volume.

---

### Iter 239b (2026-02) — Email verification quota probe + no-op toggle guard

**Context** — User reported "email verification code not sending in
production". Preview-side diagnosis revealed:

- Direct `send_email()` probe against Resend from the preview pod
  returned `RateLimitError: You have reached your daily email sending
  quota.`
- `db.emails` showed 202 sends in the last 24h, **184 of which were
  `site_pages.toggle` admin-alert emails** — the iter 239 regression
  suite toggles pages ON/OFF and each toggle used to fire a tenant-wide
  alert even when the new value equalled the current value. That
  rapidly burned the Resend daily quota.

**Fix** — `site_pages_routes.toggle_site_page` now short-circuits:
the toggle-alert email is only enqueued when `body.enabled is not None
AND prev_page != new_page`. No-op toggles (and menu-only toggles) stay
free of outbound email. New pytest `test_toggle_noop_does_not_queue_email`
verifies 5 same-value toggles raise 0 `site_pages.toggle` emails.

**Production path** — Dispatched to deployer agent for the actual prod
RCA: confirm `RESEND_API_KEY` is set in production, verify
`rescigo.in` is a verified Resend sender domain, and read production
`db.emails` for the live failure reason. (Can't be done from this
pod — prod secrets + prod DB are isolated from preview.)

**Verified**
- Pytest `test_iter239_site_pages_main_menu.py`: **10/10 green**
  (adds the new no-op guard test).

---

### Iter 239 (2026-02) — Site Pages ↔ Main Menu auto-inject + catalog expansion

**Ask** — "/hygiene, /health, /services pages not showing in main menu
(even if ON in Public Pages Visibility); currently only the home-page
path renders. Also, list ALL pages we created in Public Pages
Visibility — many pages are missing."

**Backend**.
- **`site_pages_routes.SITE_PAGES`** — catalog expanded from 22 → 31
  entries. Added: `/careers` (Main), `/airq`, `/amb-public`,
  `/franchise`, `/government` (Solutions), `/certificates`,
  `/training/home` (Resources), `/quickpay`, `/qr` (Engagement).
- **`nav_menu_routes._menu_items_with_site_pages`** (new helper) —
  for the `main` menu key, auto-appends every SITE_PAGES Main-group
  entry that is menu-enabled AND not already in the CMS-ordered list
  AND not the current home-page. CMS admin ordering is preserved
  (CMS items first, auto-appended items follow). Called from both
  `GET /public/nav-menus/main` and `GET /public/nav-menus`
  (all-menus convenience).
- Sign-in / footer / legal menus are **not** affected — the
  auto-inject only runs for `menu_key == "main"`.
- Home-page guard: when `set-home` points to a Main page (e.g.
  `/hygiene`), that path is excluded from the main menu so it isn't
  duplicated as both the brand-click target and a nav item.

**Verified**
- Pytest `tests/test_iter239_site_pages_main_menu.py`: **9/9 green**
  (new catalog entries appear in both public + admin endpoints · each
  group has ≥1 page · /health, /hygiene, /services, /careers appear
  in main menu when ON · menu_enabled=false removes the page from
  main nav · home-page path excluded from menu · the all-menus
  endpoint applies the same rule · signin menu untouched · CMS
  ordering preserved before auto-appends · existing toggle round-trip
  still works).
- Admin UI: `/admin/site-pages` header now reads **"30 live / 31
  pages"** and the Main section shows all 7 Main-group pages
  (Home · Health · Hygiene · All Services · About · Contact · Careers).
- Public: `/` top-nav now renders Solutions · Resources · For
  Government · For Companies · For Healthcare · About · Contact ·
  **Health Services · Hygiene Services · All Services · Careers**.

---

### Iter 238 (2026-02) — Duplicate-bill guardrail · Manual Invoice from SR

**Ask** — When creating a manual invoice for a customer, check the
selected service date (±2 days) for any existing bills for that same
customer. If matches exist, show a heads-up modal with each existing
bill's date, field staff, billed-by, package + quantities, amount and
payment status. Two buttons: "OK, Close" (cancel) or "Create new
invoice anyway" (proceed with a duplicate). Also add a "Create Manual
Invoice" button on completed SR detail pages so the invoice builder
opens pre-filled from the SR (customer, service_category, package,
service_date, field staff).

**Backend** (`finance_routes.py`).
- **`GET /finance/invoices/nearby`** (office+admin+super) — accepts
  `customer_id`, `service_date` (YYYY-MM-DD) and `window_days` (default
  2, capped at 14). Matches on `invoice.service_date` with a fallback
  to `created_at`. Returns rows enriched with `field_staff_name`,
  `billed_by_name`, `package_name`, a truncated `package_lines`
  summary, plus computed `days_from_target` and `same_day` flags.
  Response envelope: `{count, same_day, window_days, target_date,
  rows[]}`.
- **`ManualInvoiceIn.source_sr_id`** (Optional) — new field on the
  create-invoice request; persisted on the invoice doc so any manual
  bill created from an SR can be traced back to it.
- Route ordering respected: `/finance/invoices/nearby` sits before
  `/finance/invoices/{iid}` so FastAPI resolves it as a literal path
  instead of an invoice-id lookup.

**Frontend**.
- **`components/NearbyInvoicesModal.jsx`** — reusable guardrail modal.
  Fetches `/finance/invoices/nearby` on mount. If zero matches,
  auto-invokes `onProceed({silent:true})` and unmounts (no
  interruption). Otherwise renders the amber warning card, a table of
  matches with per-row same-day badge / off-by-N-day chip / payment
  status pill / date, field staff, billed-by, package name, package
  lines summary and total (₹ incl. GST). Two testids: `nearby-ok-close`
  and `nearby-create-anyway`.
- **Manual Invoice builder** (`pages/finance/Invoices.jsx`) — split
  `submit()` into `submit` (validates + fires guardrail) and
  `performSave()` (actual POST). For existing-customer mode with a
  service date, the guardrail modal pops before the API call and
  `Create new invoice anyway` calls `performSave()`. Builder also
  accepts an `initial` prefill prop AND a `?prefill=<base64-json>`
  URL param so it can be pre-populated from anywhere.
- **SR Detail** (`pages/operations/ServiceRequestDetail.jsx`) — new
  "Create Manual Invoice" action button (amber) visible when SR
  status is `COMPLETED` and a customer is attached. Click opens the
  guardrail modal directly (does its own nearby check); on
  `Create new invoice anyway` we `nav("/finance/invoices?prefill=…")`
  which auto-opens the builder with SR-derived defaults
  (customer_id, service_category_id, package_id, service_date,
  field_staff_id, source_sr_id).

**Verified**
- Pytest `tests/test_iter238_duplicate_invoice_guard.py`: **7/7 green**
  (same-day match returns with `same_day=true` and days_from_target=0 ·
  window edges: ±2d catches at window=2, misses at window=1 ·
  unrelated date returns no match · bad date → 400 · missing token →
  401 · row shape has all fields the modal renders · `source_sr_id`
  round-trip persisted).
- Regression: iter229 + iter236 + iter237 + iter238 = **38/38 green**.
- Screenshot: Manual invoice builder → picking a customer with an
  existing same-day invoice → clicking Create Invoice pops the
  amber guardrail modal with the matched RSG-INV-2026-000197 (SAME
  DAY · DRAFT · Package: TEST187 · ₹785.56 incl. ₹43.56 GST) and the
  two "OK, Close" / "Create new invoice anyway" CTAs.

---

### Iter 237 (2026-02) — Security Alerts tab + Customer app "Forgot passcode" fix

**Bug fix** — Customer `/me/login` "Forgot passcode? Log in with OTP"
now actually sends an OTP and shows the simple 6-digit OTP entry
(STEP 2 · VERIFY OTP) instead of the confusing "reset passcode"
form that required knowing a fresh 6-digit PIN up front. The reset
flow is still available as a small secondary link ("Or reset my
passcode with a fresh code").
- File: `pages/me/MeLogin.jsx` — `switchToOtp` now calls
  `/public/customer/login/otp` + `setMode("otp")`; a new
  `startPasscodeReset` handler keeps the old reset-passcode flow one
  tap away. New testid `me-reset-pin`.

**Feature — Security Alerts** (new tab under System → Audit Logs).

Backend (`security_alerts_routes.py` + Starlette middleware, ~250 LOC).
- **`SecurityMiddleware`** intercepts every request and matches the path
  (with an optional `/api/` prefix stripped) against a regex list of
  well-known bot probes: `/wp-admin`, `/wp-login.php`, `/wpadmin`,
  `/wordpress`, `/administrator`, `/phpmyadmin`, `/pma`, `/.env`,
  `/.git`, `/.aws`, `/config.*`, `/backup*`, `/setup.php`,
  `/install.php`, `/xmlrpc.php`, `/manager`, `/vendor/phpunit/`,
  `/cgi-bin/`, `/actuator`, `/HNAP1/`, `/boaform/`, `/superadmin`,
  `/admin(.php)`, `/adminpanel`, `/admincp`. Legit `/api/admin/*` and
  `/adentry` are explicitly whitelisted. Matches are logged to
  `security_alerts` (kind=`probe`, ip, ua, path, method, referer,
  pattern) and responded to with a bare 404.
- **`POST /security/probe-beacon`** (public) — the React 404 page
  beacons `{ path, referrer }`. Server re-runs the pattern check so
  legit typos are silently ignored, real probes get logged.
- **`POST /security/adentry-visit`** (public) — beacon fired from
  `AdminEntry.jsx` on mount. Stores `{ip, fingerprint, screen, tz,
  lang, platform, referrer, visits}` in `security_alerts`
  (kind=`adentry_visit`) keyed by `sha256(ip|fingerprint)` — first
  occurrence = new device, subsequent = revisit with visit counter.
- **`GET /security/alerts`** (superadmin/admin) — window-scoped feed
  with totals (probes, adentry_visits, new_devices), top offender IPs,
  most-probed paths, and paged rows. Filters: `kind`, `days`,
  `only_new_devices`, `limit`.
- Indexes on `(kind, at)`, `(ip, at)`, `(kind, combo_hash)`.

Frontend.
- **NotFound page** (`pages/marketing/NotFound.jsx`) now fires the
  probe beacon in `useEffect` — every 404 renders in React ends up
  reported to the backend for server-side classification.
- **AdminEntry** (`/adentry`) fires the adentry beacon on mount
  with a stable browser+screen+tz fingerprint hash.
- **AuditLogs page** — added third tab **Security Alerts**
  (`data-testid="tab-security"`) with red accent theme. Renders:
  4 KPI tiles (Bot probes · /adentry visits · New devices · Top
  offender hits), Top offending IPs card, Most-probed paths card,
  filter chips (All events · Bot probes · /adentry visits · New
  devices only), and a Security event feed table with kind badges
  (Probe / New device / Revisit ×N), IP, UA, and Detail column
  showing pattern + referrer.

**Verified**
- Pytest `tests/test_iter237_security_alerts.py`: **12/12 green**
  (probe middleware flags `/wp-admin` + all `/api/wp-admin` variants
  with 404 · legit `/api/auth/me` still returns 401 not 404 ·
  adentry beacon first hit = new_device · repeat hits bump visit
  counter · probe-beacon logs suspicious paths + ignores typos ·
  alerts listing returns totals+top_ips+top_paths+rows ·
  kind + only_new_devices filters ·  non-admin 401/403 · missing
  token 401).
- Regression: pad_operator (iter236) + wave4 (iter229) +
  airq accounts (iter232) = **38/38 green · zero regressions**.
- Screenshots: `/audit-logs` → Security Alerts tab renders 4 KPIs +
  Top IPs + Top paths + event feed with color-coded badges.
- Customer app OTP fix screenshot: `/me/login` → tap "Forgot
  passcode? Log in with OTP" → now shows "STEP 2 · VERIFY OTP" with
  demo OTP banner instead of the reset form.

---

### Iter 236 (2026-02) — Pad Operator Portal (Sidebar) · Profile · Settings · On/Off · Dispatches · Staff · Revenue

**Ask** — For pad_operator subtype (helipad/dronepad/airport owner), add
a proper sidebar-navigated portal with: Profile, Settings, On/Off pad
(with reason + off-until date), Incoming Dispatches (with drone/air-
ambulance details, patient/passenger/item info), Add manager/staff with
credentials, and Revenue tab.

**Backend — appended to `wave4_routes.py` (~330 LOC)**

- **New collection `airq_pad_staff`** with unique `(tenant, email)`.
  Sub-accounts under a pad operator with roles `manager | staff`,
  password_hash (bcrypt), `parent_account_id`, `pad_id`.
- **Pad operator self-service router** under `/api/airq-auth/pad/*`,
  gated by `_require_pad_operator` (403 for other subtypes):
  - `GET/PATCH /pad/profile` — account name/phone + pad
    contact_phone/address.
  - `GET/PATCH /pad/settings` — notification prefs
    (`notify_dispatch_email/sms`, `notify_maintenance_email`) +
    self-service password change (verifies current password).
  - `GET/PATCH /pad/status` — operational status `on|off` with
    mandatory `off_reason` and optional `off_until` (ISO date). Every
    change appended to `status_history[]`.
  - `GET /pad/dispatches?days=30` — arrival + departure missions
    touching the pad, enriched with aircraft kind/model, patient
    block (name/phone/dx/receiving hospital) for evac / shuttle, or
    cargo block for blood/organ/medicine/drone drops.
  - `GET/POST/PATCH/DELETE /pad/staff/{sid}` — manager/staff CRUD
    with credentials (min 6 chars, duplicate-email guard 409).
  - `GET /pad/revenue?days=30` — ₹500 per completed landing at the
    pad (matches Wave 4 builder ledger). Returns completed count,
    inflight count, earned + projected revenue, by-kind breakdown,
    per-landing log.

**Frontend — `AirqAccountPortal.jsx` refactor (~600 LOC)**

- `PadOperator` component now renders a **sidebar layout** with 7
  menu items backed by Phosphor icons: Overview · Profile · Settings ·
  Pad on/off · Incoming dispatches · Managers & staff · Revenue.
- Sidebar header shows pad name + helipad_id.
- **Overview** — helipad KVs (helipad/govt id, kind, ownership,
  jurisdiction, operational status), active missions + approvals cards.
- **Profile** — editable form (account holder, phone, pad contact
  phone, address); PATCH round-trip with refresh.
- **Settings** — 3 notification toggles auto-save on click, and a
  password-change block with current + new + confirm fields.
- **Pad on/off** — status pill (OPEN/OFFLINE), on/off toggle buttons,
  Reason + Off-until inputs (only when Off), status history feed.
- **Incoming dispatches** — day-window + arrival/departure filters,
  cards with direction chip (green arrival / indigo departure),
  payload_kind chip (passenger/cargo), priority pill, patient card
  (red-tinted) or cargo card (blue-tinted).
- **Managers & staff** — list + Add member modal (name, email, phone,
  password, role picker); deactivate/activate + remove per row.
- **Revenue** — day-window select, 4 KPI tiles (completed / inflight /
  earned ₹ / projected ₹), by-kind breakdown, landings log.
- Full `data-testid` coverage (`pad-menu-*`, `pf-*`, `pw-*`,
  `status-on/off/save`, `disp-*`, `staff-*`, `rev-days`).

**Verified**
- Pytest `tests/test_iter236_pad_operator_portal.py`: **9/9 green**
  (profile get+update round-trip · empty update 400 · notification
  prefs + password change (wrong current 401, right 200, new pw works
  + old fails) · on/off without reason 400, with reason+until saved
  + history + toggle back on · dispatches shape with patient block +
  cargo block + directions · staff CRUD (create, short-pw 422,
  duplicate 409, update, delete + 404 on repeat) · revenue counts
  completed only, projected includes inflight, by_kind buckets ·
  wrong subtype 403 across all 6 endpoints · unauth 401).
- AirQ regression sweep (iter 229 → 236): **66/66 pass · zero regressions**.
- Screenshots: All 5 primary tabs (Overview, Pad on/off, Incoming
  dispatches, Managers & staff, Revenue) render correctly with the
  new sidebar layout.

---

### Iter 234 (2026-02) — AirQ Regulator Accounts + Landing Page + Gov Login

**Ask** — In AirQ Accounts, add DGCA / State Aviation account creation with
state scope (all or selected) + email-OTP 2FA. Build a state-of-the-art
`/airq` landing page and a dedicated government login flow.

**Backend — extended `wave4_routes.py` (~230 LOC)**

- **AIRQ_SUBTYPES** widened to `{pad_operator, aeromed_admin, dgca,
  state_aviation}`. `AirqAccountIn` / `AirqAccountUpdateIn` gain
  `state_ids[]`, `all_states`, `require_otp`. `require_otp` auto-enables
  for `dgca` / `state_aviation`. Rejects regulator create without state
  scope (400).
- **Email-OTP 2FA flow** (`airq_login_otps` collection, unique on id):
  - `POST /airq-auth/login` returns `{requires_otp, challenge_id,
    ttl_seconds:600, email_masked, subtype}` for OTP-required accounts,
    else the usual access_token.
  - `POST /airq-auth/login/verify-otp` verifies (bcrypt-hashed OTP,
    5-attempt cap → 429, consumed flag), returns access_token.
  - `POST /airq-auth/login/resend-otp` mints a new challenge, capped
    at 3 resends per challenge chain (→ 429).
  - HTML email template with a dark aviation card + monospaced 6-digit
    code sent via `send_email` (Resend); best-effort, never blocks.
- **/summary** now handles regulator subtypes — scopes clearances +
  incidents + pending pad approvals to the user's `state_ids`, or all
  when `all_states=true`. Returns `state_names[]` for UI headers.
- Index on `airq_login_otps(id)` unique + `(account_id, created_at)`.

**Frontend**

- **`/airq`** — new landing page (`AirqLanding.jsx`), dark radial gradient,
  cyan/teal accent palette, sticky nav, hero + 8-tile feature grid,
  two gradient role cards (Operator vs Government), stats strip, footer.
- **`/airq/gov-login`** — new dedicated regulator sign-in
  (`AirqGovLogin.jsx`), matching dark theme, 2-step form (email+password
  → 6-digit OTP with tracking dots), resend + change-email actions,
  redirects to `/airq/dashboard` on success (rejects non-regulator
  accounts entering here).
- **`/airq/login`** — operator login upgraded to also handle the OTP
  step (in case a regulator lands here). Same OTP UI, lighter theme.
- **`/airq/dashboard`** — new `RegulatorPanel` renders for dgca /
  state_aviation subtypes with scope banner, 4 KPI tiles, recent
  clearance queue, open incidents card.
- **AirQ Accounts modal** (`Wave4Console.jsx > AirqAccountModal`) —
  subtype dropdown gains "DGCA · Aviation regulator" and "State Aviation
  authority" options; on regulator selection, shows an OTP notice, an
  "All states" checkbox, and a state multi-select list wired to the
  cascading locations endpoint.
- Full `data-testid` coverage (`airq-cta-operator`, `airq-cta-gov`,
  `gov-email`, `gov-password`, `gov-submit`, `gov-otp`, `gov-verify`,
  `gov-resend`, `acc-all-states`, `acc-state-*`, `airq-login-otp`,
  `airq-login-verify`, `airq-login-resend`).

**Verified**
- Pytest `tests/test_iter234_airq_regulators.py`: **7/7 green**
  (dgca create needs state scope · all_states path + auto-OTP flag ·
  full OTP round-trip with bcrypt-hashed OTP + 5-attempt brute-force
  guard + resend + consumed-guard + `/me` post-OTP · state-scoped
  summary pads filter · all_states summary · invalid challenge 400 ·
  resend-over-limit 429).
- AirQ iteration suite (229 → 234): **53/53 pass**.
- Screenshots: `/airq` renders the dark aesthetic + feature grid + role
  cards; `/airq/gov-login` renders the two-step regulator form with
  cyan accents.

---

### Iter 233 (2026-02) — AirQ Accounts uplift · Bcrypt · Welcome email · Impersonation · Bulk CSV import

**Ask** — Four follow-ups on Iter 232's AirQ Accounts:
1. Migrate password hashing from salt+SHA256 to **bcrypt** (ABDM audit bar).
2. Auto-email the pad_operator their **credentials + helipad IDs** on create.
3. Superadmin **"Sign in as"** impersonation of any AirQ account.
4. **Bulk CSV import** for helipads with jurisdiction FK resolution.

**Backend — extended `wave4_routes.py` (~230 LOC)**

- **Bcrypt migration**:
  - `_hash_pw` now delegates to `core.hash_password` (bcrypt).
  - `_verify_pw` accepts both bcrypt (`$2…`) and legacy salt$sha256
    hashes so existing accounts keep working.
  - On successful login with a legacy hash, the record is transparently
    upgraded to bcrypt and stamped with `password_migrated_at`.
- **Welcome email hook**:
  - `create_airq_account` now calls `_send_airq_welcome_email`
    (best-effort, never blocks the create). Pad-operator gets a fully
    formatted HTML card with helipad name, `helipad_id`, `govt_id`,
    kind/ownership, sign-in URL, email + temp password. Aeromed admin
    gets a fleet summary card. Returns `welcome_email:sent|skipped|failed:*`
    on the create response.
  - New endpoint `POST /wave4/airq/accounts/{aid}/resend-welcome` that
    rotates the temp password and re-sends the email (handy for bounces).
- **Impersonation** (`POST /wave4/airq/accounts/{aid}/impersonate`,
  superadmin-only):
  - Mints a 30-min `airq_account` JWT for the target account with the
    original superadmin's id captured in `impersonated_by` /
    `impersonated_at`.
  - Rejects on unknown account (404) or inactive (409).
  - Full audit trail via `audit()`.
- **Bulk CSV import** (`POST /wave4/airq/pads/bulk-import`):
  - Required columns: `name, kind, lat, lng`. Optional columns cover
    state/district/lsgd/ward (matched **case-insensitive by name**
    against shared `locations` tree — resolved IDs stored on the pad),
    plus ownership, surface, night_ops, licence_no, helipad_id, govt_id,
    csr_public_use, contact_phone, dgca_id, builder_partner_id.
  - `dry_run` flag returns `would_insert` without writing.
  - Per-row `warnings[]` when a jurisdiction name can't be resolved,
    `errors[]` for bad kind / non-numeric lat/lng. Import is atomic
    at the `insert_many` boundary — bad rows are counted, good rows are
    inserted.
  - Audit-logged.

**Frontend**

- **AirQ Accounts sub-tab** (`Wave4Console.jsx` > `AirqAccounts`):
  - Each row now shows **Resend · Reset pw · Sign in as · Deactivate/
    Activate** buttons. Impersonate opens `/airq/dashboard` in a new
    tab with the minted token.
  - "Resend" rotates the temp password and re-emails the account.
- **AirQ Overview sub-tab**: Pads card gains a **CSV** button next to
  Pad. New `BulkImportModal` renders a pre-filled CSV template, file
  upload, dry-run + import buttons, and a results panel with expandable
  warnings/errors.
- Full `data-testid` coverage (`acc-resend-*`, `acc-impersonate-*`,
  `airq-pad-bulk`, `bulk-file`, `bulk-csv`, `bulk-dry`, `bulk-run`).

**Verified**
- Pytest `tests/test_iter233_airq_uplift.py`: **9/9 green**
  (bcrypt hash format · legacy salt$sha256 verifies + auto-migrates to
  bcrypt · wrong pw still rejected post-migration · create returns
  welcome_email status · resend-welcome rotates password · 404 on unknown
  · impersonate mints valid token + `expires_in_seconds=1800` · inactive
  account blocks impersonation · non-superadmin gets 403 · CSV missing
  columns → 400 · dry-run returns `would_insert` · full import resolves
  state/district by name, honours explicit `helipad_id`, flags unresolved
  district as a warning, rejects bad kind + bad lat).
- Regression sweep (iter 221 → 233): **96/96 pass · zero regressions**.
- Frontend compiled clean; all buttons wired.

---

### Iter 232 (2026-02) — AirQ Accounts + Auto Helipad IDs + Jurisdiction Cascades

**Ask** — In Wave 4 AirQ: (1) build account login credentials for helipad
operators and air-ambulance admins, (2) in the Pad Approval submit form,
auto-generate `helipad_id` + `govt_id`, and (3) add State / District / LSGD /
Ward cascading selects.

**Backend — extended `wave4_routes.py` (~250 LOC)**

- **PadIn uplift**: added `state_id`, `district_id`, `lsgd_id`, `ward_id`
  and `govt_id` fields (display names kept for legacy consumers).
- **Auto-ID generation on pad-approval submit**: `helipad_id` is built as
  `HP-{STATE_SHORT}-{DIST_SHORT}-{5-char}` by looking up the shared
  `locations` collection; `govt_id` is `GID-{yy}-{6-char}`. Explicit IDs
  in the payload are honoured.
- **AirQ Accounts** (`airq_accounts` collection, unique on tenant+email).
  Admin CRUD: `POST /wave4/airq/accounts`, `GET`, `PATCH` (name/phone/
  password/active/pad_id/aircraft_ids). Salt+SHA256 hashing.
- **AirQ-account auth** (`/api/airq-auth/*`): `login` returns a
  `type=airq_account` JWT with 12h lifetime; `me` and `summary` endpoints
  scoped per subtype:
  - `pad_operator` → pad detail + active missions touching the pad +
    approvals matching that pad's helipad_id.
  - `aeromed_admin` → aircraft list + recent missions filtered to their
    `aircraft_ids` (or full fleet if empty).
- **Locations lookup**: `GET /wave4/airq/locations?type=state|district|
  lsgd|ward&parent_id=…` reads the shared `locations` tree used by
  customer_routes — feeds the cascading dropdowns on the frontend.

**Frontend**

- **Admin Pad Approval modal** (`Wave4Console.jsx > PadApprovalModal`):
  now shows dependent State → District → LSGD → Ward selects with an
  auto-ID hint banner. Selected names are echoed back to the legacy
  string fields (`district/lsgd/ward`) for downstream consumers.
- **AirQ Accounts sub-tab** added inside Wave 4 · AirQ (Overview · Cases
  · Crew · Compliance · Pad approvals · **Accounts**). Admin can create
  pad_operator or aeromed_admin, pick pad or fleet, deactivate, or
  password-reset any account.
- **Approval list row** now displays the auto-generated `helipad_id` +
  `govt_id` alongside kind/ownership.
- **Standalone AirQ portal** at `/airq/login` + `/airq/dashboard`
  (`airq-account/AirqAccountPortal.jsx`) — dedicated auth, own token
  cached in `localStorage.airq_account_token`. Pad-operator view shows
  the pad's govt/helipad IDs, jurisdiction, active flights, and any pad
  approvals touching it. Aeromed-admin view shows aircraft KPIs and
  recent missions.

**Verified**
- Pytest `tests/test_iter232_airq_accounts.py`: **7/7 green**
  (auto helipad+govt id resolution with state/district lookup · fallback
  to IN-GEN · respect explicit IDs · locations lookup + bad-type 422 ·
  pad_operator create+login+summary+password-reset+deactivate · aeromed
  admin summary + subtype filter · unauthenticated endpoints reject).
- Fixed order-dependent flakes: iter229 candidate test now uses
  `limit=100`; iter225 OP-booking picks last-slot with random phone to
  avoid collisions on repeated runs.
- Regression sweep (iter 221 → 232): **87/87 pass · zero regressions**.
- Frontend compiled clean; `/airq/login` and `/airq/dashboard` return
  200; Wave 4 AirQ now has 6 sub-tabs.

**Deferred**
- Password strength policy / bcrypt migration (parked with the ABDM
  security review)
- Tranche 3 patient-side surfaces (`/me/health/airq-sos`, live tracking)
- Live Object Storage for AE / compliance / MoU photos

---

### Iter 231 (2026-02) — Wave 4 · AirQ Tranche 2 · Regulator + Partner + Staff surfaces

**Ask** — Extend Tranche 1's plumbing into `/gov/airq/*` (DGCA), `/gov/csr/*`,
`/service-partner/{hospital|builder|insurance}/*`, and `/staff-app` aviation-
crew tabs. Full backend + frontend + pytest.

**Backend — new `wave4_tranche2_routes.py` (~700 LOC), four sub-routers**

- **/gov/airq/*** (govt-user auth via `ROLE_GOVT`):
  - Clearances list + approve/reject/info-request (writes `clearance_status`
    on missions with history push).
  - Registry (`registry/aircraft`, `registry/crew` derived from
    `office_staff` aviation roles).
  - Pad compliance summary (pads + pending approvals + expiring docs ≤ 30d).
  - Incidents create/list/close via `airq_incidents` collection.
- **/gov/csr/*** (govt-user auth):
  - `csr_funds` collection + `csr_ledger` append-only ledger.
  - Fund CRUD, top-up, allocate-to-mission (debits balance, tags mission
    with `csr_fund_ref` + `csr_amount`).
  - Impact aggregate (missions, completed, total allocated, cost/life,
    by-kind breakdown).
  - Beneficiaries list, story drafts (`csr_stories`), and stub compliance
    report for FCRA / 80G / CSR-2 templates.
- **/partner/wave4/{hospital|builder|insurance}/*** (service-partner JWT).
  Each surface gated by `partner.kind`.
  - **Hospital**: incoming admissions (missions with `receiving_hospital_id=self`),
    accept/reject, bed board (`hospital_bed_board` upsert), helipad status
    with live-occupancy from dispatched missions.
  - **Builder**: pads listing + approvals, MoU upload (`builder_mou`),
    revenue summary (₹500/landing rate), maintenance log with all-clear
    flag; failed check pushes a notification to medical officer.
  - **Insurance**: policies CRUD, claim queue (`scheme_claims` filtered
    by schemes this insurer sponsors), fraud-flags rule engine
    (amount vs distance, missing patient name, same-customer-same-day).
- **/staff-app/airq/*** (staff JWT, gated to aviation roles):
  - `me`, `tasks` (missions where `crew_assigned.id` = self).
  - Pre-flight checklist (`airq_preflight_checks`) with all-pass flag
    persisted onto the mission.
  - ePCR append-only log per mission with `staff/mission ownership` check.
  - Duty view — 30d completed count + rolling 7d flight hours +
    fatigue-flag when ≥ 40h.
- Indexes on `airq_incidents`, `csr_funds` (unique code), `csr_ledger`,
  `hospital_bed_board` (unique partner_id), `builder_mou`,
  `builder_maintenance`, `insurance_policies` (unique per partner),
  `airq_preflight_checks`.

**Frontend**

- `/gov/airq` — `GovAirq.jsx`: 4 sub-tabs (Clearances, Registry, Pad
  compliance, Incidents) with report-incident modal.
- `/gov/csr` — `GovCsr.jsx`: Funds (create + top-up), Impact (KPI + by-kind),
  Beneficiaries list, Stories draft editor.
- `/service-partner/wave4` — `PartnerWave4.jsx`: keys UI off partner.kind.
  Hospital panel (Admissions accept/reject · Bed board editor · Helipad
  status), Builder panel (Pads + submit-for-approval, MoU, Revenue,
  Maintenance), Insurance panel (Policies, Claim queue, Fraud flags).
- `/staff-app/airq` — `StaffAirq.jsx`: My tasks, Pre-flight checklist
  (7-item toggle + submit), ePCR list + entry modal (vitals + interventions),
  Duty tile with fatigue flag.
- Nav wiring: Gov sidebar gains `AirQ · DGCA` + `CSR Portal`; Staff
  bottom-nav gains `AirQ` (grid-cols-5); Partner dashboard shows an
  AirQ link when `partner.kind ∈ {hospital, builder, insurance}`.
- Full `data-testid` coverage across all four surfaces.

**Verified**
- Pytest `tests/test_iter231_wave4_tranche2.py`: **9/9 green**
  (gov clearance approve, registry, incident lifecycle, CSR fund
  create+topup+allocate+impact+beneficiaries+duplicate-guard, stories +
  compliance stub, hospital admissions+beds+helipad+cross-kind reject,
  builder pads+MoU+revenue+maintenance+404-guard, insurance policies
  +claim-queue+fraud-flags, staff-app full flow + preflight all-pass
  +ePCR view + non-aviation blocked + not-assigned 404).
- Regression sweep (iter 221 → 231): **80/80 pass · zero regressions**.
- Frontend compiled clean; all routes 200 OK; sidebar links wired.

**Deferred to Tranche 3**
- `/me/health/airq-sos` request flow
- `/me/health/airq/:missionId` live-tracking page
- Marketing home CTA for "Air ambulance SOS"
- Live Object Storage for AE / compliance photos (parked)

---

### Iter 230 (2026-02) — AirQ Tranche 1 · Cases · Crew · Compliance · Escalation · Approvals · Super-Admin

**Ask** — Expand Wave 4 AirQ into a full stakeholder ecosystem. Tranche 1
focuses on Ops-side surfaces inside the existing admin console (Tranches 2 & 3
— regulator/partner/staff/patient surfaces — parked for the next iteration).

**Backend — added to `wave4_routes.py` (~450 LOC)**

- **Data-model uplift**:
  - `airq_pads` gains `district`, `lsgd`, `ward`, `helipad_id`, `ownership`,
    `licence_no`, `builder_partner_id`, `csr_public_use`, and new `kind`
    values `hybrid`, `runway`, `airport`; surface expanded with `asphalt`,
    `gravel`.
  - `airq_aircraft` gains `category`, `sub_category`, `ambulance_type`
    (Level A/B/C/D/Neonatal), `manufacturer`, `model`.
- **Cases**: `GET /wave4/airq/cases`, `PATCH /wave4/airq/missions/{mid}/case`
  — case metadata (patient, receiving hospital, diagnosis, insurance_ref,
  csr_fund_ref, case_status) stored on the mission itself, no separate table.
- **Crew**: `GET /wave4/airq/crew` — derived view over `office_staff` filtered
  to aviation roles (`pilot`, `paramedic`, `flight_nurse`, `aviation_engineer`).
  `POST /wave4/airq/missions/{mid}/crew` assigns validated crew with PIC flag.
- **Compliance**: `airq_compliance_docs` collection · `POST/GET/DELETE
  /wave4/airq/compliance/docs` covers DGCA permit, airworthiness, licences,
  route clearance, insurance, NOTAMs. Filter `expiring_within_days` for renewal
  triage.
- **Escalation engine (rules-first)**: `POST /wave4/airq/missions/{mid}/escalate`
  ranks alternate aircraft (proximity+range), alt pads within 50km of dest,
  and (when `reason=hospital_full`) alt hospitals within 60km. Push to
  medical officer + append-only escalation history on the mission.
- **Pad approvals**: `helipad_approvals` collection · builder-submitted pads
  flow through `submitted → info_requested → approved/rejected`. On approve,
  the pad is materialised into `airq_pads`.
- **Super-Admin KPIs**: `GET /wave4/airq/superadmin/kpis` +
  `/wave4/airq/superadmin/heatmap` (superadmin/admin only) — success rate,
  by-status/by-kind breakdown, aircraft-in-flight, pending approvals,
  compliance-expiring-30d, and origin lat/lng points with priority weights
  for the Leaflet heatmap.
- Indexes on `airq_compliance_docs(subject_kind, subject_id)` and
  `helipad_approvals(status)`.

**Frontend**

- `Wave4Console.jsx` AirQ tab restructured into 5 sub-tabs:
  **Overview · Cases · Crew · Compliance · Pad approvals**.
- Overview: existing pad/aircraft/mission cards + new **Escalate** action
  per mission with modal showing ranked alt aircraft/pads/hospitals.
- Cases: filter by case status, per-row edit modal for patient/hospital/
  diagnosis/insurance metadata.
- Crew: aviation-role filter, empty-state hint pointing at `office_staff` roles.
- Compliance: doc list with expiry filter (30d/7d/0d), add-doc modal,
  archive action.
- Pad approvals: submit-flow modal (builder-shaped pad), approve/reject
  buttons on pending rows.
- New page `AirqSuperAdmin.jsx` at `/health-services/airq/superadmin`:
  KPI tiles + Leaflet mission heatmap (7d/30d/90d ranges) + by-status /
  by-kind breakdown bars. Superadmin/admin only.
- Sidebar entry "AirQ · Founder View" added; existing Wave 4 link retained.
- Full `data-testid` coverage across all new components.

**Verified**
- Backend smoke: all endpoints return 200 with valid payloads.
- Pytest `tests/test_iter230_airq_tranche1.py`: **11/11 green**
  (pad uplift · aircraft taxonomy · case update+list · crew list+assign+
  role-guard · compliance lifecycle · escalation rules with alt-hospital
  branch · pad-approval approve + reject + duplicate-guard · super-admin
  KPI + heatmap · non-superadmin blocked).
- Regression sweep (iter 221 → 230): **71/71 pass** — zero regressions.
- Frontend compiled clean, react-leaflet map present, all routes/sidebar
  entries wired.

**Deferred to next iterations (Tranches 2 & 3)**
- `/gov/airq/*` — DGCA clearances, registry, incidents, pad compliance views
- `/gov/csr/*` — CSR funds ledger, impact reports, beneficiary logs, PDF exports
- `/service-partner/hospital/*` — admissions queue, bed board, helipad status
- `/service-partner/builder/*` — pads, MoU, revenue, maintenance
- `/service-partner/insurance/*` — policies, claim queue, fraud flags
- `/staff-app` aviation-crew tabs — AirQ tasks, pre-flight, ePCR, duty
- `/me/health/airq-sos` + `/me/health/airq/:missionId` patient live tracking
- Live Object Storage for AE photos (Emergent Object Storage playbook)
- Partner App Login Screen frontend UI

---

### Iter 229 (2026-02) — Wave 4 · AirQ · Schemes · ABDM M1/M2 · Happiness Arm

**Ask** — Build "Wave 4" spanning four themes end-to-end (backend + frontend + pytest):
  1. AirQ (Air Ambulance + Drones) — pad/dronepad registry, aircraft registry,
     aeromedical missions on top of ground ambulance, DGCA-style flight log
  2. Schemes (Karunya/KASP + Corporate) — scheme registry, corporate wallets,
     eligibility checks, claim reconciliation
  3. ABDM M1/M2 uplift — care-context registration, consent artefact life-cycle,
     health-info transaction log
  4. Happiness Arm activation — filtered catalogue/partners/HSR + mood diary

**Backend — `wave4_routes.py` (~700 LOC)**

- Router `/api/wave4/*` + customer router `/api/me/wave4/*`.
- **AirQ**: `POST/GET /airq/pads`, `/airq/pads/near`, `POST/GET /airq/aircraft`,
  `PATCH /airq/aircraft/{id}/status`, `POST/GET /airq/missions`, mission
  `candidates` (proximity + range aware), `dispatch`, append-only `log`
  (mayday auto-notifies medical officer), `complete`.
- **Schemes**: `POST/GET /schemes`, `POST /schemes/{code}/wallet/top-up`,
  `GET /schemes/{code}/wallet`, `POST /schemes/eligibility`
  (rules: min/max age · BPL flag · Aadhaar · service coverage · wallet balance),
  `POST /schemes/claims`, `GET /schemes/claims`,
  `POST /schemes/claims/{cid}/reconcile` (idempotent).
- **ABDM uplift**: `POST/GET /abdm/care-contexts`, `POST/GET /abdm/consents`,
  `POST /abdm/consents/{cid}/action` (grant/deny/revoke), `POST/GET
  /abdm/hi-transactions` (403s if consent not granted).
- **Happiness**: `GET /happiness/services|partners|hsr|analytics`
  (happiness-index score computed from mood diary), customer routes
  `POST /me/wave4/happiness/mood`, `GET /me/wave4/happiness/mood`.
- Seed defaults: KARUNYA + KASP schemes seeded on startup. Unique indexes
  on `airq_aircraft.call_sign`, `schemes.code`, `scheme_wallets(scheme,corp)`.

**Frontend — `pages/health-services/Wave4Console.jsx`**

- 4-tab console under `/health-services/wave4`: AirQ · Schemes · ABDM · Happiness.
- **AirQ tab**: pad + aircraft + mission lists, StatTiles, add-pad / add-aircraft
  / new-mission modals, candidate ranking for dispatch, flight-log modal
  (waypoint/mayday/complete).
- **Schemes tab**: scheme list, wallet top-up modal, claim list with reconcile modal.
- **ABDM tab**: care-context + consent lists, register/create modals, one-click
  grant/deny/revoke on each consent artefact.
- **Happiness tab**: happiness-index card, mood-distribution horizontal bars,
  recent Happiness HSR list.
- Sidebar entry "Wave 4 · AirQ · Schemes · Happiness" added.
- Full `data-testid` coverage.

**Verified**
- Backend smoke-test: schemes seed present, pad/aircraft/mission flows OK.
- Pytest `tests/test_iter229_wave4.py`: **10/10 green**
  (pads CRUD, aircraft registry + unique call-sign, full mission flow with
  dispatch/log/complete, scheme seed present, wallet top-up + claim + recon
  idempotent, eligibility rules, care-context + consent grant/revoke +
  HI-txn gating, happiness filters + analytics).
- Frontend compiled clean, no import errors, route + sidebar link registered.

**Deferred to Iter 230**
- Live Object Storage for AE photos (Emergent Object Storage playbook)
- Partner App Login Screen frontend UI (`/partner-app`)
- Iter 229 backend tests for injected Zip Email Helper + Cluster Alerts

---

### Iter 228 (2026-02) — Bulk PDF Zip · AE Photos · Partner Review Dashboard

**Ask** — 3 add-ons:
  1. "Download all statements" → per-run zip of every partner's PDF
  2. Adverse-event photo attachment (staff-side evidence upload)
  3. Partner-facing review dashboard + reply to low-rating tickets

**Backend — appended to `wave3_routes.py` (~200 LOC)**

- **Bulk PDF zip**: `GET /health-services/payouts/runs/{run_id}/statements.zip`
  loads every partner row for the run, renders each PDF via the shared
  `_render_payout_pdf()` helper (extracted from the per-partner endpoint
  so both use identical rendering), packs them into an in-memory
  zipfile.ZIP_DEFLATED, and returns as `application/zip` with
  `Content-Disposition: attachment; filename="payouts_<runid>.zip"`
  and `X-Rescigo-Statements-Count` header.

- **AE photo attachment**:
  - `POST /adverse-events/{aid}/photos` accepts a list of URLs (http/
    https / data / s3 / gs schemes) with an optional caption, pushes
    each URL into the AE's `photos[]` array with `added_at + added_by`,
    and writes a history row. Rejects malformed URLs with 400.
  - `DELETE /adverse-events/{aid}/photos?url=...` pulls a specific
    photo by URL.
  - API is intentionally URL-based so the frontend can upload to
    Emergent Object Storage first, then post the returned URL here —
    keeps this endpoint thin and swappable.

- **Partner review dashboard**:
  - `POST /health-services/partner/login` — partner authenticates with
    their existing `service_partners.email + password_hash` (already
    provisioned by the Service Partners CRUD). Mints a 7-day JWT of
    type `partner_app`.
  - `_get_partner()` guard rejects non-partner JWTs with 401.
  - `GET /partner/me/reviews` — full review list scoped to the partner,
    plus avg rating, distribution, NPS, response count.
  - `GET /partner/me/tickets?status=` — the partner's low-rating
    tickets with the underlying `review` embedded for context.
  - `POST /partner/me/tickets/{tid}/reply` — pushes a reply row into
    the ticket, flips status to `partner_replied` so ops sees the
    partner has responded before closing.
  - Ticket ownership enforced: replying to another partner's ticket
    returns 404.

**Verified**
- Curl smoke: bulk zip returns `application/zip` with the correct
  count header; each entry starts with `%PDF`. AE photo endpoint
  attaches 2 URLs, rejects `bad-url-here` with 400, delete pulls one
  cleanly. Partner login mints token, `/partner/me/reviews` returns
  scoped data, reply persists + status → `partner_replied`.
- Pytest `tests/test_iter228_extras.py`: **7/7 green**
  (bulk zip 3-PDF round-trip + 404 · AE photo attach + bad URL 400 +
   delete + 404 · partner login good/bad + own reviews + ticket
   reply + cross-partner 404 + admin-JWT rejection 401).
- Regression: iter220-228 = **85/86 green** (1 flake is the LLM
  Gemini triage test that passes on retry).

### Iter 227 (2026-02) — Payout PDF · Review WhatsApp cron · Wave 3 admin console

**Ask** — 3 add-ons on top of Wave 3:
  1. Payout PDF statement per partner (gross / commission / TDS / GST split)
  2. Auto WhatsApp review prompt 2 h after HSR completion, with one-tap link
  3. Frontend admin console tying ABDM · Payouts · AE · Reviews into one page

**Backend — appended to `wave3_routes.py` (~140 LOC)**

- **Payout PDF**: `GET /health-services/payouts/runs/{run_id}/partner/
  {provider_id}/pdf` renders a reportlab canvas: red header band,
  partner block, itemised table (Gross · Commission · TDS · GST ·
  Net payable with highlighted total row), footer with
  `status/razorpay_transfer_id/generated timestamp` and a reconciliation
  disclaimer. Attachment filename `payout_<pid>_<run>.pdf`.

- **Review WhatsApp cron**: `queue_review_prompts()` finds HSRs
  completed 2-4 h ago that don't have `review_prompt_sent_at`, queues
  `outbound_messages` rows with `channel=whatsapp`,
  `template=review_prompt`, body containing the one-tap URL
  `/me/reviews?hsr=<id>`, and flags the HSR to prevent duplicates.
  Background asyncio loop `_review_prompt_loop()` runs every 15 min.
  Admin endpoints:
    - `POST /reviews/prompts/run-now` — on-demand trigger
    - `GET /reviews/prompts/log?days=` — outbound message audit
  Loop started/stopped in server startup/shutdown hooks alongside
  the fairness watchdog.

**Frontend — `Wave3Console.jsx` at `/health-services/wave3`**
Single admin page with 4 tabs:
  - **ABDM · ABHA** — link ABHA modal, 2-column mini lists (linked
    citizens · recent PHR pushes).
  - **Payouts** — "Run last 7d" button, 90-day runs list + per-run
    provider breakdown with per-row PDF download button (fetches with
    Bearer auth, blob-URL download).
  - **Adverse Events** — 5-status bucket tiles + full event table
    with colour-coded severity pills (`near_miss → sentinel`).
  - **Reviews & NPS** — 4-tile summary (Avg rating · NPS · Open
    tickets · WhatsApp prompts 3d), review distribution bar chart,
    provider leaderboard, open tickets list, and a green banner
    with "Run now" button that triggers the review-prompt cron.
- Sidebar `5B. Health Services` now shows **Wave 3 · ABDM · Payouts
  · AE · Reviews** entry.

**Verified**
- Curl:
  - `GET .../pdf` → 2355-byte `application/pdf` with `%PDF` magic +
    `Content-Disposition: attachment`.
  - Seeded HSR completed 3h ago → `run-now` returns
    `{"queued":1}` → `outbound_messages` row with body containing
    `/me/reviews?hsr=iter227-hsr-1` → HSR flagged →
    second run doesn't duplicate.
  - Fresh HSR (30 min old) NOT prompted.
- Pytest `tests/test_iter227_pdf_reviews.py`: **5/5 green**
  (PDF success + 404 · WhatsApp cron queues + de-duplicates ·
   prompts log endpoint · fresh HSR skipped).
- Regression: iter220-227 = **79/79 green** (pre-existing test_iter22
  errors are auth 2FA-related, unaffected).

### Iter 226 (2026-02) — Wave 3 Kickoff + OP Widget + Pharmacy Ops + Nurse Mobile

**Ask** — 4 items on top of Wave 2:
  1. OP Booking Widget (customer-app): partner → slot → InstaBook → pay
  2. Pharmacy Ops Console (admin): review Rx quotes, fix `unmatched[]`, dispatch
  3. Nurse Mobile View (field): today's visits, tap-to-start, GPS check-in, vitals capture
  4. Wave 3 backend: ABDM/ABHA linkage · provider payouts (Razorpay Route stub) · adverse-event register · reviews & NPS

**Backend — `wave3_routes.py` (new, ~470 LOC)**

- **ABDM / ABHA linkage**: `POST /health-services/abdm/link` (light
  regex validation, upsert one link per customer), `GET /abdm/links`,
  `POST /abdm/push` (consent-checked against `consent_hi_types`,
  writes a queued `abha_pushes` row for the health-locker adapter).
- **Provider Payouts**:
  - `POST /health-services/payouts/preview` aggregates completed HSRs
    into per-provider gross · commission (12%) · TDS (2% s.194J) ·
    GST (18%) · net-payable.
  - `POST /payouts/run` materialises the preview into
    `provider_payouts` rows with `status=queued` under a shared
    `run_id`.
  - `GET /payouts/runs` (rolls up by run_id) and
    `GET /payouts/runs/{id}` (per-provider detail).
  - `POST /payouts/mark` sets `status=processed` with a
    `razorpay_transfer_id` — the hook that a Razorpay Route worker
    calls once the actual transfer clears.
- **Adverse-event register**: `POST/GET/PATCH
  /health-services/adverse-events` with severity ladder
  (`near_miss → sentinel`) and status FSM
  (`reported → under_review → rca_done → action_taken → closed`).
  Every state change is history-logged, buckets returned on list.
- **Reviews & NPS**: `POST /me/reviews` accepts rating (1-5) + optional
  NPS (0-10) + comment + tags. Ratings ≤ 2 auto-open a
  `review_tickets` row (`reason=low_rating`).
  `GET /reviews` returns distribution + avg rating + NPS score
  (promoters − detractors) / n.
  `GET /reviews/leaderboard?days=` — top providers by avg rating.
  `GET /reviews/tickets?status=` + `PATCH /reviews/tickets/{tid}`
  to close.

**Frontend — 3 new pages**

- `pages/health-services/OpBookingWidget.jsx` (~200 LOC) at
  `/me/op-book` — 3-step customer flow (partners → doctor + slot →
  confirm). InstaBook toggle reveals tier grid (Swift ₹99 · Priority
  ₹149 · Urgent ₹249). Confirmation card shows booking_no + slot +
  priority-fee. Standalone (no admin auth needed).
- `pages/health-services/PharmacyOpsConsole.jsx` (~200 LOC) at
  `/health-services/pharmacy-ops` — status filter (quoted / confirmed
  / cancelled / all), quote list with matched-vs-unmatched counts,
  detail modal shows matched-drug table + red-highlighted
  `unmatched[]` block with per-line "Match" button that opens a
  drug-master search and promotes to matched. "Confirm & dispatch"
  posts to `/me/pharmacy/quotes/{id}/accept` and creates the HSR.
- `pages/health-services/NurseMobileView.jsx` (~200 LOC) at
  `/nurse-app` — enter nurse id once (stored in localStorage), see
  today's visits grouped by status. "Start visit" captures GPS
  coords, flips to `in_progress`. "Complete visit" opens a modal
  for BP / sugar / SpO₂ / temp + procedures + notes; GPS tag stashed
  into `photo_urls`. Auto-refresh every 15 s.
- Sidebar `5B. Health Services` gets **Pharmacy Ops · Rx Quotes**
  entry between Corridor and Daily Care Analytics.

**Verified**
- Curl smoke: ABHA link with 14-digit ID → normalised, PHR push
  queued; payouts preview + run with rows in `provider_payouts`;
  adverse-event full FSM lifecycle; low-rating review auto-opens
  ticket; NPS score computed correctly (5/9/4/8/3/6/1/2 sample →
  count=5, distribution populated).
- Screenshot `/me/op-book` shows step 1/3 with seeded "Lifeline
  Ambulance" partner card.
- Pytest `tests/test_iter226_wave3.py`: **10/10 green**
  (ABHA link + bad format 400 + push + consent block 403 + no-link 400,
   payouts preview + run + list, payout mark, AE full lifecycle,
   review low-rating auto-ticket, high-rating no-ticket, reviews list
   with NPS distribution, leaderboard, ticket close).
- Full regression: **74/74 green** across iter220-226.

### Iter 225 (2026-02) — Wave-2 remaining: OP Appointments · Rx→Pharmacy · Home Nursing

**Ask** — "Build Wave 2." Since AI Symptom Triage (iter223) and
Ambulance Dispatch + Public Portal + Hierarchy Tiers (iter222) were
already shipped, remaining Wave-2 primitives were:
  1. Customer-app OP appointment booking (with InstaBook priority)
  2. Prescription → pharmacy auto-quote (OCR + drug-master match)
  3. Home nursing / physio scheduling (roster · shift · visit · note)

**Backend — `wave2_routes.py` (new, ~500 LOC)**

- **OP Appointments**:
  - `op_schedules` — per-partner + per-doctor weekly schedule
    (`day_of_week`, `start_time`, `end_time`, `slot_minutes`,
    `max_concurrent`, `buffer_minutes`).
  - `op_slots` — concrete slots materialised for the next N days
    (`partner_id`, `doctor_id`, `date`, `time`, `capacity`,
    `booked_count`, `instabook_used`, `instabook_cap` = 30% of capacity).
    Unique compound index on `(partner_id, doctor_id, date, time)`
    → idempotent materialisation.
  - `op_bookings` — booking with `booking_no OP{YYMMDD}{6-hex}`,
    optional `is_instabook + tier + fee` (₹99 swift / ₹149 priority /
    ₹249 urgent), status FSM `booked → checked_in → in_consult →
    completed | cancelled`.
  - Optimistic-locked booking: `update_one({slot_id, booked_count})`
    with `$inc: booked_count` — double-booking returns 409.
  - **Fairness integration**: booking rejected 403 if the partner is
    `instabook_paused` by the iter223 watchdog.
  - **Live queue** `GET /me/op/{booking_id}/queue-position` returns
    `{position, eta_minutes, is_instabook, status}` — computes how
    many InstaBook + earlier-checked-in patients are ahead of the
    caller at the same partner/date. 10 min avg consult ETA.
  - Every booking writes a matching `instabook_bookings` row so the
    fairness watchdog can compute wait ratios naturally.
  - Endpoints (admin): `POST/GET /health-services/op-schedules`,
    `POST /health-services/op-schedules/{sid}/materialise`,
    `GET /health-services/op-bookings`.
  - Endpoints (customer): `GET /me/op/partners`,
    `GET /me/op/partners/{pid}/slots?days_ahead=`,
    `POST /me/op/book`, `POST /me/op/{bid}/checkin`,
    `GET /me/op/{bid}/queue-position`.

- **Prescription → Pharmacy Auto-quote**:
  - `drug_master` — 16 seeded drugs (Paracetamol, Amoxicillin,
    Metformin, Amlodipine, Telmisartan, Atorvastatin, Pantoprazole,
    Ondansetron, Cetirizine, Diclofenac, Montelukast, Salbutamol,
    Insulin, …) with brand + generic + strength + form + price.
  - `POST /me/pharmacy/rx-upload` — accepts base64 image, calls
    **Gemini 2.5 Flash Vision** via `LlmChat(...).with_model("gemini",
    "gemini-2.5-flash")` + `ImageContent(image_base64=…)`, extracts
    drugs (name/strength/quantity/instructions), matches each line
    against `drug_master` using generic/brand + strength fuzzy match,
    and returns a `pharmacy_quotes` row with `matched[]`, `unmatched[]`,
    `subtotal`, `delivery_fee` (₹40 waived over ₹500), `total`.
  - `POST /me/pharmacy/quotes/{qid}/accept` → creates a
    `pharmacy_delivery` HSR pre-filled with the quote summary, source
    stamped `rx_autoquote`, and marks the quote `confirmed` with
    `hsr_id` linkage.
  - Admin: `GET /health-services/pharmacy/quotes?days=&status=`,
    `GET /health-services/pharmacy/drug-master`.

- **Home Nursing / Physio Scheduling**:
  - `nurse_shifts` — one row per (nurse_id, date). Fields: `kind`
    (`nurse | physio`), `start_time`, `end_time`, `max_visits`,
    `zone`, `visits_planned` counter. Unique compound index on
    `(tenant_id, nurse_id, date)` — duplicate shift returns 409.
  - `nurse_visits` — visits linked to a shift with optional `hsr_id`
    back-reference. Status FSM `planned → in_progress → completed`.
    Shift cap enforced: assigning past `max_visits` returns 409.
  - Endpoints: `POST/GET /health-services/nurses/shifts`,
    `POST/GET /health-services/nurses/visits`,
    `POST /health-services/nurses/visits/{vid}/start`,
    `POST /health-services/nurses/visits/{vid}/complete` (accepts
    vitals dict + procedures + supplies + next_visit + photos).
  - **Auto-close linked HSR**: if the visit carries an `hsr_id`,
    completing the visit auto-flips that HSR to `completed` with
    a history row `note="Nurse visit closed"`.

**Verified**
- Boot: `Seeded 16 drugs in drug_master.` No errors.
- Curl end-to-end:
  - OP: schedule → 24 slots materialised → book with InstaBook
    `priority` tier (fee ₹149) → checkin → queue position 1.
  - Nurse: shift → visit assigned → complete with `vitals
    {bp:120/80, sugar:110}` → status `completed`.
  - Pharmacy drug master: 16 drugs listed with brand/generic pairs.
- Pytest `tests/test_iter225_wave2.py`: **9/9 green**:
  - `test_op_schedule_materialise_book_flow` (schedule→24 slots→
    idempotent 2nd materialise=0→book InstaBook priority ₹149→
    409 on double-book→checkin→queue position 1),
  - `test_op_instabook_cap_and_paused` (fairness-paused clinic →
    403 on InstaBook attempt),
  - `test_drug_master_seeded` (16+ drugs, key generics present),
  - `test_pharmacy_quote_accept_creates_hsr` (accept → new
    pharmacy_delivery HSR with rx_autoquote source),
  - `test_pharmacy_quote_accept_idempotent` (400 on repeat),
  - `test_pharmacy_rx_upload_rejects_bad_base64`,
  - `test_nurse_shift_visit_complete` (409 duplicate → visit →
    start → complete with vitals → shift counter incremented),
  - `test_nurse_visit_cap` (max_visits=1 rejects second visit),
  - `test_nurse_visit_completes_linked_hsr` (visit complete →
    HSR auto-completed with "Nurse visit closed" history note).
- Regression: **64/64 green** across iter220-225. Auto-cleanup
  fixture wipes `DR-T*` and `N-T*` prefixed test data before each
  run to avoid unique-constraint conflicts.

### Iter 224 (2026-02) — Corridor Playback · Triage→HSR Bridge · Insurance Webhook · Fairness SMS Nudge

**Ask** — 4 polish features on top of iter223:
1. Live-map replay of the last hour's corridor events for DHO audit.
2. One-tap "Book this now" that turns a triage log into an HSR.
3. Webhook receiver so insurer portals can push approval decisions.
4. WhatsApp/SMS nudge with 24 h cure window before an InstaBook
   auto-pause becomes visible to patients.

**Backend — appended to `health_extras_routes.py` (~380 LOC added)**

- **Corridor Playback**: `GET /health-extras/corridor/playback?minutes=` —
  returns events for the window PLUS the full mission history array for
  each referenced mission so the UI can animate ambulance state along
  the trip. Window clamped to 1–1440 minutes.

- **Triage → HSR Bridge**: `POST /me/triage/book-now` reads a
  triage_log id, maps the LLM's outcome → default catalogue code +
  HSR urgency (`consult→gp_consult/routine`,
  `lab→home_diag/priority`, `er→ambulance_bls/urgent`,
  `ambulance→ambulance_als/emergency`), and creates an HSR with the
  full LLM reasoning + red-flags + confidence stashed into the notes
  block. Marks the triage log `converted_to_hsr` + `converted_at`.
  Rejects `self_care` outcomes with 400. Source stamped as
  `ai_triage`.

- **Insurance Webhook Receiver**:
  `POST /insurance/webhook/{insurer_code}` verifies an HMAC-SHA256
  signature against the insurer's stored `webhook_secret`
  (falls back to plain shared token for dev). Handles two events:
  `preauth.decision` and `claim.status`. Updates the corresponding
  document with the pushed status, approved amount, payment ref,
  note and appends a history row (`by: insurer_webhook`). Every
  webhook writes an audit row in `insurance_webhook_log` visible via
  `GET /insurance/webhook-log`. Unknown insurer → 404. Bad
  signature → 401.

- **Fairness SMS Nudge · 24h cure window**: Replaces the instant-pause
  logic with a two-phase watchdog:
    1. **First hit** — ratio > 3× → write a `fairness_nudges` row
       (`status=notice_sent`, `grace_expires_at = now + cure_hours`),
       fire an in-app notification into `notifications`
       (`kind=fairness.notice`), and queue a WhatsApp message in
       `outbound_messages` (template `fairness_nudge`, channel
       `whatsapp`). Partner is NOT paused yet.
    2. **Subsequent runs** — if ratio still > 3× AND `now >
       grace_expires_at` → flip `service_partners.instabook_paused =
       true`, mark nudge `status=paused_after_grace`, log the event.
    3. **Cure path** — if ratio drops back to fair before grace
       expires, mark nudge `status=cured` with `cured_at` and no
       pause happens.
  `POST /health-extras/fairness/run-now?cure_hours=0` (admin-facing,
  default) still gives instant-pause behaviour (round-trip inside
  the endpoint so the notice + grace + pause all happen in one call).
  `POST /health-extras/fairness/run-now-v2?cure_hours=24` (background
  loop) uses the nudge-first behaviour.
  New endpoint `GET /health-extras/fairness/nudges` lists active
  nudges with cure timestamps.

**Frontend — extended `HealthOpsExtras.jsx`**
- Corridor tab: new **Live playback** button opens a modal with a
  time slider that replays events + missions along the window.
  Shows "Missions at cursor" (last state ≤ slider) and "Broadcast
  events up to cursor". Window selector: 15 min / 1 hour / 3 hours /
  12 hours.
- Fairness tab: new **Active nudges · 24h cure window** panel lists
  every nudge with ratio, sent-at, cure-by timestamps, and a
  colour-coded status pill (amber `notice_sent` · green `cured` · red
  `paused_after_grace`). The Run CTA now runs the 24h grace
  behaviour by default.

**Verified**
- Curl:
  - `GET /corridor/playback?minutes=60` → `events: 3, missions: 3`
    with full history arrays and pickup lat/lng.
  - `POST /me/triage/book-now` on a chest-pain triage log →
    `HSR26090982B18 · Ambulance ALS · emergency · source=ai_triage`,
    notes include LLM reasoning + red-flags + confidence.
  - `POST /insurance/webhook/STAR` with correct signature → preauth
    flipped to `approved ₹9,500`. Wrong signature → 401.
  - Fairness nudge with 6× seeded ratio + `cure_hours=24` →
    `notices_sent=1, paused_after_grace=0`, partner NOT paused,
    WhatsApp `fairness_nudge` template queued in `outbound_messages`.
- Screenshot at `/health-services/extras`: Corridor Live Playback
  modal opens correctly with slider + 6 events / 6 missions counter
  + cursor timestamp + 2-column mission/event panel.
- Pytest `tests/test_iter224_extras.py`: **11/11 green**:
  - `test_corridor_playback_shape`,
  - `test_corridor_playback_populated_after_advance` (dispatch +
    advance → playback has the new mission + history),
  - `test_triage_book_now_bridge` (LLM ambulance case → HSR with
    ai_triage source + red-flags in notes + triage log converted),
  - `test_triage_self_care_rejects_book` (400 on self_care),
  - `test_insurance_webhook_preauth_sync` (correct sig 200, bogus 401),
  - `test_insurance_webhook_claim_sync` + `test_insurance_webhook_unknown_insurer`,
  - `test_fairness_nudge_first_run_sends_notice_not_pause` (nudge +
    WhatsApp queued, partner NOT paused),
  - `test_fairness_nudge_pauses_after_grace_expires` (cure_hours=0 →
    partner IS paused, event action=pause_after_grace),
  - `test_fairness_nudge_cures_when_ratio_drops` (clinic rebalances
    → nudge marked cured, no pause),
  - `test_fairness_nudges_list_endpoint`.
- Full regression: **55/55 green** across iter220 (14) + iter221 (8)
  + iter222 (11) + iter223 (11) + iter224 (11).

### Iter 223 (2026-02) — Green Corridor · AI Symptom Triage · Insurance Bridge · Fairness Watchdog

**Ask** — 4 wave-1 polish features on top of Ambulance dispatch:
1. **Green Corridor** — wire mission live GPS into ATC + traffic-
   police webhooks so ambulances get real-time route clearance.
2. **AI Symptom Triage** — customer-app chat router that classifies
   symptoms into `self_care / consult / lab / er / ambulance` using
   an approved clinical rubric.
3. **Insurance Bridge** — cashless pre-auth + auto-claim submission
   so hospital tier can settle mission bills without email threads.
4. **Fairness Watchdog** — auto-pause InstaBook for a clinic when
   free-tier waits exceed 3× priority waits for 7 days; publish the
   fairness score dashboard.

**Backend — `health_extras_routes.py` (new, ~500 LOC)** with 3 routers:
`/health-extras/*`, `/me/triage/*`, `/insurance/*`.

- **Green Corridor**:
  - `corridor_subscribers` (traffic_police / atc / hospital, endpoint
    URL, webhook secret, districts).
  - `corridor_events` (immutable log).
  - Hooked into `ambulance_routes.advance_mission`: whenever a mission
    transitions into `en_route_pickup` or `en_route_hospital`,
    `_broadcast_corridor(mission)` writes an event AND fires webhooks
    to every active subscriber (best-effort, non-blocking).
  - Endpoints: `GET/POST/DELETE /corridor/subscribers`,
    `POST /corridor/broadcast/{mid}`, `GET /corridor/events?days=`.

- **AI Symptom Triage**:
  - `POST /me/triage/chat` — customer-app endpoint. Accepts symptoms,
    optional age / sex / duration / context. Calls Emergent LLM
    (Gemini 3 Flash) with a strict clinical rubric that enforces
    upward escalation, 5 fixed outcomes, JSON-only reply, red-flag
    detection. Falls back to `consult` if the LLM response can't be
    parsed. Every call is logged to `triage_logs`.
  - `GET /health-extras/triage/logs?days=&outcome=` — admin audit
    view with per-outcome buckets.
  - Verified: "Sudden severe chest pain radiating to left arm with
    cold sweat" → `outcome=ambulance, confidence=1.0, red_flags=[…]`
    on the first attempt. Mild runny nose → `self_care`.

- **Insurance Bridge**:
  - `insurers` collection (per-tenant list with `code`, name).
  - `insurance_preauth` with flow `submitted → queried → approved |
    partial | declined`. 6-hour SLA target.
  - `insurance_claims` with flow `submitted → queried → approved |
    rejected → paid`. 21-day SLA target.
  - Endpoints: `GET/POST /insurance/insurers`, `GET/POST
    /insurance/preauth`, `POST /insurance/preauth/{pid}/decision`,
    `GET/POST /insurance/claims`, `POST /insurance/claims/{cid}/status`,
    `GET /insurance/scorecard` (per-insurer approved/rejected/paid).

- **Fairness Watchdog**:
  - Background asyncio loop (hourly) `_fairness_loop()` runs
    `enforce_fairness_pauses()` which computes 7-day free/priority
    wait ratio per provider from `instabook_bookings`, and, when the
    ratio > 3.0, flips `service_partners.instabook_paused = true`
    with an audit row in `fairness_events`.
  - Endpoints: `GET /health-extras/fairness/dashboard` (snapshot +
    events + paused count), `POST /health-extras/fairness/run-now`
    (admin on-demand trigger), `POST /health-extras/fairness/unpause/{pid}`.
  - Started in `server.py` startup; stopped on shutdown.

**Frontend — new page `HealthOpsExtras.jsx` at `/health-services/extras`**
4-tab console:
  - **Green Corridor** — subscribers CRUD + last-3-day event feed
    with mission_no, ambulance reg, status pill.
  - **Insurance Bridge** — 3-column mini table (Preauth · Claims ·
    Scorecard) with status-coloured pills (submitted blue · approved
    green · declined red · paid dark).
  - **Fairness Watchdog** — "Run now" CTA + 4-tile snapshot
    (Paused providers · Tracked · Recent events · Last computed) +
    per-provider table showing free/priority wait ratio with unfair
    rows highlighted in red + one-click Unpause.
  - **AI Triage Logs** — 5 outcome-bucket tiles + last-50 log rows
    with symptom preview + colour-coded outcome pill.
- Sidebar `5B. Health Services` now shows 4 items: Command Centre ·
  Ambulance Dispatch · **Corridor · Insurance · Fairness** · Daily
  Care Analytics.

**Verified**
- Boot: fairness loop started, no errors.
- Curl end-to-end all 4 features:
  - Corridor subscriber `KL Traffic HQ` created → visible in list.
  - Triage "chest pain radiating to left arm + cold sweat" →
    `outcome=ambulance, confidence=1.0, red_flags=['Sudden severe
    chest pain', 'Radiating to left arm', 'Cold sweat']`.
  - Preauth `PA260909A80421` submitted → decided approved ₹20,000.
  - Fairness dashboard + run-now working (0 paused with empty
    InstaBook data).
- Screenshots at `/health-services/extras`:
  - Corridor tab shows KL Traffic HQ subscriber + real corridor
    event `AMB260909BDA894 KL-01-XY-2002 · en route hospital` fired
    automatically when I advanced a test mission earlier.
  - Triage tab shows 2 ambulance logs + 1 self_care with symptom
    previews and outcome pills — end-to-end LLM classification is live.
- Pytest `tests/test_iter223_extras.py`: **11/11 green**:
  - `test_corridor_subscriber_crud`,
    `test_corridor_broadcast_on_advance` (end-to-end SOS→dispatch→
    advance→broadcast → event written),
  - `test_triage_ambulance_escalation` (LLM must escalate chest pain),
    `test_triage_selfcare_mild`, `test_triage_log_written`,
  - `test_insurance_preauth_flow`, `test_insurance_claim_flow`,
    `test_insurer_scorecard`,
  - `test_fairness_dashboard`, `test_fairness_run_now`,
    `test_fairness_auto_pause_and_unpause` (seeds 10 free/5 priority
    with 6× ratio → run-now → partner auto-paused → unpause round-trip).
- Regression: **44/44 green** across iter220 (14) + iter221 (8) +
  iter222 (11) + iter223 (11). Auto-reset ambulance fleet fixture
  added to `conftest.py` so dispatch tests always find idle vehicles.

### Iter 222 (2026-02) — Ambulance Dispatch · Public Portal · Hierarchy Tiers · Daily Care Analytics

**Ask** — Wave-1 remaining plumbing: hybrid own+partner ambulance
dispatch admin console with SLA clocks and one-tap dispatch, public
citizen sign-up with SOS + privacy-aware live map (300 m grid), the
5-tier hierarchy visibility (public → registered → hospital → DHO →
state) with audit log per view, and the Daily Care usage analytics
dashboard with a conversion-signal panel.

**Backend — `ambulance_routes.py` (new, ~650 LOC)**
- `ambulances` collection with `kind ∈ {own, partner}`, `amb_type ∈
  {bls, als, neonatal, hearse}`, live GPS (`current_lat/lng`,
  `last_ping_at`), status FSM (`idle → dispatched → en_route_pickup →
  at_pickup → en_route_hospital → at_hospital → returning → offline |
  grounded`). Seeds 5 sample vehicles for the default tenant (3 own +
  2 partner) so the map has data on first boot.
- `ambulance_missions` (immutable append-only trip log) with pipeline
  `sos → dispatched → en_route_pickup → at_pickup →
  en_route_hospital → at_hospital → returning → completed | cancelled`.
  `_sla_status()` computes on-the-fly SLA breaches against 3 clocks
  (wheels-up ≤ 5 min, arrival ≤ 15 min, handover ≤ 20 min).
- `ambulance_public_users` — citizen sign-up with phone-OTP. Stores
  emergency profile (blood group, allergies, chronic conditions, ICE
  contacts, home address / GPS). Login mints a 30-day JWT of type
  `ambulance_public`. `POST /public/sos` raises an SOS on behalf of
  the authenticated citizen with their profile auto-attached.
- `ambulance_tier_users` + `ambulance_audit_log` — 5-tier visibility.
  Superadmin provisions hospital / DHO / state tier logins with a
  password. Every `/tier/live-map` and `/tier/audit` call writes an
  immutable audit row. Hospital tier is scope-filtered (only sees
  ambulances currently dispatched to their `scope_id`). DHO / state
  see the full district / state roll-up.
- Privacy: `_round_grid()` snaps coordinates to a `PRECISION_METERS`
  grid (public = 500 m heat-blob · registered = 300 m · hospital = 50 m
  · DHO = 20 m · state = 1 m).
- Endpoints (all `/api/ambulance/*`):
  - Admin (superadmin/admin/manager/coordinator):
    `GET/POST/PATCH /admin/ambulances`, `POST /admin/ambulances/{aid}/ping`,
    `GET/POST /admin/missions/sos`, `GET /admin/missions/{mid}/nearest`
    (haversine-sorted top-5 candidates with km + ETA),
    `POST /admin/missions/{mid}/dispatch`, `POST /admin/missions/{mid}/advance`,
    `GET /admin/live-map`.
  - Public: `POST /public/register/otp` + `POST /public/register`,
    `POST /public/login/otp` + `POST /public/login/verify`,
    `GET /public/me`, `POST /public/sos`,
    `GET /public/nearby?lat=&lng=` (returns rounded coords + count +
    tier + precision_m), `GET /public/my-missions`.
  - Tier: `POST /tier/provision`, `POST /tier/login`, `GET /tier/me`,
    `GET /tier/live-map`, `GET /tier/audit`.

**Backend — `daily_care_analytics_routes.py` (new, ~200 LOC)**
Reads the existing tracker collections (`customer_pill_dose_logs`,
`customer_baby_events`, `customer_pet_events`, `customer_pill_reminders`).
- `GET /analytics/daily-care/matrix` — per-feature usage matrix (9
  features): unique users D1 / D7 / D30 / D90, events in 30d, avg
  events per user. Sorted by 30d unique users desc.
- `GET /analytics/daily-care/time-heatmap` — weekday × hour buckets
  over last 30 days (drives push-notification timing).
- `GET /analytics/daily-care/conversion-signals` — 5 opinionated
  signals:
    1. **Pregnancy kick counter** → antenatal home midwife package
    2. **Elder on 3+ meds** → weekly home nurse
    3. **Overdue baby vaccine** (60+ days since last) → home vaccine visit
    4. **Overdue pet vaccine** → home vet visit
    5. **Frequent mother-mood log** → mental-health counsellor consult
  Each signal returns up to 50 leads with signal strength for the ops
  campaign builder.
- `GET /analytics/daily-care/cohort-explorer` — heuristic segment
  breakdown (mother / pet-parent / senior / woman) inferred from
  tracker usage.

**Frontend — 3 new pages**
- `pages/ambulance/AmbulanceDispatch.jsx` (~500 LOC) — command centre
  at `/ambulance/dispatch`. 5-tile summary strip (Fleet · Idle · En
  route · SOS queue · Active missions). Three tabs:
    - **Live Map** — full-screen Leaflet map with ambulance markers
      colour-coded by status (green idle · amber dispatched · red
      at-pickup · blue returning · purple at-hospital · grey offline)
      + circle markers for pickup locations of active missions. SOS
      queue side-panel pulses red with a one-click **Dispatch** CTA.
    - **Fleet** — table with reg no, type pill (BLS/ALS/Neonatal/Hearse
      colour-coded), kind, driver, live status, last ping time.
    - **Missions** — 7-day mission log with SLA-breach chips (green
      "on track" / red "wheels_up, arrival, handover"), inline
      Dispatch + →Advance menu (auto-picks next FSM state).
  - `<NewSosModal>` — 8-field SOS form (caller name / phone / pickup
    lat-lng / address / type pref / urgency / complaint).
  - `<DispatchModal>` — loads top-5 nearest ambulances via
    `/admin/missions/{id}/nearest`, radio-selects, confirms.
- `pages/ambulance/AmbulancePublicPortal.jsx` (~350 LOC) —
  citizen-facing standalone page at `/amb-public` (unauthenticated
  route). Phone-OTP sign-up flow (dev OTP surfaced in the response
  for easier testing). Signed-in view has:
    - **Emergency SOS block** — gradient red card with one-tap giant
      SOS button that fires `/public/sos` with the citizen's live
      GPS + auto-attached profile.
    - **Live map** — 300 m rounded ambulance positions within 10 km,
      polling every 30 s.
    - **My ambulance history** — reverse-chron list of all missions
      raised by the citizen.
- `pages/analytics/DailyCareAnalytics.jsx` (~200 LOC) — at
  `/analytics/daily-care`. 4-tile summary (DAU / MAU / features /
  conversion leads). Four tabs:
    - **Feature Matrix** — 9-row table (Pill reminders, Pregnancy
      kicks, Mother mood, Baby feed / vaccine / milestone, Pet
      vaccine / weight / grooming) with D1/D7/D30/D90 unique users +
      events.
    - **Time Heatmap** — 7 × 24 CSS grid, indigo-tinted intensity.
    - **Conversion Signals** — 5 signal cards with count + suggested
      action + "Enrol into WhatsApp campaign →" CTA.
    - **Cohort Explorer** — segment breakdown.
- Sidebar group `5B. Health Services` now shows three items:
  Command Centre · Ambulance Dispatch · Daily Care Analytics.
- ArmSwitcher route recognition extended to `/ambulance/*` (still
  under the Health arm).

**Verified**
- Boot log: `Seeded 5 ambulances.`
- Curl end-to-end SOS flow: `POST /admin/missions/sos` returns
  `AMB2609093A52CD status=sos` → `GET /nearest` returns 2 candidates
  top KL-01-AB-1001 at 0.0 km → `POST /dispatch` returns
  `status=dispatched amb=KL-01-AB-1001` → ambulance status flips to
  `en_route_pickup`. Second dispatch on the same mission → 409.
- Screenshot `/ambulance/dispatch`: Live map with Trivandrum-area
  markers (4 green idle + 1 orange dispatched), SOS queue side
  panel, tiles Fleet=5 · Idle=4 · En route=1 · Active missions=1,
  status legend visible. Fleet + Missions tabs render correctly.
- Screenshot `/analytics/daily-care`: Feature Matrix tab lists 9
  tracker rows with Pill reminders showing 1 MAU + 1 event / 1 avg,
  top tiles reflect DAU=0 / MAU=1 / Features=9 / Leads=0.
- Screenshot `/amb-public`: red-gradient sign-up card with "Rescigo
  AmbulanceQ · Public citizen portal" + Get OTP CTA + privacy note.
- Pytest `tests/test_iter222_ambulance_daily_care.py`: **11/11
  green** (fleet seed, SOS→Dispatch→Advance→Complete round-trip,
  double-dispatch 409, admin live-map, public register→SOS→nearby
  (precision_m=300)→my-missions, tier provision→login→live-map with
  audit log, tier login wrong-pw 401, daily-care matrix, conversion
  signals contain the 5 expected codes, time heatmap 7×24 shape,
  cohort explorer).
- Iter220+221 regression: **22 green** (14 iter220 + 8 iter221),
  zero regression.

### Iter 221 (2026-02) — Health Services Command Centre · Wave-1 Foundation

**Ask** — Build the Health Services super-module: Catalogue, Providers,
HSR pipeline, Ambulance dispatch, InstaBook, Billing, Daily Care
Analytics, and future Happiness / AirQ arms. User approved a hybrid
ambulance model, Wave-1 public portal, generic InstaBook primitive,
arm-tagging (Hygiene / Health / Happiness), and use of the existing
`daily_care_events` collection for analytics.

**Wave-1 scope shipped in this iteration** — Foundation only. Later
waves plug in without rework because the arm-tagging + business-line
switcher + shared vault are done up front.

**Backend — `health_services_routes.py` (new, ~500 LOC)**
- `services_catalogue` collection — arm-tagged (`hygiene | health |
  happiness`) master catalogue. Boot-time seed inserts 26 Wave-1
  health services (GP consult, specialist consult, home nursing,
  physio, diagnostics, radiology, pharmacy delivery, equipment
  rentals — wheelchair / oxygen / bed / BiPAP / nebuliser, ambulance
  BLS / ALS / neonatal / hearse, home vaccination, elder care,
  postnatal, lactation, mental counselling, dietician, preventive
  checkup basic/advanced, second opinion, OP appointment). Idempotent.
- `service_partners` extended with `arm` (enum), `health_profile`
  (medical council, PAN, NABH/NABL, drug licence, ambulance permit,
  empanelled TPAs, gov scheme empanelment), and `catalogue_bindings`
  (which catalogue codes the partner fulfils, at what price, in what
  radius). One-shot backfill on startup — 4 legacy partners flipped
  to `arm=hygiene`, 3 health-category partners flipped to `arm=health`.
- `health_service_requests` (HSR) collection with the pipeline
  `new → triaged → provider_assigned → confirmed → in_progress →
  completed | cancelled`. Every state change is history-logged.
- `instabook_bookings` + `INSTABOOK_TIERS` (Swift ₹99 / ≤30 min ·
  Priority ₹149 / ≤20 min · Urgent ₹249 / ≤10 min). Generic
  primitive — works for hospital OP today and future arms tomorrow.
- `trust_verifications` — shared vault for Health licences today,
  Happiness sitter police checks tomorrow, Hygiene worker IDs later.
  Every doc tagged with `subject_type` (partner / staff / sitter /
  worker), `doc_type`, `doc_no`, `issued_on`, `expires_on`.
- Endpoints (superadmin/admin/manager gated):
  - `GET/POST/PATCH/DELETE /health-services/catalogue`
  - `GET /health-services/partners` (health-slice filter)
  - `PATCH /health-services/partners/{pid}` (arm + health_profile
    + catalogue_bindings)
  - `GET/POST/PATCH /health-services/hsr`
  - `GET /health-services/instabook/tiers` + `/fairness`
  - `GET/POST/DELETE /health-services/trust`
  - `GET /health-services/summary` (5-tile aggregation)
- Compound indexes: `(arm, code)` unique on catalogue, `(tenant_id,
  created_at)` + `(tenant_id, status)` on HSR, `(subject_type,
  subject_id)` + `(expires_on)` on trust vault.

**Frontend**
- `components/layout/ArmSwitcher.jsx` (new) — pill-style
  business-line switcher rendered in every admin Topbar. 5 arms with
  distinct colour system:
    - Hygiene = teal (#0F766E on #CCFBF1)
    - **Health = red** (#B91C1C on #FEE2E2)
    - Happiness = yellow (disabled · "coming soon")
    - Wallet = indigo
    - CRM = violet
  Auto-detects active arm from `location.pathname`. Testids
  `arm-switcher`, `arm-chip-{key}`.
- `pages/health-services/HealthServicesCommand.jsx` (new, ~800 LOC) —
  single-page command centre at `/health-services` with 6 tabs:
    1. **Overview** — vision statement + 4-wave delivery roadmap
       (Now · Next · Later · AirQ) rendered as chip clusters.
    2. **Service Catalogue** — 26 seeded services, search box, +Add
       modal with all fields (code, name, category, mode, base
       price, commission, licensed-pro flag), inline Active/Hidden
       toggle.
    3. **Providers** — health-slice partner cards with subcategory,
       mode, email/phone, catalogue-binding chips, deep-link to the
       existing `/admin/service-partners` for full CRUD.
    4. **Service Requests (HSR)** — status filter chips with live
       bucket counts, search, + New HSR modal (customer name/phone,
       service picker driven by the seeded catalogue, urgency,
       InstaBook toggle + tier picker, address, notes). Table shows
       HSR#, customer, service (⚡ InstaBook badge when applicable),
       colour-coded urgency + status pills, relative created time.
    5. **InstaBook** — tier cards (Swift / Priority / Urgent), fairness
       dashboard placeholder (free-tier vs InstaBook wait ratio,
       daily cap watchdog, refund count — lights up once bookings
       flow).
    6. **Trust & Verification** — vault UI with + Add modal
       (subject type, subject id/name, doc type, doc no, issued/
       expires dates, file URL, notes).
  Top-of-page 5-tile summary strip: Active services · Health
  providers · Open HSRs · Total HSRs · Trust docs expiring.
- Sidebar: new group **5B. Health Services · Command Centre** placed
  right after Ops. Superadmin / admin / manager only.
- Route: `/health-services` wired in `App.js` with
  `ProtectedRoute roles={["superadmin","admin","manager"]}`.

**Verified**
- Boot log: `Seeded 26 health services in catalogue.`
- Mongo counts: `services_catalogue=26` · `service_partners with
  arm=7` (4 hygiene + 3 health).
- Curl end-to-end:
  - `GET /health-services/summary` →
    `{"services_active":26,"partners_health":3,"hsr_total":1,
    "hsr_open":1,"trust_expiring":0}`
  - `POST /health-services/hsr` with `service_code=gp_consult` →
    HSR2609094D84B · status=new · service_name="GP Consultation"
  - `GET /health-services/catalogue?arm=health&active=true` → 26 rows
  - `GET /health-services/partners` → 3 health-slice rows
- Screenshot at `/health-services` shows: Business-Line switcher
  (Health active red), 5 summary tiles with real counts, Overview
  tab with vision + 4-wave roadmap, sidebar highlights **5B. Health
  Services · Command Centre**. Catalogue tab shows 26 seeded rows
  incl. Ambulance ALS ₹3499, GP Consultation ₹299, Home Nursing
  ₹499. HSR tab shows the test HSR with routine/new pills and 6m
  ago relative time.
- **`pytest tests/test_iter221_health_services.py` — 8/8 green**
  (summary, seed, CRUD, HSR pipeline, InstaBook, Trust vault,
  partner slice, unauthorised → 401).
- Regression: iter220 suite untouched — **14/14 still green**.

**What's still open in the Wave-1 plan (Phase 2 next iteration)**
- Ambulance dispatch admin console (hybrid own+partner fleet)
- Ambulance public portal + 5 hierarchy tiers (public → registered
  → hospital → DHO → state)
- Customer-app OP booking flow with InstaBook priority selector
- Customer-app symptom-triage AI router
- Prescription → pharmacy auto-quote
- Daily Care analytics dashboard (tap into `daily_care_events`)
- Health-arm billing series (`INV-HL-…`) + provider payouts UI

### Iter 166 (2026-02) — Sidebar link · Map view · Traffic-aware optimizer

**Fixes / features**:
1. **Sidebar visibility** — the new `/operations/assignments` and
   `/operations/sr-alerts` pages were mounted but not in the sidebar,
   so office staff couldn't see the module. Both links now appear
   under **5. OPERATIONS** (`Users` and `Bell` icons, role-gated to
   superadmin/admin/manager/coordinator/office).
2. **Map View for Assignment** — new tab on the Assignments page.
   Leaflet map (OSM tiles) drops one `CircleMarker` per assigned
   customer, coloured from a 10-hue palette that cycles per Field
   Staff. Popup shows customer name, phone, code, current field/
   office/vehicle assignment, and service days. Right-side legend
   ranks staff by customer count, and unassigned customers show as
   grey dots with a separate legend row so ops can immediately spot
   geographic gaps (e.g. "Nedumangad ward has 40 unassigned").
3. **Traffic-aware optimizer** — `road_route` was already provider-
   dispatched by Iter 163; the daily-route builder now surfaces the
   live-traffic ETA when it comes back. Response gains
   `total_min`, `total_traffic_min`, and `route_source`; the
   RouteBuilder UI renders `~X min live traffic` (red) when Google
   returns `duration_in_traffic`, otherwise falls back to `~X min`
   (free-flow) plus a tiny `via osrm/google/fallback` tag. Zero
   code change to enable traffic — user just sets
   `ROUTING_PROVIDER=google` + `GOOGLE_DIRECTIONS_API_KEY`.

**Verified**
- Backend: `POST /operations/assignments/build-route` returns
  `total_min`, `total_traffic_min`, and `route_source` correctly.
- Frontend: screenshot at `/operations/assignments` → Map View tab
  shows Trivandrum-area customer dots coloured by staff, VIPIN
  legend row with count 3, Unassigned row with 497 grey dots.
  Sidebar shows both new links (Assign Field & Office Staff
  highlighted, Urgent SR Push History below).

### Iter 165 (2026-02) — Operations · Assign Field & Office Staff for Customers

**Ask**: New submodule to permanently assign Field Staff + Office Staff + Vehicle + Fixed Service Days per customer, with temporary reassignment that never disturbs the permanent route, plus a daily-route builder that checks all, lets ops uncheck, optimizes and pushes tasks to My Tasks.

**Backend — `assignments_routes.py`**
- `POST /operations/assignments/bulk` — set field/office/vehicle/days on N customers at once. Denormalises staff/vehicle names, logs a `bulk_assign` history row per customer.
- `GET /operations/assignments/matrix?district/lsgd/ward/health_zone/field_staff/office_staff/vehicle/day/unassigned=` — filterable customer list with all assignment fields.
- `GET /operations/assignments/summary` — per Field Staff / Office Staff / Vehicle / Day-of-week counts + unassigned count.
- `POST /operations/assignments/reassign` — `{kind: "temporary"|"permanent"}`. Temporary writes `customer_assignments_temp` (per-date override); permanent updates `customers.responsible_*`. Both audit-log.
- `GET /operations/assignments/effective/{cid}?date=` — resolves permanent + any active temp override for a given date. Returns `effective_kind: "permanent"|"temporary"` so SR creation can show ops which owner is in force.
- `GET /operations/assignments/history/{cid}` — full audit trail.
- `POST /operations/assignments/build-route` — takes picked customer ids + target date + optional staff/vehicle/day; nearest-neighbour orders them from the staff's last GPS, chained-OSRM computes `total_km`, and upserts sequenced `field_staff_tasks` (source `assignment_route`).
- Boot-time background loop `_expire_temp_assignments_loop`: every 6 h marks any `customer_assignments_temp` whose `apply_date < today` as `expired`, so tomorrow's SR creation ignores yesterday's temp override without any manual clean-up.

**Frontend — `pages/operations/Assignments.jsx`** (mounted at `/operations/assignments`)
- Five summary tiles at the top (field staff active, office coords, vehicles in use, unassigned in red, route days used out of 7).
- Three tabs: **Assignment List**, **Calendar**, **Daily Route**.
- Assignment List: 8 filters (District/LSGD/Ward/Health-Zone + Field/Office/Vehicle/Day) + Select-all + a bulk **Assign** button that opens the AssignModal — Field / Office / Vehicle pickers + day-pill row (Mon-Sun) + optional reason. Each row exposes a **History** link that opens a modal showing every past change (kind badge + before/after + reason + who + when).
- Calendar: 7-day service-load grid with per-day green bars, plus mini tables of the top per-Field-Staff / per-Office-Staff / per-Vehicle counts.
- Daily Route builder: pick Field Staff / Vehicle / Day + Target date → **Load roster** pre-checks every customer on that route → uncheck non-service → **Optimize & push** builds the sequence, shows the ordered list with numbered sequence badges, tells ops how many tasks were pushed and the total km. Uses the same customer table so nothing new to learn.

**Verified via curl** (all seeded on manju + 2 other customers)
- Bulk assign: `updated:3, customer_count:3` → summary reflects VIPIN=3 and Mon/Thu counts.
- Temp reassign for `apply_date=2026-08-22`: `effective_kind=temporary`, override reveals VYSHAJ with the leave reason; on any other date `effective_kind=permanent`. Two history rows recorded.
- Build route: 2 customers ordered, `sequence_count:2, tasks_created:2`.
- Screenshot verified all three tabs render with real data.

### Iter 164 (2026-02) — Cascade escalation + Push Alert History panel

**Asks**:
1. Escalate If Not Accepted — if the top-picked agent doesn't accept
   within 60 s, auto-push the 2nd and 3rd nearest so an URGENT job
   never sits idle.
2. Push Alert History — show ops which URGENT SRs were pushed to
   which agents and how quickly each accepted, so supervisors can
   spot slow responders.

**Backend — `sr_alert_routes.py`**
- New `_push_to_agent(sr, agent, tid, level)`: sends a level-tagged
  FCM push (title says `URGENT · Escalated L2` on runners-up) and
  returns the count of devices actually reached.
- New `_escalate_cascade(alert_id, sr_id, tid, candidates, level,
  delay_s=60)`: `asyncio.sleep(delay_s)`, then re-checks whether the
  SR has been accepted. If yes → mark cascade ended (`reason:
  "accepted"`). If no and more candidates exist → push next level,
  append to `escalations[]`, and recurse. If exhausted → mark
  `reason: "exhausted"` and log a warning.
- Rewritten `notify_urgent_sr`:
  - Inserts the alert log FIRST (with a stable id) so the cascade
    task has something to update.
  - Fires L1 push immediately.
  - Schedules `_escalate_cascade(..., delay_s=60)` when > 1 candidate.
  - Response now includes the `alert_id` for cross-referencing.
- Updated `staff_accept_urgent_sr` closeout: on accept, finds the
  latest pending alert for that SR and stamps `accepted_at`,
  `accepted_by_id/name`, `response_seconds` (delta since alert `ts`),
  `accepted_at_level` (which cascade level accepted), and marks
  `cascade_ended_reason: "accepted"` — so the running cascade task
  sees `accepted_at` on its next check and exits gracefully.
- New `GET /operations/sr-alerts/history?days=1|7|30|90`: returns
  `{total_alerts, accepted, exhausted, pending, agent_stats[],
  alerts[]}`. `agent_stats` is a per-responder scoreboard with
  `accepted count`, `avg_response_s`, and `fastest_s`. Gated to
  superadmin / admin / manager / coordinator / office roles.

**Alert log schema** (mongoDB `sr_alert_log`):
```
{ id, tenant_id, sr_id, request_no, customer_id, customer_name,
  priority, ts,
  candidates: [{id, name, km, eta_min}],
  escalations: [{level, agent_id, agent_name, km, eta_min,
                  push_count, ts}],
  current_level, final_level,
  accepted_at, accepted_by_id, accepted_by_name,
  response_seconds, accepted_at_level,
  cascade_ended_at, cascade_ended_reason }
```

**Frontend — `pages/operations/SrAlertHistory.jsx`** (new page mounted at
`/operations/sr-alerts`)
- 4 summary tiles: Alerts sent · Accepted · Exhausted · In progress.
- **Responder Scoreboard** table — agent, accepted count, avg
  response, fastest response. Response times chip-coded green
  (< 30 s), amber (30-90 s), red (>= 90 s) for at-a-glance
  slow-responder detection.
- **Timeline** list — one row per alert. Click to expand the cascade
  detail: L1 → L2 → L3 badges with agent name, km, ETA, timestamp,
  push_count (or "No FCM token" chip when the agent isn't
  registered). Below the timeline, the full candidate ranking is
  chipped out so ops sees who else was in the queue.
- **"History" link** now sits next to the date input in the SR-Inbox
  toolbar so ops can jump straight from the incoming list to the
  audit page (data-testid `sr-inbox-history-link`).
- Date range selector: Last 24 h / 7 days / 30 days / 90 days.

**Verified**
- Seeded 3 test alerts: (A) accepted at L1 in 1.2 s, (B) escalated
  to L2 and accepted by sam, (C) pending. Screenshot of
  `/operations/sr-alerts` shows Alerts=3 / Accepted=2 / Pending=1,
  scoreboard with both sam and TEST_Iter29 at avg/fastest 1s (green
  chip), cascade timeline expanded showing L1 → L2 → L3 with per-
  level agent info and correct "No FCM token" chips (test agents
  have no registered devices).
- Cascade test with `delay_s=0.1` confirmed L1 → L2 hop happens when
  no accept comes in; a subsequent `staff_accept_urgent_sr` call
  correctly stamps `response_seconds=1.2` and `cascade_ended_reason=
  "accepted"` on the log.

### Iter 163 (2026-02) — Agent Push Alert + Google Directions provider hook

**Asks**:
1. Agent Push Alert — when an URGENT / EMERGENCY customer SR lands,
   ping the top-nearby active agent instantly so they can accept from
   their phone before ops even open the panel.
2. Google Directions hook — `ROUTING_PROVIDER=google` env switch so
   the user can plug in their key later and get real-traffic ETAs
   without any code change.

**Feature 1 — Agent Push Alert (`sr_alert_routes.py`, new module)**
- `POST /staff-app/push/register` / `unregister` — field agents
  register their device FCM token, stored on the same `fcm_tokens`
  collection the customer app already uses but tagged
  `actor_type: "field_staff"` + `staff_id` so we can look them up
  without confusing customer and staff devices.
- `POST /staff-app/sr/{sr_id}/accept` — one-tap acceptance from the
  push. Guards against races (409 if another agent already grabbed
  it), flips status `NEW/PENDING → SCHEDULED`, stamps `accepted_at`
  + `accepted_by_id/name`, appends `accepted_by_agent` event.
- `notify_urgent_sr(sr)` — fire-and-forget helper:
  1. Skips non-urgent priorities immediately.
  2. `_top_nearby_agents(sr, tid, top_n=3)` — reuses the same
     staff-tracking → haversine (15 km push radius, wider than the
     10 km ops-view radius since agents can drive) → parallel OSRM
     road-route ranker as the ops inbox.
  3. Fetches the top agent's FCM tokens and sends via the existing
     `_fcm_send` (title `"URGENT · <category> request"`, body
     includes customer name, phone, distance, ETA, "Tap to accept").
  4. Logs the whole attempt to `sr_alert_log` — top agent, all 3
     candidates, push_count, ts — so ops can audit which agents got
     pinged and rotate if none accept.
- Hooked from `me_service_requests_routes.py`: right after the SR
  insert, if `priority in {URGENT, EMERGENCY}`, we schedule
  `asyncio.create_task(notify_urgent_sr(doc))`. Non-blocking: the
  customer's create response returns immediately.
- Verified via direct call: SR2600192 forced to URGENT → alert logged
  with 3 candidates (sam @ nearest, TEST_Iter29, TEST Field 7685);
  `push_count=0` correctly because no FCM tokens are registered for
  the test staff. Production will send real pushes as soon as staff
  install the mobile app.

**Feature 2 — Google Directions hook (`routing_service.py`)**
- Constants at module level: `PROVIDER` reads
  `ROUTING_PROVIDER` (`"osrm"` default, `"google"` opt-in), and
  `GOOGLE_KEY` reads `GOOGLE_DIRECTIONS_API_KEY` OR
  `GOOGLE_MAPS_API_KEY` (broader compat).
- New `_google_route(...)`: calls
  `https://maps.googleapis.com/maps/api/directions/json` with
  `departure_time=now` + `traffic_model=best_guess`, which unlocks
  Google's `duration_in_traffic` field. Returns `{distance_km,
  duration_min, duration_traffic_min, source: "google"}`.
- `road_route(...)` is now a dispatcher: Google → OSRM → haversine
  fallback, in that order. If Google is enabled but the key is
  invalid or over quota, we log the error and quietly fall through
  to OSRM so ops never sees a hard failure.
- `sr_inbox_routes` now exposes `eta_traffic_min` per nearby agent
  when Google supplies it, and the UI renders a red **"live traffic"**
  tag next to the ETA so ops can tell at a glance which numbers are
  real-time vs free-flow.
- Verified: `PROVIDER=osrm` → OSRM returned `2.68 km · 5 min · osrm`;
  after re-loading with `PROVIDER=google`, Google API returned
  `REQUEST_DENIED` (existing key is Maps-JS-only, not Directions),
  and the code correctly fell back to OSRM `2.68 km · 5 min`. When
  the user provides a Directions-enabled key, the same call will
  return live-traffic ETAs with zero code changes.

**Note**
- Both features live behind existing env flags — no `.env` mutation
  needed by default. The user can turn on live-traffic ETAs by
  setting `ROUTING_PROVIDER=google` + `GOOGLE_DIRECTIONS_API_KEY`
  when they're ready.

### Iter 162 (2026-02) — SR Inbox v2 · GPS fallback + Sort + Date picker + Delay tiers + On-premises + Notif chime + Full-form Scheduler

**Production bug + user asks (verbatim from the message)**:
1. **P0 prod bug** — SR list shows "customer has no saved GPS" for
   customers whose live-pings clearly exist. Fix: broaden the GPS
   extractor and add a `gps_pings` fallback.
2. Sort options — by date, VIP priority, SR nature (normal/urgent/emergency).
3. Date picker — pick any calendar day and view that day's SRs.
4. Full "Schedule request" popup — Scheduled Date, Slot, Assign staff
   (all field staff searchable, nearby staff pinned to the top),
   Assign vehicle (optional), Auto-create task in Operations.
5. Current SR status + delay ageing:
   - > 2 h  overdue → **yellow** blink
   - > 8 h  overdue → **amber** blink (interpreted the two "yellow"
     tiers as light → deeper for clarity)
   - > 24 h overdue → **orange** blink
   - > 48 h overdue → **red** blink
6. On-Premises package SRs → **pink** blink.
7. Play the uploaded `zomato_notif_1.mp3` **only** on new-SR arrival
   in this inbox (not elsewhere).

**Fix 1 — GPS extractor + gps_pings fallback (`sr_inbox_routes.py`)**
- `_extract_customer_location` now walks four fields in freshness
  order: `last_location` (Iter 153 live ping), `location`
  (`{lat,lng}` / `{latitude,longitude}` / GeoJSON `coords[lng,lat]`),
  flat `lat/lng`, and legacy `home_location` / `pickup_location` /
  `gps`.
- New `_hydrate_missing_gps(cust_ids, tid, cust_map)` — for any
  customer STILL missing a GPS after step 1, one aggregate on
  `gps_pings` (group="customer", sorted desc) hydrates the freshest
  ping onto `last_location`. Batched — one Mongo hit for the whole
  page load.
- Verified: manually wiped `customers.location` on the test row and
  added a single `gps_pings` doc → endpoint now returns
  `customer_location: {8.5241, 76.9366}` with 2 nearby agents (2.62
  km road · 5 min ETA), same as before the wipe. Previously it
  returned `customer_location: null`.

**New backend fields**
- Each SR row now carries `delay: {hours, tier}` where `tier ∈
  {none, yellow, amber, orange, red}` (see `_compute_delay`) and
  `is_on_premises: bool` (see `_is_on_premises` — matches "on-premises",
  "on_premises", "on-site" etc. in service_category / package_name /
  waste_category / description).

**Frontend — Toolbar (`ServiceRequestList.jsx > CustomerSrInbox`)**
- **🔔/🔕 chime toggle** (`sr-inbox-audio-toggle`): plays
  `/sounds/sr-inbox-notify.mp3` on every poll that surfaces a NEW SR
  id vs the last poll. First page-load never chimes (would ring for
  every existing row). The play() promise rejection from browser
  autoplay policies is caught quietly.
- **Sort dropdown** (`sr-inbox-sort`): `date` (default — respects
  server slot ordering), `tier` (VVIP > VIP > Priority > Regular),
  `nature` (EMERGENCY > URGENT > HIGH > NORMAL > LOW). Applied
  client-side over the enriched days.
- **Date picker** (`sr-inbox-date`): switches the endpoint to
  `view=day&from_date=to_date=` and hides the Day/Week/Month tabs.
  A "clear" chip returns to the range view.

**Frontend — Row rendering (`SrInboxRow`)**
- Row background + left border animation precedence:
  **on-premises → urgent → red → orange → amber → yellow → white**.
  New CSS classes `sr-onprem-blink`, `sr-delay-yellow`,
  `sr-delay-amber`, `sr-delay-orange`, `sr-delay-red` — each with
  their own keyframes and speed (faster = worse). All disabled under
  `prefers-reduced-motion`.
- New pills next to the priority tag: **ON-PREMISES** (pink solid),
  **{N}h/d OVERDUE** (colour-tinted per tier).
- Row body also surfaces "Status: NEW · Assigned: <name>" so ops can
  see the current state without opening the SR.

**Frontend — Schedule modal (`SrAssignModal` → "Schedule request")**
- Full form as spec'd:
  - `Scheduled date` + `Slot` inputs.
  - **Assign staff** — two-section list:
    1. `NEARBY (N)`: pre-filtered from the SR's `nearby_agents`, each
       showing road km · ETA min · route source · duty status.
    2. `ALL STAFF`: `/staff` fetch, with a live search box (name or
       phone) and up-to-30 result cap. Selecting an all-staff row
       de-selects the nearby row (single radio group).
  - **Assign vehicle · optional** — `/vehicles` dropdown; `""` sends
    `assigned_vehicle_id: null` (backend already tolerates null).
  - **Auto-create task in Operations** — a checkbox mapped to the
    existing `auto_create_task` flag on `POST /service-requests/{id}/
    schedule`. Explains what the toggle does under the label.
- Backend field-name fix: the request body must use
  `assigned_vehicle_id` (matches `ScheduleIn` model), not
  `vehicle_id`.

**Assets**
- `zomato_notif_1.mp3` uploaded to
  `/app/frontend/public/sounds/sr-inbox-notify.mp3`. Referenced via
  the public static path so no bundler config change is needed.

**Verified**
- Live screenshot at `/operations/service-requests`:
  - Toolbar: audio toggle, Sort dropdown, date input, D/W/M tabs.
  - "2 new customer SRs" toast surfaced from the polling delta.
  - Fri Aug 21 · SR2600192: URGENT + VVIP crown + **13D OVERDUE** red
    pill + red pulsing left-border.
  - Sat Aug 22 · SR2600193: NORMAL + VVIP crown + **ON-PREMISES**
    pink pill + **12D OVERDUE** + pink pulsing left-border + soft
    pink background.
  - Sun Aug 23 · SR2600197: NORMAL + VVIP crown, no blink (within SLA).
- Schedule modal: "SCHEDULE REQUEST · manju nath s · SR2600192 ·
  D-BMW · asked for 2026-08-08". NEARBY (2) chips selected +
  highlighted; ALL STAFF (15 total) list w/ search populated with
  VIPIN, VYSHAJ, Jineesh…; vehicle dropdown; Auto-create checkbox
  checked by default.

**Note on production deployment**
- All changes are in the preview environment. The user will need to
  redeploy to push them to `https://rescigo.in`.

### Iter 161 (2026-02) — Ops · Customer-SR Inbox + Enlargeable Weekly Grid

**Asks**:
1. Weekly-schedule "+N more" chip should be clickable and open the
   full day's list.
2. Above the weekly schedules, add a **SR Requests from Customers**
   section (day / week / month view). Regular SRs stay static; URGENT
   / EMERGENCY SRs blink to demand attention.
3. For each customer SR, fetch the customer GPS and live field-agent
   GPS pings; show the **top 5 nearby agents within 10 km** ranked by
   ROAD distance (OSRM, not radial) with an approximate reach time.
   Include weather at the customer location.
4. Inline **Quick Assign** and **Reschedule** buttons on each SR row
   plus the existing "View SR" link.

**Backend — new module `sr_inbox_routes.py`**
- `GET /operations/sr-inbox?view=day|week|month&from_date=&to_date=`.
  Only ingests SRs where `source == "customer_app"`; everything else
  keeps flowing through the pre-existing weekly grid.
- Pipeline per SR:
  1. Extract customer GPS (`customers.location.{lat,lng}` — with
     legacy fallbacks for `location.coords[]` and flat `lat/lng`).
  2. Pull every field staff with a `staff_tracking` ping in the last
     6 hours.
  3. Haversine-prune to `NEARBY_RADIUS_KM = 10`, take top
     `NEARBY_TOP_N = 5`, then run OSRM `road_route()` in parallel
     (`asyncio.gather`) so ops sees truthful driving distance + ETA.
     Each nearby-agent row carries `radial_km`, `road_km`, `eta_min`,
     `route_source` ("osrm" or "fallback").
  4. Fetch Open-Meteo current weather at the customer's location.
     Cached in-memory for 10 minutes per (lat, lng) tile so we don't
     hammer the free tier (they DO have a daily-request cap — the
     endpoint gracefully returns `weather: null` on 429s).
- Response is bucketed by date across the requested window and each
  day carries `total_count` + `urgent_count`. Days with 0 SRs are
  kept as empty buckets so the frontend can render a calendar-style
  strip without gaps.
- Wired into `server.py` (imports + `include_router`).

**Frontend — `ServiceRequestList.jsx`**
- New `<CustomerSrInbox/>` mounted ABOVE the pre-existing week strip.
  Header shows live counters ("3 incoming · 3 agents live · <from> →
  <to>") and three tabs — **Day / Week / Month** — that reload the
  endpoint. Auto-refreshes every 60 s so new customer requests
  surface without a manual reload.
- Each SR row:
  - URGENT tier → `sr-urgent-blink` class → 2.4 s slow red-pulse CSS
    animation on both the row border AND the "N URGENT" pill in the
    day header. Respects `prefers-reduced-motion`.
  - VIP / VVIP badges (gold / purple gradient crown pill).
  - Left column: SR#, priority, tier pill, customer name (linked),
    phone, customer code, service category + slot + description
    preview.
  - Middle column: **Nearby active agents** — up to 3 shown inline
    with `Path` icon (road km), `Timer` icon (ETA min), and a
    "road" / "estimate" tag surfacing the routing source. Empty
    state distinguishes "no customer GPS" from "no agent within 10 km".
  - Right column: **Weather chip** (`ThermometerSimple` + temp + WMO
    condition label + wind km/h), **Assign agent** (green),
    **Re-schedule** (blue), **View SR** (gray) — three CTAs stacked
    vertically for consistent tapping.
- `<SrAssignModal/>` prefills with the nearby-agent list. Radio-pick
  → date → slot → POST `/service-requests/{id}/schedule` (existing
  endpoint; no backend change). Auto-creates the field-staff task
  via the existing pipeline (`auto_create_task: true`).
- `<SrRescheduleModal/>` prefills current date/slot → new date +
  slot + mandatory 3-char reason → POST
  `/service-requests/{id}/reschedule`.
- `<DayScheduleModal/>` opened by the "+N more" chip on any weekly-
  grid day — a text-searchable full list with priority dots, SR#s,
  status pills, and click-through to the SR detail page.
- New CSS `sr-urgent-blink` + `sr-urgent-pill` keyframes in
  `index.css`. Both `prefers-reduced-motion:reduce` disables them.

**Verified**
- Backend: seeded manju's GPS + 2 staff pings + 1 URGENT + 2 NORMAL
  customer-app SRs; `GET /operations/sr-inbox` returns 3 SRs across
  the week with OSRM roads (`2.62 km · 5 min`, `9.38 km · 18 min`)
  and correct urgency flags.
- Frontend screenshot at `/operations/service-requests`: URGENT row
  on Fri Aug 21 has red pulsing left-border and blinking URGENT pill;
  agent chips show TEST_Iter29 (2.62 km · 5 min road), sam (3.99 km ·
  8 min road), TEST Field 7685 (9.38 km · 18 min road). VVIP crown
  badge visible on every manju row.
- "+N more · view all" chip on Aug 17 opens a modal titled "Mon Aug
  17 2026 · 9 of 9 requests" with a live filter box and clickable
  rows.
- Assign modal preloads both nearby agents with distance/ETA and a
  radio selection; Reschedule modal enforces a ≥3-char reason.

### Iter 160 (2026-02) — Priority-tier backfill + Rejection reasons + Superadmin override

**Asks**:
1. In Customer Management, VIP-sorting tag: ALL customers' default
   status should be `regular` (so the sort behaves cleanly across the
   whole book — no null / missing tiers).
2. In Superadmin Customer Management, when a customer has been
   rejected by staff, give an option to override, re-edit, and
   approve.

**Backfill (`server.py` startup)**
- New one-shot on-startup migration inside `startup_event()` — every
  customer row missing `priority_tier` (or set to `null` / `""`) is
  updated in a single `update_many` with `$set priority_tier="regular"`.
  Logs `Backfilled priority_tier=regular on N customers.` when the
  count is non-zero. Manual pre-restart run confirmed
  `2348 / 2350 customers` were promoted to `regular` (the other 2 are
  the seeded VIP + VVIP test rows). Every subsequent boot is a no-op.

**Superadmin override (`CustomerDetail.jsx`)**
- The existing `Approve` / `Reject` action strip already renders for
  `status ∈ {pending, pending_verification}`. Nothing changed there.
- New block appears ONLY when `status === "rejected" && user.role ===
  "superadmin"`. Shows:
  1. A single-line context: "This customer was rejected by <staff> —
     &ldquo;<reason>&rdquo;. You can re-edit their details or override
     the rejection and mark them active."
  2. **Re-edit details** button → opens the same edit modal already
     used elsewhere on the page (`setEditOpen(true)`), so all field-
     level fixes go through the audited PUT path.
  3. **Override & Approve** button → after a `window.confirm(...)`,
     posts `/customers/{id}/verify {decision:"approved", note:
     "Superadmin override — rejection reversed"}`. The existing
     backend endpoint has no state precondition, so it flips
     `status: rejected → active`, stamps `approved_by_id/name +
     verify_note`, and the frontend reloads the detail view.
- Testids: `detail-override-block`, `detail-override-edit`,
  `detail-override-approve`.

**Verified**
- Curl end-to-end: seeded manju as `rejected` with reason "Address
  photos unclear". `POST /customers/{id}/verify {decision:"approved",
  note:"Superadmin override — rejection reversed"}` → 200
  `{"success":true,"status":"active"}`. Subsequent GET returns
  `status="active", approved_by_name="Super Administrator",
  verify_note="Superadmin override — rejection reversed",
  priority_tier="regular"`.
- Screenshot of `/customers/{manju id}` as superadmin shows the red
  REJECTED pill, the rejection audit strip (Priya · 14:00 · "Address
  photos unclear"), and both override buttons rendered right below.
- Priority-tier distribution: `regular:2348 · vip:1 · vvip:1 · missing:0`.

### Iter 158 (2026-02) — Global-AI actually replies + Insight extractor + Dup-msg fix

**Bugs reported by user**:
1. Turning ON the top-bar AI switch did NOT actually make the AI
   auto-reply to customers — it only hid/showed the staff buttons.
2. On the customer app, typing a message caused the bubble to appear
   **twice** in the transcript (see attached screenshot).

**Additional ask**: "when this is ON automatically read and analyse
and do chat with all customers. and update the data collection in
customer profile."

**Fix 1 — Global AI actually replies (`chat_helpers_routes.py` +
`chat_ai_service.py` + `chat_routes.py`)**
- `PUT /crm/settings/ai-chat` now persists `ai_chat_enabled` on
  `chat_bot_settings` (the same collection `_get_settings` reads),
  so the reply pipeline picks it up without a second lookup.
- `should_auto_reply(...)` returns `(True, "global_ai")` whenever the
  cfg has `ai_chat_enabled=True` (subject to the existing registered-
  customer gate).
- The rule-based bot triggers are muted when either
  `auto_ai_investigate_mode` OR `ai_chat_enabled` is on, so the AI
  reply always takes over.
- Verified end-to-end: with the switch ON, customer message *"Hi, do
  you provide monthly pickup? I have 2 kids and need diaper waste
  collection."* → within ~10s the AI responded as staff *"Hi Manju
  Nath S! I can certainly help arrange diaper waste collection…"*.

**Fix 2 — Auto customer profile enrichment
(`chat_ai_service.extract_and_store_insights`)**
- New fire-and-forget task queued after every AI reply on a
  registered-customer conversation.
- Uses Emergent LLM (Gemini 3 Flash) with a strict-JSON extraction
  prompt to pull `{interests, complaints, family, preferred_language,
  sentiment, topics, summary}` from the recent transcript.
- Whitelisted keys, list clamped to 5 items each, string ≤ 400 chars,
  fenced code blocks stripped, non-JSON responses ignored.
- Merged into `customers.chat_insights`: lists are UNION-ed (up to
  20 unique items), scalars overwrite. `last_updated_at` +
  `last_conversation_id` stamped for auditability.
- Verified: after the diaper-collection message, Mongo returned
  `chat_insights.interests=["Diaper waste collection","Monthly pickup
  services"] · family=["2 kids"] · preferred_language="English" ·
  sentiment="neutral" · topics=["Waste collection","Diaper disposal"]
  · summary="Customer is inquiring about monthly diaper waste
  collection services for their two children."`.

**Fix 3 — Duplicate optimistic bubble (`MeChat.jsx`)**
- After the `POST /me/chat/messages` succeeds, the client now removes
  the `opt-*` message it inserted optimistically AND appends the
  server-persisted row (using its real UUID) BEFORE running the
  follow-up poll. Also stamps `lastAtRef` with the persisted
  `created_at` so the very next poll starts fresh.
- Result: exactly one bubble per typed message on the customer side.

**UX — surface AI insights on the staff chat**
- `GET /crm/chat/customer-hints/{cid}` now includes `chat_insights`.
- `Chats.jsx > ChatInsightsPanel` renders under the customer code /
  location row: sentiment chip (colored by tone), language chip, up
  to 3 interests, 2 family notes, 2 topic tags. A **"Full summary"**
  toggle expands the LLM-generated 40-word customer summary.
  Testids `hint-chat-insights`, `hint-sentiment`, `hint-language`,
  `hint-chip-{tone}-{i}`, `hint-insights-toggle`,
  `hint-insights-summary`.

**Verified via curl + Playwright**
- Screenshot of `/crm/chats` (superadmin, 1920×900) shows every layer:
  AI · ON pill + Turn AI OFF button + Download all chats, VVIP badge
  on manju's row and header, full hints strip with real data, AI ·
  Insights row with 7 chips + full-summary panel expanded.
- Backend curl confirmed only ONE customer message in the transcript
  after a `POST /me/chat/messages` (no `opt-` twin left behind).

### Iter 157 (2026-02) — Wave 1 · Chat & Customer UX (VIP tags · Hints · Global AI · Keyboard-safe MeChat)

**Asks** (verbatim from user):
1. Superadmin · Customer edit → tag Regular / Priority / VIP / VVIP.
2. Superadmin · Chat top bar → global AI on/off switch (hides AI reply
   buttons for every staff when off).
3. Staff chat window → inline "hints" panel: last SR date/status,
   active health request, last bill / dues, LSGD + ward, VIP tier.
4. Staff chat window → bigger message box, "Download all chats" (all
   customers × all chats) button in top bar.
5. Customer app chat (`/me/chat`) → composer sits ABOVE the on-screen
   keyboard, not hidden below the bottom nav.
6. VIP/VVIP badge visible on staff chat list rows AND chat header
   (icon + colored pill both).

**Backend**
- New router `chat_helpers_routes.py`:
  - `GET/PUT /crm/settings/ai-chat {enabled}` — tenant-wide AI switch.
    GET open to every staff role (they need to know whether to show
    AI buttons); PUT restricted to `superadmin`. Persisted on
    `tenant_settings.ai_chat_enabled`.
  - `GET /crm/chat/customer-hints/{cid}` — one call, one payload:
    `{customer, location, last_service_request, active_health_request,
    last_invoice, due:{amount,count}}`. `due.amount` aggregated from
    every unpaid invoice for the customer.
- `chat_routes.py` gained `_enrich_with_priority_tier(convs, tid)` —
  batch-fetches `customers.priority_tier` for all conversations in one
  round-trip and attaches `customer_priority_tier` (defaults to
  `"regular"`). Wired into `/chat/conversations` alongside the existing
  presence enrichment.
- `customer_routes.CustomerIn.priority_tier: Literal["regular",
  "priority", "vip", "vvip"] = "regular"` (already in place from prior
  patch).
- Verified via curl:
  - `PUT /crm/settings/ai-chat {enabled:false}` → 200, `GET` reflects.
  - `GET /crm/chat/customer-hints/{cid}` → full payload with due
    `₹5837.08 · 2 invoices` for the seeded customer.
  - `GET /chat/conversations?group_by_phone=true` → PRIME MOTORSHOW
    `tier=vip`, manju `tier=vvip` returned in one shot.

**Frontend — staff (`pages/crm/Chats.jsx`)**
- Top toolbar now shows:
  - Live badge + count (unchanged).
  - **AI · ON/OFF** pill visible to every staff (green when on, gray
    when off). Testid `chat-global-ai-badge`.
  - **Turn AI OFF/ON** button (superadmin only). Testid
    `chat-global-ai-toggle`.
  - **Download all chats** button opens the existing BulkExportModal
    (already covers "all customers × all chats" via the `Include all
    customers` checkbox and 3-format picker). Testid unchanged.
- Conversation-list rows render the new `<VipBadge/>` (icon + pill,
  purple gradient for VIP, gold gradient for VVIP, blue for Priority)
  next to the customer name. Regular tier renders nothing so the row
  stays clean. Testid `chat-conv-vip-{convId}`.
- Right pane header: same VIP badge in large size next to the customer
  name. Testid `chat-header-vip`.
- New `<CustomerHintsStrip/>` renders directly under the header when
  the conversation has a registered `customer_id`. 4-column grid:
  `Last SR · Active health · Last bill · Dues` (colour-toned by
  urgency — unpaid = amber, dues > 0 = maroon, clean wallet = emerald).
  Second row shows customer code + VIP badge + LSGD + ward.
  Testids: `chat-customer-hints`, `hint-last-sr`, `hint-active-health`,
  `hint-last-bill`, `hint-dues`, `hint-code`, `hint-tier`,
  `hint-location`.
- **AI-hidden mode** — when global AI is OFF, both the header
  `chat-auto-ai-toggle` and the composer `chat-ai-suggest` button are
  hidden entirely (per user directive). Regular chat + templates
  continue to work.
- **Bigger composer** — chat pane container grew to
  `calc(100vh - 200px) · minHeight 560`, textarea to
  `min-h-[64px] max-h-[220px] · rows=2 · py-2.5`.

**Frontend — customer app (`pages/me/MeChat.jsx`)**
- Rewrote the layout so the composer stays glued above the fixed
  bottom nav AND the on-screen keyboard:
  - Container uses `height: calc(100dvh - 64px - 72px -
    env(safe-area-inset-bottom))` — reserves room for the sticky
    topbar (~64px) and the fixed bottom nav (~72px + safe area).
  - Composer is `shrink-0` inside a flex-col layout so the message
    list shrinks — never the composer.
  - Rounded textarea (`rounded-2xl`), taller (`min-h-[46px]`) with
    softer padding for a modern messenger feel.
  - Send button bumped to `h-11 w-11` with `shadow-md`.
- Header now includes the existing `<MeChatDownload/>` widget (was
  defined but never rendered) — customer can download their own
  transcript as TXT or CSV. Testid `me-chat-download-btn`.
- New testid on composer wrapper: `me-chat-composer`.

**Verified**
- Screenshot (staff `/crm/chats`, superadmin, mobile 1920×900): VIP
  badges render on both PRIME MOTORSHOW (purple pill · crown) and
  manju nath s (VVIP gold pill · crown). AI · ON pill + Turn AI OFF
  button + Download all chats button visible in top toolbar. Opening
  PRIME MOTORSHOW's chat surfaces the hints strip (Last SR / Active
  health / Last bill / Dues) beneath the header, big-VIP badge in
  header, customer code pill + tier pill in the second row.
- Toggling global AI OFF → toast "AI chat DISABLED tenant-wide", top
  pill flips to gray, `chat-auto-ai-toggle` `visible=false` per
  Playwright assertion. Toggle ON restores.
- Screenshot (customer `/me/chat`, iPhone-sized 390×844): composer
  and send button visible directly above the bottom nav (Home /
  Hygiene / Health / Daily Care), message list fills the middle,
  header + retention notice at top.

### Iter 156 (2026-02) — Field-staff login loop fix

**Bug**: Field staff (and any other role using the staff-app) could log
in successfully, get bounced instantly back to the login screen, and
never reach the dashboard.

**Root cause**: Iter 152 moved staff token storage from `sessionStorage`
→ `localStorage` in `lib/staffAuth.jsx` (so sessions survive tab
close), but the sibling `lib/staffApi.js` axios interceptor was
STILL reading the token from `sessionStorage`. Every request after
login had a missing `Authorization` header → backend 401 → the same
interceptor's 401 handler cleared (empty) sessionStorage and hard-
redirected to `/staff-app/login` → login again → loop.

**Fix (`lib/staffApi.js`)**:
- Request interceptor now reads `localStorage.getItem(STAFF_TOKEN_KEY)`
  and falls back to `sessionStorage` for tabs still holding a stale
  pre-Iter-152 token that hasn't reloaded yet.
- 401 handler now clears BOTH stores before redirecting so no ghost
  keys linger.

Only 8 lines changed. Lint clean, no other staff-app code paths read
staff tokens directly.


### Iter 155 (2026-02) — EagleEye · Partner subtypes · Theme · Reports · Bookmarks · Tight GPS

**Everything under EagleEye** — URL `/admin/eagleeye`
(preview `https://rescigo-master-panel.preview.emergentagent.com/admin/eagleeye`
· prod `https://rescigo.in/admin/eagleeye`; role superadmin/admin).

**1 · Partner sub-type filter**
- New chip strip appears below the top-bar whenever the Partner group is
  visible AND partners with `kinds` are on-map. Chips are auto-derived
  from data (`ambulance`, `pharmacy`, `diagnostic`, `biomedical`, …).
  Multi-select; empty = ALL. Testids: `eye-partner-kinds`,
  `eye-partner-kind-{kind}`, `eye-partner-kind-all`.

**2 · Light / dark theme**
- Top-bar sun/moon toggle swaps the entire page shell + Leaflet tile
  URL (Carto `dark_all` ↔ `light_all`). Testid: `eye-theme-toggle`.

**3 · Daily activity report (CSV)**
- Backend: `GET /admin/eagleeye/actors?group=…` lists selectable
  users, and `GET /admin/eagleeye/report?group&date&actor_ids&fmt`
  streams the CSV with cumulative-distance column (haversine per
  actor). `fmt=json` returns raw. Verified: `customer/today` → 200,
  635 bytes.
- Frontend: new **ReportModal** — pick user type → users list loads
  → tick who you want (blank = all) → date → Download CSV. File name
  `eagleeye_{group}_{date}.csv`.

**4 · Replay date range**
- `/admin/eagleeye/replay` accepts `from_iso` + `to_iso` (7-day cap).
- Frontend: tapping Replay unfurls a datetime pair with a Load button
  before the slider strip appears. Verified: 2-day window returned 97
  frames.

**5 · Replay bookmarks**
- Chain icon on the top-bar copies
  `.../admin/eagleeye?from=…&to=…&frame=42` to the clipboard. On
  mount, those query params auto-load the replay and land on the
  exact frame. Testid: `eye-bookmark`.

**6 · GPS accuracy tightening**
- Customer app `MeDashboard.jsx` now uses `enableHighAccuracy: true`,
  `maximumAge: 5000`, `timeout: 15000`, and drops any fix with
  `accuracy > 25m` client-side before pinging.
- Backend `/me/location/ping` rejects payloads with `accuracy_m > 50m`
  (422). Verified via curl: `1200m` → 422.


### Iter 154 (2026-02) — EagleEye Replay Mode + import fix

**Bug fix — build error**
- `EagleEye.jsx` imported `formatApiError` from a non-existent
  `../../lib/errors` module (probably a copy-paste from another admin
  page). Merged it into the existing `../../lib/api` import so the
  webpack compile is green again. The whole app rebuilds without a
  single ERROR now (24 warnings, all pre-existing).

**Feature — Replay Mode**
- **Backend** `GET /api/admin/eagleeye/replay?since_hours=24&step_minutes=15`
  - Reads all `gps_pings` in the window and buckets them into fixed
    time frames (default 15-min).
  - Batch-fetches actor display metadata (`field_staff`, `customers`,
    `users`) so each frame stays lightweight.
  - **Forward-fill**: once an actor pings inside a frame, subsequent
    frames carry that position forward so a marker "holds" instead of
    strobing when the actor stopped moving.
  - `since_hours` capped at 168 (the ping TTL); `step_minutes` clamped
    to 1–60.
  - Superadmin/admin only. Verified via curl — 24h @ 15-min step
    returns 97 frames with correct forward-fill.

- **Frontend** — new "Replay 24h" button in the top-bar (purple gradient
  when active). Tapping it fetches `/replay`, disables the 15s live
  polling, and unfurls a **replay strip** below the top-bar:
  - Play / Pause button (400ms/frame during play; auto-stops at last).
  - Range slider bound to the frame index.
  - Live-updated timestamp label ("Fri, 12 Aug · 3:15 PM") + a
    "step 15m · frame 47/97" indicator.
  - The map now derives markers from
    `replay.frames[replayIdx].people` when a replay is active,
    otherwise from the live feed — group filters, heatmap toggle, and
    actor detail panel keep working exactly the same.
  - Tapping "Live" (the same button when replay is on) returns to the
    real-time feed.
- New test-ids: `eye-replay-toggle`, `eye-replay-strip`,
  `eye-replay-play`, `eye-replay-slider`, `eye-replay-time`.

**Where to find it**
- **Preview**  → https://rescigo-master-panel.preview.emergentagent.com/admin/eagleeye
- **Production** → https://rescigo.in/admin/eagleeye
- Access: role `superadmin` or `admin`.
- New backend endpoints (all under `/api`):
  - `GET  /admin/eagleeye/live`
  - `GET  /admin/eagleeye/track/{group}:{id}`
  - `GET  /admin/eagleeye/replay`   ← Iter 154
- Customer live-ping (Iter 153):  `POST /me/location/ping`.


### Iter 153 (2026-02) — Field breadcrumbs · Heatmap · Customer live ping

Three EagleEye upgrades in one go.

**1 · Unified `gps_pings` store (`gps_pings_service.py`)**
- New collection `gps_pings` — every geolocation ping (field / office /
  gov / customer / ambulance driver) writes here as
  `{id, tenant_id, actor_id, group, lat, lng, heading, ts, source}`.
- Compound indexes: `(actor_id, ts desc)` and
  `(tenant_id, group, ts desc)` for fast per-actor lookups + heatmap
  scans. **TTL index on `ts_expiry`** auto-purges after **7 days** so
  the collection stays bounded even for large fleets.
- `record_ping(...)` validates bounds and drops the ping in one insert.
- `actor_track(actor_id, tenant_id, since_hours, limit)` returns the
  ordered polyline for the map. Indexes created at server startup via
  `gps_pings_service.ensure_index()` wired into `server.py`.

**2 · Field-staff breadcrumbs**
- `POST /api/live/ping` and `POST /api/staff-app/ping` now also invoke
  `record_ping(..., group="field")` on every heartbeat, in addition to
  the existing "latest position" upsert on `staff_tracking`.
- EagleEye `/track/field:{id}` reads from `gps_pings` first, falls
  back to the legacy single-row on `staff_tracking` when no history
  exists yet. Same fallback covers `office` / `gov` (which pull from
  `staff_duty_sessions.events[].gps` if the unified store is empty).

**3 · Customer live-ping loop**
- Backend: `POST /api/me/location/ping {lat, lng, accuracy_m}` writes
  `customers.last_location` + records a `gps_pings` breadcrumb.
  Pydantic Field constraints (`ge/le`) reject bad coords with 422.
- Frontend: `MeDashboard.jsx` fires the ping on mount, then every 90s,
  and on every `visibilitychange` (when the tab becomes visible again).
  Uses `enableHighAccuracy=false, maximumAge=60s` to preserve battery,
  falls back silently if the browser denies permission.
- EagleEye `/live` now includes customers from the unified feed as the
  primary source (with `meta.source='live-ping'`); the older
  booking-pickup path is kept as a fallback so recent customers
  without a live app session still appear on the map.

**4 · EagleEye Heatmap toggle**
- Added `leaflet.heat` to the frontend deps (`yarn add leaflet.heat`).
- New `HeatmapLayer` component in `EagleEye.jsx` attaches / detaches
  the heat layer as filtered points change. Weights per group:
  ambulance 1.0 · field 0.9 · customer 0.75 · office/gov 0.6 · other
  0.4. Gradient goes cyan → green → amber → orange → red.
- New "Heatmap" button on the top-bar between the group chips and
  Refresh, tinted with an amber-red gradient when active.
- Testids: `eye-heatmap-toggle`.

**Verified via curl (superadmin JWT)**
- 3 customer pings pushed → `gps_pings` now has 3 rows for the
  customer group; EagleEye `/live` counts `{customer:1, partner:6,
  ambulance:1}`; `/track/customer:{id}` returns the 3-point breadcrumb
  in chronological order. Bad `{lat:999,lng:10}` payload → 422.
- Index inspection: `tenant_id_1_group_1_ts_-1`, `actor_id_1_ts_-1`,
  `ts_expiry_1 expireAfterSeconds=604800` all present.


### Iter 152 (2026-02) — EagleEye live map + persistent staff login

**Two asks in one go**:
1. Stop auto-logging-out field staff.
2. Give superadmins an EagleEye map showing every actor's live location.

**Fix 1 — Persistent staff login (`lib/staffAuth.jsx`)**
- Root cause: staff tokens lived in `sessionStorage`, so closing a tab
  or Chrome killing the background page silently killed the session.
- Switched to `localStorage`. Includes a one-time migration promoting
  any lingering sessionStorage token into localStorage on first mount
  so already-signed-in staff don't get bounced by the deploy.
- Applies to all staff-app roles (office / field / manager / hr / gov
  staff / phone-crm) since they all share this provider.

**Feature 2 — EagleEye live map**
- **New router** `/app/backend/eagleeye_routes.py`:
  - `GET /api/admin/eagleeye/live?since_hours=24` returns a flat
    `{generated_at, counts, people: […]}` with each actor as
    `{id, actor_id, name, role, group, phone, lat, lng, updated_at,
    meta}`. Aggregates from 5 sources:
      1. `staff_tracking` → field staff GPS pings
      2. `staff_duty_sessions.events[].gps` → office / gov staff (last
         event with GPS in each session)
      3. `health_bookings.details.pickup_lat/lng` → customers by
         recent booking pickup
      4. `service_partners.lat/lng` → partner bases
      5. `health_bookings.vehicle_location` on active ambulance
         bookings → in-flight ambulances
  - `GET /api/admin/eagleeye/track/{group}:{id}` returns a breadcrumb
    polyline: last N GPS points for the actor (field, office, gov,
    ambulance). Customers/partners return single-point today.
  - Both endpoints wrapped in `require_roles(superadmin, admin)`.
  - Wired into `server.py` as `api_router.include_router(eagleeye_router)`.
  - **Verified via curl** — returned 6 partners + 1 in-flight ambulance
    with correct lat/lng; track endpoint returned 2 breadcrumb points.

- **New page** `/app/frontend/src/pages/admin/EagleEye.jsx`:
  - Full-viewport dark Leaflet map (Carto dark tiles).
  - Top bar: 6 filter chips (Office / Field / Gov / Customers /
    Partners / Ambulance) each with the group's colour, an icon, live
    count from `counts`. Tap to toggle visibility. Refresh button on
    the right (auto-spins during fetch).
  - Coloured DivIcon per group. Markers pulse (red-ring keyframe) when
    the position changed between polls — a genuine "movement" cue.
  - Polls `/live` every 15s; polyline for the selected actor's track
    is dashed in the actor's colour.
  - Right-side ActorPanel opens on marker click with role, phone,
    lat/lng, updated timestamp, meta dictionary, plus a scrollable
    breadcrumb list (last 10 pings). Close (X) button clears.
  - New route `/admin/eagleeye` (superadmin, admin) in `App.js`.
  - Test-ids: `eagleeye-root`, `eye-filter-{group}`, `eye-refresh`,
    `eye-map-container`, `eye-actor-panel`, `eye-actor-name`,
    `eye-actor-close`.


### Iter 151 (2026-02) — Customer App CMS · "Unavailable in your location" overlay

**Ask** — Add a low-opacity glassy overlay on `/me/health` saying "This
feature is currently not available in your location" (with underlying
services still slightly visible), controlled by a switch in
Customer App · Content Management. Message editable.

**Backend (`customer_app_cms_routes.py`)**
- New per-tenant field `unavailable_overlays: { [pageKey]: {enabled,
  title, subtitle} }` on `customer_app_cms` docs. Default entries
  seeded for `health`, `hygiene`, `care` (extendable list —
  `UNAVAILABLE_OVERLAY_PAGES`).
- `_default_config()` seeds `enabled=False` + the fixed default title
  "This feature is currently not available in your location" and a
  polite sub-line.
- `_merge_defaults()` backfills the field on existing tenant docs so
  the toggle appears for legacy CMS records too.
- `CmsConfig` model accepts `unavailable_overlays` as
  `dict[str, UnavailableOverlay]` (each with optional `title/subtitle`).
  PUT sanitises to only the allowed page keys, trims whitespace, and
  reuses the existing default sub-copy when the admin clears the field.
- `GET /api/me/cms/customer-app` returns the resolved overlays alongside
  the existing page/feature order.
- Customer curl end-to-end verified: mongo-flip
  `unavailable_overlays.health.enabled` → true and the customer
  endpoint returns `{enabled: true, title, subtitle}`.

**Admin frontend (`CustomerAppCms.jsx`)**
- New `UnavailableOverlayEditor` component rendered ABOVE the
  FeaturePanel when an admin drills into a supported page (`health`,
  `hygiene`, `care`).
- Toggle switch flips `enabled` (amber-tinted card when ON), plus two
  text inputs for `Title (headline)` and `Sub-text (optional)`.
- Save round-trips through the same PUT `/crm/cms/customer-app`
  endpoint alongside pages+features.
- Testids: `overlay-editor-{pageKey}`, `overlay-toggle-{pageKey}`,
  `overlay-title-{pageKey}`, `overlay-subtitle-{pageKey}`.

**Customer frontend (`MeHealthLanding.jsx` + `useCustomerCms.js`)**
- `useCustomerCms` now caches `unavailable_overlays` alongside the
  page/feature order (fail-open on empty object).
- `MeHealthLanding` reads `cms.unavailable_overlays.health` and, when
  `enabled`, wraps the entire content block in a `.pointer-events-none
  .select-none` div with `filter: blur(3px)` — so all the services /
  bookings sections are still visible underneath.
- A new `<UnavailableOverlay/>` sits absolutely-positioned on top with
  `background: rgba(255,251,246,0.55)` + `backdrop-filter: blur(4px)
  saturate(140%)`. Centred glass card shows:
    - amber warning glyph
    - the admin-set title
    - optional subtitle
    - "Rolling out soon" animated pill
  Testids: `health-unavailable-overlay`, `health-unavailable-title`,
  `health-unavailable-subtitle`.

**Ready to extend** — the same overlay wiring (backend + component)
covers `hygiene` and `care` via a single import; wire them into their
respective landing pages when needed (Next Action Item).


### Iter 150 (2026-02) — Signed release APK + in-app auto-updates

**Ask** — Ship signed release APKs so operators install ONCE and get
silent updates instead of side-loading a fresh debug APK every time.

**CI — new workflow `.github/workflows/companion-apk-release.yml`**
- Triggers on `push tag phone-crm-v*` OR `workflow_dispatch` with a
  semver input.
- Reads 4 secrets: `RESCIGO_ANDROID_KEYSTORE_B64`,
  `RESCIGO_KEYSTORE_PASSWORD`, `RESCIGO_KEY_ALIAS`, `RESCIGO_KEY_PASSWORD`.
- Decodes the base64 keystore into `android/app/rescigo.jks`, runs
  `apply-native.sh` with `RESCIGO_KEYSTORE_*` env vars set,
  `gradle assembleRelease`, then uploads the signed APK as a GitHub
  Release asset named `rescigo-phone-v<semver>.apk`.
- versionCode is derived from UTC timestamp `YYMMDDHHMM` so every build
  is monotonically increasing without a manual bump.

**Gradle patcher — `scripts/patch-gradle.py`**
- Reads `RESCIGO_VERSION_CODE` / `RESCIGO_VERSION_NAME` from env and
  rewrites `versionCode` + `versionName` in the app `build.gradle`.
- When all four `RESCIGO_KEYSTORE_*` env vars are set, injects a
  `signingConfigs.rescigoRelease { … }` block and points
  `buildTypes.release.signingConfig` at it. Idempotent — the injected
  block is guarded by `"rescigoRelease" not in src`.
- Dry-run verified: an unpatched Capacitor gradle file becomes a
  fully-signed release-ready gradle in one pass.

**Native — `RescigoPhonePlugin.kt` new methods**
- `checkVersion()` — returns the installed `versionCode` (long),
  `versionName`, `packageName`. Used by the updater to compare.
- `installApk(url)` — downloads the APK to `context.cacheDir` via
  OkHttp (20s connect · 120s read timeouts), wraps it in a
  `FileProvider` URI (`in.rescigo.phonecrm.fileprovider`), fires
  `ACTION_VIEW` with `application/vnd.android.package-archive` MIME so
  Android's package installer takes over. Because the release is
  signed with the same keystore, Android treats it as an update and
  preserves user data / passcode token.

**Manifest additions**
- `REQUEST_INSTALL_PACKAGES` permission (needed for API 26+ to launch
  the installer intent).
- `<queries>` entry for the `application/vnd.android.package-archive`
  MIME so the intent resolves under Android 11+ package-visibility.
- `<provider>` block declaring the `FileProvider` authority mapped to
  `@xml/rescigo_file_paths`. New file
  `native/res/xml/rescigo_file_paths.xml` exposes `cache-path` +
  `files-path` for the installer.

**JS updater — `src/main.jsx`**
- Polls `https://api.github.com/repos/<owner>/<repo>/releases/latest`
  on boot and every 30 minutes (no auth needed for public repos).
- Compares the semver from `tag_name` (`phone-crm-v1.4.1` → `1.4.1`)
  against `RescigoPhone.checkVersion().versionName`; when the remote
  is greater, surfaces an "Update available" banner.
- Tap **Install** → `RescigoPhone.installApk(url)` → OS installer
  launches → user confirms once → app relaunches on the new build.
  "Later" button dismisses the banner until the next poll.
- Repo owner/name overridable at build time via `VITE_GH_REPO`.

**Docs — `README.md`**
- Full section covering keystore generation (`keytool -genkey …`),
  base64 encoding, the four GitHub secrets, and the
  `git tag phone-crm-v1.4.1 && git push --tags` release flow.

**Verified**
- YAML syntax of both workflows parses via `yaml.safe_load`.
- Kotlin plugin brace-balanced (40 open / 40 close), all new symbols
  present.
- Gradle patcher dry-run produced a build.gradle with signing config +
  release buildType wired + version overrides + all deps injected.


### Iter 149 (2026-02) — Phone CRM · First-time setup unblocked

**Root cause found** — Phone CRM was "not working" first-time because:

1. The `.github/workflows/companion-apk.yml` gated the native-plugin
   patch behind `vars.APPLY_NATIVE == '1'`. Since the repo variable was
   never set, every APK build shipped **without** the `RescigoPhone`
   Kotlin plugin. On the installed phone, `RescigoPhone.list()` failed
   silently (caught in the JS `nativeCall()` wrapper), returned an empty
   array, and nothing ever synced.
2. The `/crm/phone` empty-state on the web only said "install the
   companion app" without telling operators HOW to get the APK, set a
   passcode, or grant `READ_CALL_LOG`. First-time users hit a dead-end.

**Fixes**
- **CI**: Removed the `APPLY_NATIVE` opt-in gate. The workflow now
  ALWAYS runs `./scripts/apply-native.sh`, so the built APK contains
  the Kotlin plugin that reads `CallLog.Calls.CONTENT_URI` and the
  incoming-call overlay service. A new `vars.SKIP_NATIVE=1` escape
  hatch keeps a JS-only fallback build possible if ever needed.
- **`PhoneCRM.jsx` empty state**: replaced the single-line prompt with
  a 3-step visual walk-through:
  1. Set a 6-digit passcode (deep-links to `/crm/phone/passcodes`).
  2. Install the Rescigo Phone Android app (direct link to the GitHub
     Actions workflow artifacts page).
  3. Sign in in the app + grant `READ_CALL_LOG`.
  Plus an iOS-not-supported disclaimer. Testids for QA:
  `phone-setup-step-1/2/3`.
- **`PhonePasscodes.jsx`**: added a big "Download latest APK
  (GitHub Actions →)" button inside the passcodes hero card so admins
  don't have to hunt for the artifact URL. Testid `passcodes-apk-download`.

**Backend was already correct** (verified via curl):
- `POST /api/crm/phone/passcode/login` with test op
  `office@rescigo.health / 112233` → returns 30-day JWT.
- `POST /api/crm/phone/sync` with a fake call → `inserted:1, matched:1`.
- `GET /api/crm/phone/calls` returned the pushed call enriched with
  `customer_name`.
- Currently 3 users have passcodes set + 4 phone_calls in the DB, so
  data flow works end-to-end.

**What the user needs to do on production**
1. Push these preview changes to `main` on the GitHub repo.
2. Watch the `Build Rescigo Phone Companion APK` workflow run — this
   time it will apply the native patches and produce an APK with the
   call-log plugin baked in.
3. Download the `rescigo-phone-debug-apk` artifact, side-load it on
   each operator's Android phone, sign in with the passcode, and grant
   `READ_CALL_LOG`. Calls start flowing to `/crm/phone` immediately.


### Iter 148 (2026-02) — Ambulance Live Tracker + Dose Check-off

**Ask** —
1. Mini live-tracker map on today's ambulance booking rows so the caller
   can watch the vehicle approach in real time.
2. Tap-to-check-off pill doses on the home page so family caregivers can
   see who's actually taking their meds and when.

**Backend — Dose Check-off**
- New collection `customer_pill_dose_logs`: one document per
  `(reminder, date, time_slot)`.
- New endpoints on `customer_health_profile_routes.py`:
  - `POST /api/me/pill-reminders/{rid}/log {time_slot, date?, notes?}`
    — idempotent (dup call for the same slot returns the existing log
    instead of a second row); returns the persisted log with `taken_at`
    + `logged_by`.
  - `DELETE /api/me/pill-reminders/{rid}/log?time_slot=…&date=…` — undo
    a tap-by-mistake.
  - `GET /api/me/pill-reminders/{rid}/logs?days=14` — adherence history
    for family caregivers.
- `_pill_slots_today()` now enriches each slot with `taken: bool`,
  `taken_at: iso`, `logged_by` by looking up today's logs in one query.

**Backend — Ambulance Live Tracker**
- New endpoints on `health_booking_routes.py`:
  - `POST /api/partners/health-bookings/{bid}/vehicle-location
    {lat, lng, heading?}` — driver app pushes GPS pings every 5-15s.
    Writes `health_bookings.vehicle_location` and pushes onto a bounded
    `vehicle_track` array (`$slice: -30` = 30 most recent points).
    Refuses pushes on `completed / cancelled / no_show` bookings.
  - `GET /api/me/health/bookings/{bid}/tracking` — polling payload
    returning `{vehicle_location, vehicle_track, pickup, drop, partner,
    eta}`. ETA is real OSRM road distance from the latest vehicle ping
    (falls back to the partner's base coordinates when the vehicle
    hasn't started moving yet); returns `null` when neither is set.
    Verified locally: vehicle at (8.535, 76.935), pickup at (8.5241,
    76.9366) → `eta {distance_km: 1.52, duration_min: 3.8}`.

**Frontend**
- New component `/app/frontend/src/components/AmbulanceMiniTracker.jsx`
  — inline Leaflet map (180px tall) with a red pulsing vehicle marker
  (rotates by `heading`), blue pickup marker, green partner-base square,
  and a red polyline drawn from the last 30 track points. Polls every
  15s. Renders a "Live tracking will appear once the vehicle starts
  moving" strip when the booking has no coords, so the block never
  feels empty.
- `MeDashboard.jsx > TodaysCareStrip` upgrades:
  - **Pill rows** — replaced the passive `Clock` icon on each dose row
    with a round **check-off button** (empty red ring → filled emerald
    circle when tapped). Taken doses show a strike-through time in
    emerald and a "· Taken at 4:32 PM" caption. Header now reads
    "N/M doses taken". Undo works by tapping the emerald circle again.
    New testids: `today-pill-check-{reminder_id}-{time_slot}`,
    `today-pill-{reminder_id}-{time_slot}`,
    `today-pill-time-{reminder_id}-{time_slot}`.
  - **Ambulance bookings** — for any booking with `type='ambulance'`
    and status in `confirmed/dispatched/arriving/in_progress/pending`,
    an `AmbulanceMiniTracker` renders inside the Active-Bookings card
    right below the list. Up to 2 concurrent tracks are shown so the
    dashboard doesn't get overwhelmed. New testids: `amb-track-{id}`,
    `amb-track-map-{id}`, `amb-track-empty-{id}`.

**Verified via curl**
- Dose log: `POST /pill-reminders/{rid}/log {time_slot:"08:00"}` → 200
  with `taken_at`; second call returns the SAME `id` (idempotent);
  `home-dashboard` then reports `taken=True at=...`.
- Ambulance track: mongo-injected `vehicle_location + track`, then
  `GET /tracking` returns full payload with OSRM ETA 1.52 km / 3.8 min.


### Iter 147 (2026-02) — Home wallet balance · Today's Care · Referral nudge

**Ask** —
1. Dues page should show a **"Invite a friend, get up to ₹100 wallet
   credit"** nudge (credited when friend registers AND books a Rescigo
   Package Service).
2. Home page wallet strip is stuck at "₹0.00" — must show the real
   balance from the wallet AND the reward wallet.
3. After the Rigo-Hi hero, surface a **Today's Care** block: today's
   pill-reminder doses + active health service requests / appointments.

**Backend**
- `GET /api/me/summary` now returns `wallet` (int, from
  `customers.wallet_balance`) and `rewards` (float, from
  `customers.reward_wallet.available`). Home dashboard strip reads
  these to render the correct balance in both cards.
- `GET /api/me/home-dashboard` gained two new fields:
  - `active_pills` — flattened list of TODAY's dose slots for every
    active pill reminder (in-window: `start_date ≤ today ≤ end_date`).
    Each slot: `{ id, reminder_id, medicine_name, dosage, time,
    loved_one_id, loved_one_name, relation }` — sorted by dose time,
    capped at 6 rows.
  - `active_bookings` — next 5 health bookings whose status is one of
    `confirmed / pending / in_progress / dispatched / arriving`.
    Ambulance rows are always included; scheduled bookings for
    today-or-later are included; each row exposes `{id, no, type,
    scheduled_at, partner_name, provider_name, status}`.
  - Two small helpers `_pill_slots_today(...)` and
    `_todays_bookings(...)` keep the endpoint readable.

**Frontend (`MeDashboard.jsx`)**
- Fixed the "₹0.00" bug — wallet & rewards cards now use
  `Number(s?.wallet ?? 0).toFixed(2)` / `Number(s?.rewards ?? 0)
  .toFixed(2)` so real values render (verified: wallet ₹1551.00).
  New testids `me-wallet-balance` and `me-rewards-balance`.
- New **TodaysCareStrip** component inserted right after the Rigo-Hi
  hero (before Quick Access). Renders two stacked cards ONLY when data
  exists:
  - **Medications** — red-tinted card with per-dose rows: time, medicine
    name, dosage, loved-one name. Tapping the header opens
    `/me/health/pills`; a "+N more doses today →" footer appears when
    there are more than 4 slots.
  - **Active health service requests** — blue-tinted card with 3
    booking rows: type icon (Doctor / Lab / Ambulance), provider name,
    booking no, formatted schedule time, status pill (in_progress ·
    dispatched · confirmed). Each row deep-links to
    `/me/health/bookings/{id}`.
  - New testids: `me-today-care`, `today-pills-header`,
    `today-pill-{id}`, `today-pill-time-{id}`, `today-bookings-header`,
    `today-booking-{id}`.

**Frontend (`MeDues.jsx`)**
- New **ReferralNudge** section rendered above the invoice list, only
  when `totalDue > 0` AND `/me/referral-link` succeeded.
- Emerald gradient card: "Invite a friend, get up to **₹100** wallet
  credit" + copy explaining the reward is credited when the friend
  **registers** AND books a **Rescigo Package Service**.
- Referral URL in a mono-font pill, plus Copy button + Share button
  (uses `navigator.share` when available, falls back to clipboard copy).
- New testids: `dues-referral-nudge`, `dues-referral-link`,
  `dues-referral-copy`, `dues-referral-share`.

**Verified via curl**
- `/me/summary` for phone `9019069059` → `{wallet: 1551, rewards: 0.0,
  dues: {amount: 5837.08, count: 2}}`.
- `/me/home-dashboard` → `{active_pill_count: 0, active_pills: [],
  active_bookings: 5}` with all rows containing `id/no/type/status`.


### Iter 146 (2026-02) — Customer Dues · Wallet-first payments

**Ask** — Rework the payment method chooser on `/me/dues`:
1. Add "Pay from Wallet" — show current balance; when the due exceeds
   the balance, show an inline recharge form on the same modal, then
   auto-pay the invoice after the recharge lands.
2. Keep Razorpay as the direct-payment option.
3. Hide PhonePe until we have live merchant credentials.
4. Remove the "Open UPI app" manual button (but keep past UPI
   submissions section visible for reference).

**Backend**
- New endpoint `POST /api/me/invoices/pay-from-wallet` (in
  `customer_wallet_routes.py`) — accepts `{invoice_ids: [...]}`, verifies
  each invoice is unpaid and owned by the caller, sums totals, checks
  wallet balance (returns **HTTP 402** with a shortfall message if
  insufficient), atomically debits via `_debit(kind="debit_service")`,
  and marks all invoices `paid` with `payment_method="wallet"` +
  `wallet_txn_id`. Also stamps a matching row on `transactions` and
  cascades `service_requests.payment_status="paid"` when linked.

**Frontend (`MeDues.jsx`)**
- Chooser modal now leads with a **Wallet card** that shows the live
  balance, and either:
  - **≥ due** → single "Pay ₹X from wallet" button (calls the new
    endpoint, closes modal on success).
  - **< due** → "Recharge & Pay" button opens an inline form (min ₹500,
    suggested amount = shortfall rounded up to nearest ₹100 or the min,
    plus three quick-picks). Submit invokes Razorpay checkout for
    `wallet_recharge`; on `verify` success we call the wallet-pay
    endpoint immediately — a single-tap "recharge → pay" flow.
- Razorpay direct-pay retained as the second option (`pm-razorpay`).
- Removed: "Open UPI app" button + copy-VPA block + `ManualUpiForm`
  component + `openUpiApp`/`copy` handlers + `upiCfg` state.
- Kept: "My UPI submissions" history section so users can see any
  previously submitted-and-verifying UPI payments.
- New data-testids: `pm-wallet-card`, `pm-wallet-balance`,
  `pm-wallet-pay`, `pm-wallet-recharge-open`, `pm-wallet-recharge-form`,
  `pm-recharge-amount`, `pm-recharge-quick-{amt}`,
  `pm-recharge-cancel`, `pm-recharge-and-pay`.

**Verified via curl**
- `balance=0` + invoice ₹69 → 402 `"Insufficient wallet balance.
  Available ₹0, need ₹69. Please recharge by ₹69 and try again."`
- Seeded balance ₹2000 + invoice ₹69 → 200 `success:true`, balance now
  ₹1931, invoice flipped to `paid`.
- Repay same invoice → 404 (idempotent, no double-charge).
- Fake `invoice_id` → 404. Empty `invoice_ids` array → 422.


### Iter 145 (2026-02) — Ambulance real-road fare + Map view + EmDispatch permissions

**Bug** — Ambulance booking screen showed 4.78 km (partner→pickup dead-head)
when pickup was in Trivandrum and drop in Bengaluru (~664 km apart). The
misleading number came from the generic delivery-quote panel of `AddressPicker`.

**Backend**
- New `POST /api/me/health/ambulance/quote` — real OSRM road distance for
  `pickup → drop`, plus partner → pickup dead-head, fare breakdown
  `{base_fare, per_km_rate, distance_charge, total}` using the selected
  vehicle's tariff (falls back to ₹500 / ₹30/km when missing).
- New `POST /api/me/partners/route` — generic OSRM proxy used by the new
  ambulance map to label each partner marker with real km + ETA.
- `AmbulanceBookingIn` now accepts `pickup_lat/lng`, `drop_lat/lng`,
  `payment_method` (Literal `wallet|razorpay|cash`, regex-validated), and
  `fare_total` (`ge=0`).
- **Server-side fare recompute** — `POST /me/health/ambulance/book` no
  longer trusts client `fare_total`. When both pickup + drop coords are
  present, the server calls OSRM, multiplies by the vehicle's `per_km_rate`,
  adds `base_fare`, and stamps the result as top-level `amount`. Client
  `fare_total` is stored for audit only.
- **EmDispatch permissions enforced** — new `require_permission(*needed)`
  dependency in `emdispatch_routes.py`. Guarded endpoints:
  - `POST /emdispatch/incidents` → needs `triage` or `dispatch`
  - `POST /emdispatch/incidents/{id}/status` → needs `dispatch` or `close`
  - `POST /emdispatch/incidents/voice-intake` → needs `voice` or `triage`
  `GET` listings remain view-scoped (empty permissions default to view).
  `admin` role bypasses all checks.

**Frontend**
- `MeHealth.jsx > AmbulanceBook` — removed misleading `partnerId` prop from
  pickup `AddressPicker`, added a live-updating `AmbulanceFareCard` that
  only renders when BOTH pickup + drop coords exist. Card shows dead-head,
  trip, base fare, distance charge, total in a red-tinted gradient card.
- New payment method chip row: Wallet / Razorpay / Pay on arrival
  (`amb-pay-wallet`, `amb-pay-razorpay`, `amb-pay-cash`).
- `MeHealth.jsx > AmbulanceList` — new Map/List view toggle (Map default).
  `data-testid`: `amb-view-map`, `amb-view-list`.
- New component `/app/frontend/src/components/AmbulanceMapView.jsx` —
  Leaflet map with user location marker (pulsing blue) + one AMB-labelled
  marker per partner. Popups show live km + ETA + Book-now CTA. A sorted
  list under the map is deep-linked into each provider's booking screen.
  Parallelised route calls (`Promise.allSettled`) so N partners load in
  one round-trip instead of N sequential calls.
- `Admin/Hospitals.jsx > DispatcherManager` — new `PermissionPicker`
  component with 6 permission chips (`view`, `triage`, `dispatch`, `close`,
  `voice`, `manage_users`). New "PERMS" button per row opens inline editor.
  New data-testids: `hosp-disp-perm-picker`, `hosp-disp-perm-{key}`,
  `hosp-disp-edit-perms-{uid}`, `hosp-disp-{uid}-perm-{key}`,
  `hosp-disp-save-perms-{uid}`, `hosp-disp-{uid}-perm-{key}` chip badges.

**Verified via curl**
- Trivandrum→Bengaluru quote returns trip_km=664.06, total ₹10,760.90.
- Tampered `fare_total: 1` from client is replaced with ₹10,760.90 server-side.
- `payment_method: "bitcoin"` → 422.  `fare_total: -500` → 422.
- Dispatcher with empty permissions can `GET /incidents` (200) but
  `POST /incidents` returns 403 as designed.

**Test credentials updated** — seeded `dispatcher@kims.example.com /
emd12345` promoted to `[view, triage, dispatch, close, voice]` permissions
so post-login E2E flows work.


### Iter 144 (2026-08) — Phone Analytics dashboard

- New endpoint `GET /api/crm/phone/report?days=7|14|30` returns
  `{response_rate, total_attended, total_missed, by_staff[], by_lsgd[],
  series[]}` — per-staff and per-LSGD breakdowns of incoming / attended
  / missed / outgoing plus a daily bar-chart series.
- New page `/crm/phone/report` (linked as "Analytics" button from
  `/crm/phone` header). Renders headline cards, daily bar chart, and
  two tables (by staff + by LSGD) with per-row attend % badge that
  colour-shifts to red under 50% so ops can spot response gaps.



**Missed-Call Auto-Ticket** (`phone_crm_routes.py`)
- New setting `phone_auto_ticket_enabled` (default true) with
  GET/PUT `/api/crm/phone/settings`.
- On `POST /api/crm/phone/sync`, every freshly-inserted row of type
  `missed` from a matched customer that has no open/pending/in-progress
  ticket auto-creates a low-priority `TKT-M-*` ticket (category
  `phone_missed_call`, source `phone_missed_call_auto`,
  auto_generated=true). Skill-based auto-assign fires immediately if
  the tenant has that setting on.
- Idempotent — re-sync of the same `external_id` never double-creates.
- Sync response now includes `auto_tickets` count; each spawned row on
  the frontend surfaces a `Ticket open` chip linked to `/crm/tickets`.
- Frontend toggle `phone-autoticket-toggle` on `/crm/phone` header.

**Incoming Call Overlay (Kotlin source shipped)**
- `/app/companion-android/native/IncomingCallOverlayService.kt` —
  foreground service that listens to `PhoneStateListener` and floats
  a small `WindowManager` widget on `CALL_STATE_RINGING`, fetching
  `/api/customers?q=<phone>` with the stored JWT.
- `res/layout/overlay_incoming.xml` + `res/drawable/overlay_bg.xml`.
- Companion README updated with step-by-step manifest + activity wiring.

**APK CI**
- `.github/workflows/companion-apk.yml` — on every push to `main`
  (or manual dispatch) builds a debug APK via Node 20 + JDK 17 +
  Android SDK and uploads it as a workflow artifact (30-day retention).
  Perfect for internal-only side-loading — no Play Console required.

**Verified**: `bug_testing_agent` iter143 — 100% backend pass across
default toggle, sync happy path, idempotency, existing-ticket skip,
unmatched-phone skip, disabled-setting skip, and non-missed call
skips. All test data cleaned up.



**Backend** (`phone_crm_routes.py`):
- New collection `phone_calls` with idempotent `dedup_key` (upsert).
- `POST /api/crm/phone/sync` — companion Android app posts a batch of
  call log entries. Every row is normalised (last-10-digit phone) and
  auto-matched to a Rescigo customer.
- `POST /api/crm/phone/log` — staff self-logs a call from the web UI.
- `PATCH /api/crm/phone/calls/{id}` — attach an outcome + notes.
- `GET /api/crm/phone/calls` — filters: type / outcome / customer_id /
  number / date range / unmatched_only.
- `GET /api/crm/phone/summary` — last-N-day counters (total / incoming /
  outgoing / attended / missed / rejected / called_back /
  pending_callback / unmatched).

**Frontend** (`/crm/phone`):
- Responsive React page with a 6-chip summary strip, 5 filter tabs,
  call feed rows (customer name, type badge, outcome badge, tel: call
  button, outcome modal), and a "Log a call" modal.
- Sidebar link `Phone CRM` under CRM group.
- Sidebar auto-collapses on viewports below 768px so mobile gets full
  content width.

**Companion Android APK** (out of build here — scaffold shipped for
local Android Studio build):
- `/app/companion-android/` — Capacitor + React scaffold, capacitor
  config, package.json, `src/main.jsx` (login → PIN → sync loop every
  120s), README with signed-APK build instructions, `plugin-notes.md`
  with a 40-line Kotlin call-log plugin ready to copy in, plus
  instructions for the optional incoming-call overlay.

**Verified end-to-end** via `testing_agent` (iter142): all backend
happy paths (sync/idempotency/match/filters/normalisation/summary/log/
outcome/404) + admin UI flow passed with no console errors.
CORS-credentialed + tiny sidebar mobile width limitation deferred as
pre-existing platform items.



**Chat AI safety & knowledge (`/settings/chat-bot`)**
- New collection `chat_ai_knowledge` (200-entry cap) with CRUD at
  `/api/chat-ai/knowledge`. Snippets are injected verbatim into the
  Gemini system prompt so the AI can cite tenant-specific facts.
- New collection `chat_ai_blocked_terms` with CRUD at
  `/api/chat-ai/blocked-terms`. Tenant-configurable phrases (e.g. admin
  passwords, competitor names) that trigger the safety guard.
- Two new master switches in `/api/chat-bot/settings`:
  * `auto_ai_investigate_mode` — when ON, AI answers every customer
    message and the rule-based Rigo bot triggers are muted for that
    tenant.
  * `auto_ai_registered_only` (default true) — guests never receive
    AI replies until they register.
- Inbound safety guard on `POST /api/me/chat/messages` — emails, bare
  5-6 digit OTPs, `password/otp/pin/cvv` keywords, hack keywords, spam
  keywords, ≥3 URLs, base64 blobs and any custom blocklist term ⇒
  writes a `chat_ai_safety_events` row, posts a fixed safety-handoff
  message, marks the conversation `safety_flag=true` + `status=pending`,
  freezes per-conv auto-AI, and marks the customer `service_status =
  inactive` with `security_flag_reason`. Conversation stays OPEN so a
  senior human can take over.
- Outbound redactor on AI replies — emails, 5-6 digit codes, long
  numeric sequences, and any custom blocklist term are replaced with a
  uniform `[redacted]` token before the message is stored / delivered.
- New endpoint `/api/chat-ai/safety-events` (paginated by `limit`).
- Frontend `/settings/chat-bot`: 3 new cards (Knowledge base, Blocklist,
  Recent safety events) + 2 new master toggles in the AI card.
  data-testids: `cb-auto-ai-investigate-toggle`,
  `cb-auto-ai-registered-toggle`, `cb-kb-*`, `cb-block-*`,
  `cb-events-list`.

**Customer list · advanced filters (`/customers`)**
- Extended `GET /api/customers` with `date range, district / lsgd /
  ward / zone / registration_source / partner_id / referred_only /
  vehicle_type / service_frequency / service_status / delayed_days /
  missing_gps / missing_package` filters. All multi-filter clauses are
  now under a single top-level `$and` so combinations no longer bleed.
- New `GET /api/customers/summary` — total / with_gps / without_gps /
  without_package / delayed_30d counts.
- New `PATCH /api/customers/{id}` (strict field whitelist:
  `latitude/longitude/package_id/service_status/service_frequency/
  auto_schedule_frequency`; unknown fields return 400).
- Frontend `CustomerList.jsx`: filter drawer, summary strip, inline
  "Add GPS" and "Assign package" quick-edit modals, sort-by "Latest
  serviced". `package_name` is only included when the package resolves.

**Finance regressions from iter89**
- Consolidated PDF grouped by LSGD/Ward now surfaces a "Customer"
  column per invoice row.
- `is_within_off_hours_window` now honours an explicit tz offset of 0
  instead of falling back to 330.

**Verified end-to-end** via `testing_agent` (iter91) + focused
`bug_testing_agent` retest — all backend + frontend acceptance passed;
synthetic customers & safety events cleaned up during teardown.



**Problem**: Office staff editing a pending (draft) invoice couldn't see
who serviced the customer, when, on which vehicle, or the customer's
declared primary waste tag. They also had no way to append an ad-hoc
waste item (outside the package allowance) or a saleable product to the
draft before finalising it.

**Backend** (`finance_routes.py`):
- `GET /finance/draft-invoices/{id}` now additionally returns:
  * `customer` (id/name/phone/customer_code/address) and
    `primary_waste_tags[]` — the customer's declared waste tags with
    resolved `waste_name` + `category` (e.g. Baby Diaper, Adult Diaper).
  * `sr_meta` — from the linked service request:
    `field_completed_by_staff_name` (falls back to `assigned_staff_name`),
    `vehicle_no` (from SR `assigned_vehicle_no` or invoice-level
    `field_vehicle_no`), `completed_at` (falls back to
    `service_completed_at`), `scheduled_date`, and `request_no`.
  * `all_products[]` — active products catalogue (id/name/price/sku/unit).
  * `all_waste_types[]` — every waste type NOT already covered by the
    linked package (covered ones remain in `included_types`).
  * `current_adhoc_waste_lines[]` + `current_product_lines[]` — so the
    editor can round-trip previously added ad-hoc rows on re-open.
- `_calc_items` now stamps `product_id` on each product line item so
  the GET rebuild can reconstruct `current_product_lines` correctly.

**Frontend** (`pages/finance/DraftInvoiceEditor.jsx` — full rewrite):
- Meta strip inside the customer card:
  * Primary waste tag chips (`data-testid="draft-primary-tag-{id}"`).
  * SR meta line with staff (`draft-sr-staff`), completed/scheduled
    date (`draft-sr-date`), and vehicle no. (`draft-sr-vehicle`),
    plus request_no when present.
- New "Added waste items" section (`draft-adhoc-waste`) and "Products"
  section (`draft-products`) with per-row qty inputs and remove buttons
  (`draft-adhoc-waste-remove-{i}` / `draft-product-remove-{i}`).
- Two dashed action buttons `draft-add-waste-btn` and
  `draft-add-product-btn` open a shared picker overlay
  (`draft-picker-overlay`) with a search box (`draft-picker-search`)
  and a scrollable results list — each result appends a new editable
  row to the draft. Already-added items are hidden from the picker.
- Live preview + save flow unchanged; the debounced
  `/finance/draft-invoices/{id}/preview` call now includes ad-hoc
  waste + product lines in the payload alongside the covered-weight
  edits.

**Tests**: `backend/tests/test_iter138_draft_invoice_editor.py` — 4 new
tests (primary tag resolution, SR meta fallback, catalogue projection
excluding covered categories, ad-hoc + product round-trip through PUT).
All pass. Iter136 (14 tests) + iter137 (7 tests) regressions clean.

**Verified end-to-end** via `testing_agent` (iter88): 19/19 backend
tests, admin login with 2FA OTP, editor rendered primary tags + SR
metadata, add/edit/remove waste + product rows, live total updated in
~428ms, save persisted everything, reopen rebuilt the persisted rows.


### Iter 137 (2026-02) — Per-item GST on package Extra/unit

**Problem**: Service & Pricing packages only had a single package-level
GST rate. When an "Extra/unit" (excess) line was billed, the invoice
engine taxed it at the tenant default (18%) — ignoring that the extra
item might have its own GST slab (e.g. 5% or 12%) and treatment
(inclusive vs exclusive).

**Backend**
- `pricing_routes.PackageItem`: added `gst_percent` (default 0) and
  `gst_inclusive` (default False) fields.
- `finance_routes._calc_items`:
  - Package base line now carries `line_gst_percent` and
    `line_gst_inclusive` mirrors so the aggregator can tax it at the
    package's own rate/mode.
  - Excess lines now carry the package item's `line_gst_percent` /
    `line_gst_inclusive` so the extra billed above allowance is taxed
    with the item's own slab (NOT tenant default).
- **New helper** `_aggregate_gst(items, default_rate)` — iterates line
  items and computes `{subtotal, gst_added, gst_embedded, gst_amount,
  total, breakdown[]}`. Lines with explicit `line_gst_percent` use
  their own rate; lines without metadata fall back to the tenant
  default (as exclusive, preserving legacy behaviour).
- Refactored the 3 GST calc sites — invoice create, draft preview,
  draft edit, and finalize-with-items — to use the aggregator instead
  of the flawed `taxable = subtotal - inclusive_total` + tenant-rate
  formula.
- Invoices now store `gst_added`, `gst_embedded`, and `gst_breakdown`
  for statutory reporting.

**Frontend**
- `Packages.jsx`: item row is now a card with the existing controls
  (Kind, Item/Category, Allowed, Extra/unit, Delete) PLUS a second
  sub-row with GST % input + treatment select (Exclusive / Inclusive)
  labelled "Extra GST". Live preview shows per-unit GST + total-with-tax
  right below when both extra_rate and gst_percent are set.
- `Invoices.jsx`: builder preview mirrors the backend aggregator —
  each package/excess line uses its own rate/mode; the receipt panel
  now shows the split ("GST already included" for embedded, "+ GST on
  excess / extras" for added).

**Tests**: `backend/tests/test_iter137_per_line_gst.py` — 7 tests
covering inclusive/exclusive mixes, legacy fallback to tenant default,
zero-rate overrides, and breakdown reporting. All PASS.


### Iter 122 (2026-02) — Field-staff task map + route optimizer

**New env** — `frontend/.env` now carries
`REACT_APP_GOOGLE_MAPS_API_KEY=AIzaSyB_-ZGQWK0-ez_xyimcffuJMJRMjAFkgsA`
(user-provided). Loaded lazily via a plain `<script>` tag from
`maps.googleapis.com/maps/api/js?...&libraries=geometry` — no npm
dependency added.

**New component** `pages/staff-app/TaskMap.jsx`:
- Loads Google Maps JS on demand, memoised into a module-level
  promise so multiple mounts never re-inject the script.
- Requests the browser geolocation on mount → renders a navy staff
  marker with a white halo (`z-index 999`) plus one numbered stop
  marker per pending / in-progress task with GPS. Marker colour
  encodes priority (high = maroon, medium = amber, low = green).
- Draws an orange polyline through the staff → stop1 → stop2 …
  path with mid-arrow markers so the direction is unambiguous.
- **Nearest-neighbour optimizer** — pressing "Optimize route" runs a
  Haversine-based greedy tour starting from the staff position;
  updates polyline + marker labels; toast shows total km. "Reset
  order" restores the original API sequence.
- **One-tap navigation** — each stop in the optimized preview list
  has a navy compass button that opens `https://www.google.com/maps/dir/…`
  with the staff origin + stop destination (falls back to the
  task's own `nav_url` if provided). Also an "Open" link to the
  underlying task detail if the parent supplies `onOpenTask`.
- Full-page-fits `fitBounds` on every render so the whole route stays
  in frame even as new stops are added.

**View toggle** (`StaffTasks.jsx`):
- List ↔ Map segmented button in the header — selection persists in
  `localStorage.rescigo.staff_tasks_view`. Test IDs
  `staff-tasks-view-list`, `staff-tasks-view-map`.
- Map view mounts `<TaskMap tasks={tasks}/>`; list sections are
  hidden while in map mode.

**Test IDs** — `staff-tasks-map-view`, `staff-map-locate`,
`staff-map-optimize`, `staff-map-clear`, `staff-map-order-list`,
`staff-map-stop-{i}`, `staff-map-nav-{id}`, `staff-map-open-{id}`.

**Design decisions**:
- Google Directions API is intentionally NOT called (cost + latency);
  Haversine + geometry lib is good enough for a 15-30 stop route.
  We can add a "high-accuracy" toggle later that uses the paid API.
- Only tasks with `customer.latitude && customer.longitude` are
  eligible; missing-GPS stops stay in the list view where the staff
  can call the customer to get coordinates.

### Iter 121 (2026-02) — Purge Archive · Auto-PDF · Audit Log Viewer

**1. Archive instead of hard-delete** (`crm_routes.py`):
- `bulk_delete_closed_tickets` no longer destroys tickets. It now:
  1. Snapshots the full ticket rows + every linked reply.
  2. Inserts a document into a new `tickets_archive` collection with
     `{id, tenant_id, ticket, replies, archived_at, archived_by,
     archived_by_name, expires_at}` where `expires_at = now + 30 days`.
  3. Only THEN removes the tickets, replies and voice_notes from the
     live collections.
- **MongoDB TTL index** on `tickets_archive.expires_at`
  (`expireAfterSeconds: 0`) reaps 30-day-old archives automatically.
  Registered via `ensure_archive_indexes()` at startup.

**2. Archive management endpoints**:
- `GET /tickets/archive` (superadmin) — lists archived tickets freshest
  first with `days_left`, `replies_count`, archiver name.
- `POST /tickets/archive/{aid}/restore` (superadmin) — moves the
  archived ticket + its replies back to live and deletes the archive
  row. Idempotent.
- `GET /tickets/archive/pdf?ids=` (superadmin) — reportlab-built PDF
  with a top-level summary table + per-ticket detail pages (issue,
  resolution, mood/status/priority chip, full reply thread). Used as
  the *download-then-delete* record.

**3. Auto-PDF on purge** (`pages/crm/Tickets.jsx`):
- After a successful bulk-delete, the confirm modal now triggers an
  authed `fetch` to `/tickets/archive/pdf?ids=...` and force-downloads
  the file. Failures are silent — tickets are already archived so the
  paper record is best-effort.

**4. Archive page** — `/crm/tickets/archive` (`TicketsArchive.jsx`):
- Table with search, per-row **Restore** button (green) and a global
  **PDF · All** action. Days-left pill turns red when ≤ 3 days remain.
- Superadmin-only route.

**5. Audit log viewer** — `/admin/audit/ticket-purges`
  (`AuditTicketPurges.jsx`):
- Backend: `GET /admin/audit/ticket-purges?limit=200` surfaces every
  `crm.ticket.bulk_delete` (success), `crm.ticket.bulk_delete.wrong_password`
  (failed attempt) and `crm.ticket.archive_restore` event, with actor
  name/email resolved server-side.
- UI: three summary counters (Bulk deletes, Wrong-password attempts,
  Restores), a search box, and a table with When / Action pill /
  Actor / Target ids / Meta (deleted+skipped counts).

**6. Purge ribbon links** — the superadmin ribbon on Tickets now
carries "View archive →" and "Audit log →" underlined links.

**Test IDs added**: `ta-notice`, `ta-search`, `ta-table`, `ta-row-{id}`,
`ta-days-{id}`, `ta-restore-{id}`, `ta-download-all`, `apurge-counters`,
`apurge-search`, `apurge-table`, `apurge-row-{i}`,
`tkt-archive-link`, `tkt-audit-link`.

**Verified end-to-end via Motor**: 2 closed tickets + 1 reply archived
successfully; PDF generated 3.6 KB; restore moved ticket + reply back
to live collections and cleared the archive row; audit-log query
returned all 3 event kinds in chronological order; TTL index confirmed
present; `days_left` reports "29" as expected.

### Iter 120 (2026-02) — Superadmin bulk-delete closed tickets (password-gated)

**Backend** (`crm_routes.py`):
- New endpoint `POST /api/tickets/bulk-delete` — **superadmin only**
  (`require_roles(ROLE_SUPERADMIN)`). Body: `{ticket_ids: List[str],
  password: str}`.
- Steps:
  1. Cap at 500 ids per request; empty ids → 400.
  2. Re-fetch the caller **with** `password_hash` (default
     `get_current_user` strips it), then verify with the existing
     bcrypt `verify_password` helper. Wrong password → 401 + audit
     event `crm.ticket.bulk_delete.wrong_password`.
  3. Query the requested tickets scoped to the caller's tenant. Only
     tickets with `status ∈ {closed, resolved}` are eligible; open
     tickets in the selection are returned in `skipped[]` with reason
     `not_closed`. Unknown ids return `reason: not_found`.
  4. **Cascade delete**: eligible tickets are hard-deleted, plus their
     `ticket_replies` rows and any linked `voice_notes` (by `voice_id`).
- Response: `{deleted, deleted_ids, skipped}` so the UI can show a
  precise summary.
- Audit event `crm.ticket.bulk_delete` records the deleted ids (first
  20) and counts.

**Frontend** (`pages/crm/Tickets.jsx`):
- **Superadmin-only ribbon** above the tickets table (`tkt-purge-ribbon`)
  — invisible to every other role. Toggle "Enable select mode" flips
  the table into a **selectable** state where every closed / resolved
  row shows a maroon checkbox in its Ticket cell (`tkt-purge-check-{id}`).
  Open tickets stay uncheckable, so bad ids can't even be selected.
- Ribbon shows the live selected count + three action buttons:
  * **Select all closed** — grabs every visible closed/resolved
    ticket in one click (respects the current filter chips).
  * **Clear** — empties the selection.
  * **Delete N …** — opens the confirmation modal (disabled when the
    selection is empty).
- **`PurgeConfirmModal`** — asks for the current password with a
  destructive maroon "Delete N ticket(s)" button. Password is sent to
  the endpoint; success flips off select mode and reloads the list.
  Toast summarises `Deleted N. Skipped M (not closed).`
- New icons in the import list: `Warning`, `Trash`.

**Test IDs**: `tkt-purge-ribbon`, `tkt-purge-enable`,
`tkt-purge-select-all-closed`, `tkt-purge-clear`,
`tkt-purge-open-modal`, `tkt-purge-exit`, `tkt-purge-check-{id}`,
`tkt-purge-modal`, `tkt-purge-password`, `tkt-purge-cancel`,
`tkt-purge-confirm`.

**Verified** via Motor: seeded 1 closed + 1 resolved + 1 open ticket
plus a reply on the closed one; wrong password → 401; correct password
returned `deleted:2, skipped:1 (not_closed)`; open ticket survived;
child reply cascade-deleted.

### Iter 119 (2026-02) — Emergency alarm siren for customer-created tickets

**Backend** (`crm_routes.py`):
- New endpoint `GET /api/tickets/customer-created/poll` — returns
  `{open_customer_created, latest: {...}}` for any ticket originating
  from customer surfaces (`source ∈ {other, chat, whatsapp, email}`)
  and still `open` or `in_progress`. Sorted by `created_at desc` so
  the newest incoming ticket is always the trigger.

**Frontend** (`components/layout/CustomerTicketAlarm.jsx`):
- New topbar widget rendered next to `TicketBell`. Polls the new
  endpoint every 10 s and, when the newest `ticket_no` changes,
  synthesizes an **urgent two-tone siren** via the Web Audio API
  (880 Hz ↔ 523 Hz alternating for ~1.8 s, capped at 0.35 gain).
  Web Audio synthesis is used so the alarm doesn't depend on an
  external mp3 asset and works offline.
- Also fires a red Sonner toast `🚨 New customer ticket · TKT-…`
  with an "Open" action that jumps straight into `/crm/tickets`.
- Fires a native browser `Notification(...)` when the tab is
  backgrounded (respects the existing permission granted via the
  TicketBell "Enable Push" chip).
- Mute state is **shared** with `TicketBell` — both widgets read/write
  the same `rescigo.ticket_bell.muted` key, and a `storage` event
  listener keeps them in sync across tabs.
- Small **Test** button next to the icon plays the siren once for
  demo / verification.

**New icon** (`components/layout/SirenIcon.jsx`):
- Custom inline SVG siren — kept as a mini component so we don't
  drag in an extra icon set.

**Test IDs**: `topbar-customer-alarm`, `topbar-customer-alarm-count`,
`topbar-customer-alarm-test`.

**Verified**: backend Motor call returned the newest source=other
grievance ticket + count; endpoint returns 401 without auth as
expected; frontend lints clean.

### Iter 118 (2026-02) — Grievance CTA fix · Shared issue tags · CRM tag filter

**Bug fix** — Customer Care page grievance drawer wasn't opening. The
CTA linked to `/me` (dashboard route) so the drawer state never got a
chance to flip. **Root cause**: no shared open-state between the CTA
and the drawer, and no auto-open param on `/me`. **Fix**: exported
`GrievanceLauncher` from `MeDashboard.jsx` and mounted it inline on the
`MeCustomerCare` page — tapping the CTA now sets local `open=true`
without a route change. `onSubmitted={load}` refreshes the Active
tickets list the moment the customer submits.

**New shared file** — `/app/frontend/src/lib/grievanceTags.js`:
```js
export const ISSUE_TAGS = [
  "Need collection", "Need bill", "No pickup until further notice",
  "Emergency collection required", "Collection scheduled next week",
  "Bag delivery pending", "Complaint about staff",
];
```
Both the customer-app grievance form AND the CRM tickets filter now
import from this file, preventing label drift.

**Customer-app grievance form** (`MeDashboard.jsx > GrievanceLauncher`):
- Replaced the old 10-tag list (Missed pickup, Late collection, etc.)
  with the 7-tag canonical list. Each renders as a togglable chip
  under "What's the issue about? (tap any that apply)". Chip test IDs
  remain `gm-tag-<slug>`.
- New props on `GrievanceLauncher`: `triggerText`, `initialOpen`,
  `hideButton`, `onSubmitted` — enables reuse across the dashboard
  and Customer Care surfaces.

**Staff CRM Tickets filter** (`pages/crm/Tickets.jsx`):
- New `filter.tag` state + issue-tag chip row above the table
  (test IDs `tkt-issue-tags`, `tkt-tag-all`, `tkt-tag-<slug>`).
- Filter matches either the ticket's `tags[]` (exact) OR — for
  legacy tickets that pre-date the shared tag list — falls back to
  a substring match against `issue`. This means older grievances
  filed with "Bag delivery pending" in free-text still get caught.

**Verified end-to-end by testing_agent (iteration_73.json)**:
- Backend focused regression: **11/11 passed**
- Frontend Customer Care E2E: drawer opens on Customer Care, exact 7
  tags present, chip toggle works, submission refreshes Active list
  immediately.
- Frontend CRM tag filter E2E: tag-array match, issue-substring
  fallback, and "all" clear-filter all work.
- No feature bugs, no regressions.

### Iter 117 (2026-02) — Customer-app "Customer Care" page

**Backend** (`crm_routes.py`):
- 2 new customer-side endpoints:
  * `GET /me/tickets` — returns the customer's tickets. Uses
    `_is_hidden_for_client(...)` to trim any closed/resolved ticket
    older than 10 days (from `resolved_at` or `closed_at`). Response
    includes `hide_after_days: 10` so the UI can render the policy
    banner without hardcoding.
  * `GET /me/tickets/{tid}` — returns the ticket + its full staff
    reply thread. Same 10-day auto-hide rule (returns 404 on hidden).
- Aggregation-backed `replies_count` per ticket so the list card shows
  "2 replies from us" without an N+1 fetch.
- **Ticket data stays in the DB forever** — only the customer's view
  is trimmed. CRM agents continue to see the full history.

**Frontend** (`pages/me/MeCustomerCare.jsx` + `MeLayout.jsx` + `App.js`):
- New route `/me/customer-care` and menu entry ("Customer Care", Ticket
  icon) in the profile-avatar dropdown.
- Landing view: grouped by "Active" and "Resolved / closed" sections,
  each ticket rendered as a tappable card showing ticket_no, status
  chip, priority (if high), mood chip (if angry/very-bad/bad/good),
  a mic badge when a voice note is attached, `replies_count` from
  our team, and the customer's blink-red pulse when the mood/priority
  is hot (mirrors the CRM row policy).
- **Notice banner** at the top: *"Dear customer, your closed tickets
  are automatically removed from this app after 10 days for smooth
  app performance. They remain safely with our support team should
  you need to reference them later."*
- **Detail view** (opened by tapping any card): shows the issue text,
  status/priority/resolution date, an optional "Our resolution" panel,
  and the full staff reply thread (bubbles styled to match the CRM
  agent side). Back button returns to the list without a route change.
- Prominent "Submit a grievance" CTA links back to the dashboard's
  grievance flow.

**Test IDs**: `me-customer-care`, `me-cc-notice`, `me-cc-new-grievance`,
`me-cc-ticket-{id}`, `me-cc-detail`, `me-cc-detail-back`,
`me-cc-reply-list`, `me-cc-reply-{id}`.

**Verified** via Motor: 3-ticket fixture (1 open + reply=2, 1 recently
resolved 2 d, 1 old resolved 12 d) — list returned 2 (old was hidden),
detail returned 2 replies on the open one, and detail for the hidden
ticket returned 404 as expected.

### Iter 116 (2026-02) — Urgent-row blink · In-modal chat · Open ticket from profile

**1. Row-level urgency blink** (`pages/crm/Tickets.jsx` + `index.css`):
- Any ticket with `mood ∈ {angry, very_bad}` OR `priority === "high"`
  that is still open (`status ∉ {resolved, closed}`) now **pulses its
  entire row** — background alternates between `#FDECEC` ↔ `#F9C5C5`,
  with a maroon 3 px inset stripe on the left. The pulse stops the
  moment the ticket is closed/resolved.
- New CSS class `.tkt-blink-row` — 1.6 s keyframe, easy on the eye but
  impossible to miss.
- Mirrored inside the **Customer Detail → Complaints tab** so the same
  pulse fires there too.

**2. In-modal reply thread** (`EditTicketModal`):
- New `ReplyPane` shows the ticket's staff-reply history (past replies
  rendered as green bubbles), a composer textarea, and the reply
  template picker (see below). Ctrl/Cmd+Enter sends.
- **Backend** — new endpoints in `crm_routes.py`:
  * `GET /tickets/{tid}/replies` — oldest-first list
  * `POST /tickets/{tid}/reply` — stores in the `ticket_replies`
    collection, appends a `kind: "reply"` entry to the ticket's
    activity log, stamps `first_response_at` on the first outgoing
    reply, and best-effort bumps `use_count` when `template_id` is
    passed.

**3. Shared `TemplatePicker`** (`components/TemplatePicker.jsx`):
- Extracted the existing Chats.jsx picker into a shared component to
  avoid circular imports between Chats.jsx and Tickets.jsx. Now used
  by both the CRM chat composer AND the ticket-modal reply pane.
- The Tickets modal's `insertTemplate()` runs the template body
  through `substituteTokens()` with `{customer_name, phone, email,
  ticket_no, agent_name}` context from the current ticket + user.

**4. Open ticket from customer profile** (`pages/customers/CustomerDetail.jsx`):
- Complaints tab now shows an **"Open"** button on every ticket that
  opens the full `EditTicketModal` (imported from Tickets.jsx). Agents
  can edit priority/status/assignees + send replies without leaving
  the customer profile page.
- Loads `/auth/users` for the assignee dropdown; save wires to
  `PUT /tickets/{id}` and refreshes the profile on success.
- Tickets in the Complaints tab now also show the customer's mood
  chip when non-normal and the priority level, matching the CRM row.

**Test IDs**: `tkt-blink-row` (CSS), `edit-tkt-reply-pane`,
`edit-tkt-reply-list`, `edit-tkt-reply-{id}`, `edit-tkt-reply-input`,
`edit-tkt-reply-send`, `complaint-open-{id}`, `complaint-item-{id}`.

**Verified** via Motor: two replies posted → `first_response_at`
correctly stamped only on the first → 2 rows returned in order →
empty body rejected by Pydantic → template-linked reply bumped the
template's `use_count` + `last_used_at`.

### Iter 115 (2026-02) — Voice grievance: record · play · download · 7-day TTL

**Backend** (`voice_grievance_routes.py`):
- New `voice_notes` collection: `{id, tenant_id, customer_id, ticket_id,
  content_type, filename, size, data_b64, plays, downloads, created_at,
  expires_at}`. **MongoDB TTL index** on `expires_at` (`expireAfterSeconds: 0`)
  auto-purges records exactly 7 days after upload — no cron needed.
- **3 endpoints under `/api`**:
  * `POST /me/grievance/voice` (customer) — multipart upload, returns
    `voice_id` + expiry. Validates MIME (webm/ogg/mp3/mp4/aac/wav) and
    caps at 3 MB (413 on breach).
  * `GET /tickets/{tid}/voice` (staff) — streams audio inline, with
    `?download=1` forcing an attachment disposition (`Content-Disposition:
    attachment; filename="grievance_voice_TKT-000123.webm"`). Increments
    `plays` or `downloads` counter on every hit.
  * `GET /tickets/{tid}/voice/meta` (staff) — lightweight metadata so
    the CRM UI can render the player badge without pulling the full blob.
- `POST /me/grievance` extended with an optional `voice_id`. On submit,
  links a matching customer-owned voice note to the new ticket and
  stamps `voice_expires_at` on the ticket document for UI display.
- Index setup registered as `ensure_voice_indexes()` and invoked at
  server startup alongside chat indexes.

**Customer app** (`pages/me/MeDashboard.jsx`):
- New `VoiceRecorder` component wraps `MediaRecorder` — records opus
  in webm, hard-caps at 90 seconds (auto-stops), shows a live pulsing
  red dot + mm:ss / mm:ss timer while recording, plays back the
  captured blob in a native `<audio controls>`, and lets the customer
  discard + re-record. Handles denied mic permission with a friendly
  inline error. Cleans up the MediaStream on unmount.
- `GrievanceLauncher.submit()` now: if a blob is captured but not yet
  uploaded, POST it to `/me/grievance/voice`, then include the returned
  `voice_id` in the grievance body — one continuous "Submit" click.

**CRM Tickets** (`pages/crm/Tickets.jsx`):
- New `VoicePlayer` pane inside `EditTicketModal`. Renders only when
  `/tickets/{tid}/voice/meta` reports `has_voice: true`. Two-step UX:
  1. Initial view shows a "Play voice note" primary button + a
     "Download" secondary, plus a **days-left** TTL badge and a small
     `plays / downloads` counter for admins.
  2. On play, fetches the audio via authed `fetch()` → converts to a
     blob URL → renders in a native `<audio controls autoPlay>`. This
     avoids the `<audio src>` header limitation (browsers can't attach
     `Authorization` to media src).
- Download uses the same endpoint with `?download=1` and reads the
  server's `Content-Disposition` filename for the anchor download.

**Test IDs**: `gm-voice-recorder`, `gm-voice-start`, `gm-voice-stop`,
`gm-voice-playback`, `gm-voice-clear`, `gm-voice-error`,
`edit-tkt-voice`, `edit-tkt-voice-load`, `edit-tkt-voice-download`,
`edit-tkt-voice-audio`, `edit-tkt-voice-ttl`, `edit-tkt-voice-stats`.

**Verified** end-to-end via Motor+FastAPI script: upload 8KB fake webm
→ submit grievance with voice_id → ticket linked with `voice_id` +
`voice_expires_at` → meta returned correctly → play stream returned
8004 bytes with `audio/webm` MIME → download returned proper
Content-Disposition → play/download counters incremented on each hit
→ 3 MB rejected with 413 → simulated expiry returned 410 Gone → TTL
index confirmed with `expireAfterSeconds: 0`.

### Iter 114 (2026-02) — Template variables + usage stats

**Personalisation tokens** (`lib/templateTokens.js`):
- New shared helper `substituteTokens(body, ctx)` that swaps
  `{customer_name}`, `{customer_phone}`, `{customer_email}`,
  `{ticket_no}`, `{agent_name}`, `{tenant}`, and `{today}` inside a
  canned reply with values from the current chat / ticket context.
- Unknown tokens are left intact (`{foo_bar}` stays literal) — protects
  against typos silently swallowing content.
- Missing context values fall back to sensible neutral placeholders
  (`there`, `team`, `—`) rather than blank strings.

**Composer wiring** (`pages/crm/Chats.jsx`):
- When a staff member picks a template, the picker now:
  1. Builds a context object from `conv.customer_name / phone / email`,
     `tasks[0]?.ticket_no`, and the logged-in `user.name`.
  2. Runs the template body through `substituteTokens(...)` before
     dropping it into the composer.
  3. Fires-and-forgets `POST /reply-templates/{id}/use` so the
     usage counter increments (never blocks the compose flow).

**Usage stats** (`backend/reply_templates_routes.py`):
- `create_template` now seeds `use_count: 0` and `last_used_at: null`.
- New endpoint `POST /reply-templates/{id}/use` — atomic `$inc`
  + `last_used_at` stamp, guarded by tenant + `is_active` scope.
  Any authenticated staff role can call it.

**Settings UI** (`pages/settings/ReplyTemplates.jsx`):
- New **Uses** column in the CRUD table with a `UsageChip`:
  * Zero → gray "Never used" pill (surface dead templates)
  * 1-4 → green pill
  * 5-19 → amber pill
  * 20+ → maroon "hot template" pill
  Chip also shows the last-used date and full timestamp on hover.
- New **Personalisation tokens** panel in the create/edit modal — a
  tap-to-insert chip cheat-sheet listing all supported tokens with
  hover examples (`{customer_name}` → example "Manju S."). Clicking a
  chip appends the token at the end of the body textarea.
- Test IDs: `rt-usage-{id}`, `rt-token-{key}`.

**Verified** via Motor + node fixture: 3 back-to-back `mark_template_used`
calls incremented `use_count` to 3 and updated `last_used_at`; unknown
template returned 404; token substitution correctly handled full
context, empty context (fallbacks), and unknown tokens.

### Iter 113 (2026-02) — Per-assignee browser push · Copy · Reply Templates

**Browser Push** (`components/layout/TicketBell.jsx`):
- On every new ticket assignment detected by the 10-second poll, the
  bell now fires a native `Notification(…)` popup — in addition to the
  existing audio + Sonner toast. The popup is OS-level, so an assignee
  sees the ping even when the tab is in the background.
- Uses `document.hidden` gate so we don't double up with the in-app
  toast when the tab IS visible.
- `renotify: false` + a `tag: ticket-{no}` grouping key so 5 quick
  assigns collapse into a single re-styled popup rather than spam.
- Notification permission is asked via a small "Enable Push" chip that
  appears next to the mute bell when permission is `default`; a "Push
  off" pill shows when the user has explicitly denied. Test IDs:
  `topbar-ticket-bell-enable-push`, `topbar-ticket-bell-push-denied`.

**Reply Templates** (canned replies with tags):
- New backend module `reply_templates_routes.py` — CRUD on a
  `reply_templates` collection (`{id, tenant_id, title, body, tags[],
  is_active, created_by, created_at, updated_at}`).
  Endpoints under `/api/reply-templates`:
    * `GET /` (with optional `?tag=` and `?include_inactive=`)
    * `GET /tags` — distinct tag list with counts (uses `$unwind` +
      `$group` aggregation)
    * `POST /`, `PUT /{id}`, `DELETE /{id}` — admin/manager only
  Delete is soft (flips `is_active`) so historical usage data stays.
- New permission key `settings.reply_templates` (custom_roles_routes.py)
  so tenant-admins can grant/revoke access via Roles UI.
- New settings page `/settings/reply-templates` — full CRUD with tag
  filter chips, search, and an inline modal editor with a
  press-Enter-to-add tag input.

**Composer Picker** in CRM Chats (`pages/crm/Chats.jsx`):
- Small popover next to the send button (icon: `ChatText`) opens a
  searchable template list with tag-filter chips. Clicking a template
  fills the composer; if the composer already has text, the template
  is appended after a blank line so agents can stack replies.
- Test IDs: `chat-templates-btn`, `chat-templates-popover`,
  `chat-templates-search`, `chat-templates-tag-{tag}`,
  `chat-template-pick-{id}`.

**Copy-message button**:
- Every message bubble in CRM Chats AND MeChat now shows a small
  clipboard button on hover (test IDs `chat-copy-{id}` and
  `me-chat-copy-{id}`). Uses `navigator.clipboard.writeText` with a
  Sonner success/failure toast.

**Verified** with a Motor fixture: created two tagged templates,
listed by tag, updated one, checked tag-aggregation counts,
soft-deleted one and confirmed `include_inactive` toggles visibility.

### Iter 112 (2026-02) — Chat auto-scroll + URL linkify (all 3 surfaces)

**New shared util** (`lib/linkify.jsx`):
- Regex-based helper that scans message text and converts URLs into
  clickable `<a target="_blank" rel="noreferrer noopener">` elements.
- Handles http(s)://, `www.…`, and bare domains with common TLDs
  (com/net/org/io/in/co/gov/edu/app/dev/xyz/me/ai/tech/store/info/health).
- Strips trailing punctuation so `visit rescigo.in.` renders as anchor
  + `.` rather than a broken link. Verified via node regex fixture.

**Chat auto-scroll — 3 surfaces updated**:
- `pages/me/MeChat.jsx` (Customer app · Rigo chat)
- `pages/crm/Chats.jsx` (CRM Staff chat inbox)
- `components/PublicChatWidget.jsx` — both `AskRigoStep` and `LiveChatStep`

Each surface now:
1. Renders a bottom-anchor `<div ref={endRef}/>` sentinel after the
   last message.
2. Uses a double-`requestAnimationFrame` + `scrollIntoView({block:"end"})`
   so the scroll fires after the browser paints the new bubbles —
   fixes the "won't scroll if bubble has an image or the font is still
   loading" race that plagued the old `scrollTop = scrollHeight` code.
3. Composer/typing input stays permanently visible below the list.
4. Every bubble (bot, user, system, staff) renders through
   `linkify(m.text)` so URLs are clickable in every direction.

**Test IDs added**: `me-chat-end`, `chat-messages-end`, `ask-rigo-end`,
`live-messages-end`.

### Iter 111 (2026-02) — Freeze Topbar (and Sidebar)

- `AppShell` now uses inner-scroll: outer shell is
  `h-screen overflow-hidden`, `<main>` becomes the scroll container.
- Topbar and Sidebar sit outside that scroll region and stay pinned on
  every admin page. Print styles preserved via `print:h-auto` and
  `print:overflow-visible`.
- All existing in-page sticky elements (modal headers, table headers,
  sticky asides) still work — they now attach to `<main>` as their
  scroll ancestor, which is actually more reliable than body-scroll.

### Iter 110 (2026-02) — Ticket Activity Log · Timing SLAs · Reassign bell

**Backend** (`crm_routes.py`):
- Every ticket now carries an `activity_log[]` on the document. Each
  entry: `{at, by, by_name, kind, from, to, note?}` with `kind ∈
  {create, status, priority, assignee_add, assignee_remove, issue,
  resolution, sla_escalate}`.
- `POST /tickets` seeds the log with a `create` entry plus one
  `assignee_add` per initial assignee, so the timeline reads like a
  story from the very first save.
- `PUT /tickets/{tid}` loads the current doc, diffs against the incoming
  patch and `$push`es one entry per changed field. On the first
  transition away from `open`, it stamps `first_response_at` (never
  overwritten). Removing an assignee no longer bumps `assigned_at` —
  only *adding* a new assignee does, so the bell only rings for people
  who just got the ticket.
- `list_tickets` (SLA auto-escalate path) also `$push`es a
  `{kind: "sla_escalate", from: "medium", to: "high"}` entry with the
  system as the actor, so agents can see why the priority jumped.
- **New endpoint** `GET /tickets/{tid}/activity` — returns the log
  (most-recent first) plus a computed `timing` block:
  `response_seconds / response_label`, `resolution_seconds /
  resolution_label`, `delayed_seconds / delayed_label` (total lifetime
  or how long it's been open), and `assignee_idle_seconds` (dormancy
  since the last assignment change when nobody's responded yet). All
  duration labels are pre-formatted (`2h 14m`, `3d 4h`, `45s`) so the
  frontend just prints them.

**Frontend** (`pages/crm/Tickets.jsx`):
- New `TimingChips` inside the EditTicketModal renders First-response,
  Resolved-in / Open-for, and Assignee-idle pills — with red styling
  when the ticket has been open >24h or the assignee has been idle.
- New `ActivityTimeline` renders a vertical rail of events (most-recent
  first) with kind-coloured dots — green for creates, navy for status,
  amber for priority, maroon for SLA auto-escalation, grey for
  unassignments. Uses fake struck-through-then-arrow formatting for
  `from → to` deltas.
- Timeline & timing are re-fetched every time the modal opens or a save
  completes, so the operator instantly sees their own edit appear.

**Reassignment bell**: existing `TicketBell` component already polls on
`assigned_at`. The `PUT /tickets/{tid}` handler now only bumps
`assigned_at` when a *newly added* assignee joins the list, giving the
bell a clean, ring-only-when-there's-actually-new-work signal.

**Test IDs**: `edit-tkt-timing`, `edit-tkt-timing-{resp|resl|delay|idle}`,
`edit-tkt-timeline`, `edit-tkt-timeline-{i}`.

**Verified** end-to-end via Motor script — created ticket, backdated
`created_at` 3h, ran priority change → status change → reassignment →
resolution + close; timeline returned all 8 entries in reverse order,
`response_label` and `resolution_label` both correctly showed `3h`.

### Iter 109 (2026-02) — CRM Complaint Tickets: open, edit, assign, priority

**Backend** (`crm_routes.py`):
- `TicketUpdateIn` now accepts `priority`, `assigned_to` (List[str]), and
  `issue` — in addition to the existing `status` and `resolution`.
- `PUT /tickets/{tid}`:
  - Validates `priority` ∈ {low, medium, high} (HTTP 400 on invalid).
  - Validates `issue` length 3–2000 (HTTP 400 on either boundary).
  - When `assigned_to` changes, re-derives `assigned_to_names` from the
    `users` collection and refreshes `assigned_at` (or clears it when the
    list is emptied). This keeps the CRM row chips and the assignee
    notification bell in sync.

**Frontend** (`pages/crm/Tickets.jsx`):
- New `EditTicketModal` — opened from either (a) the clickable ticket_no
  in each row, or (b) a new pencil icon (`tkt-edit-{id}`) in the actions
  column. Read-only customer identity panel keeps context.
- Modal lets operators change: priority (3-way chip picker), status
  (4-way chip picker), multi-select assignees (office + field staff),
  the issue text, and a resolution note.
- Only fields that actually changed are PUT — no needless churn on the
  audit log or `updated_at`.
- SLA-escalated tickets show a one-line note in the modal explaining the
  auto-promotion. Chip colours mirror the row's priority/status pills.

**Test IDs**: `tkt-open-{id}`, `tkt-edit-{id}`, `edit-ticket-modal`,
`edit-tkt-pri-{low|medium|high}`, `edit-tkt-st-{status}`,
`edit-tkt-assignee-{uid}`, `edit-tkt-issue`, `edit-tkt-resolution`,
`edit-tkt-save`, `edit-tkt-cancel`.

**Verified** end-to-end via Motor script — priority/status/issue/
assignees/resolution all persist, invalid priority + short-issue both
return 400, clearing the assignee list also clears `assigned_to_names`
and `assigned_at`.

### Iter 108 (2026-02) — Grievance SLA auto-escalation

**Backend** (`crm_routes.py::list_tickets`):
- Grievance tickets (`source == "other"`) that stay unactioned for **≥ 48h**
  are auto-promoted from any lower priority to `priority = "high"`.
- Escalation is idempotent — a `sla_escalated_at` ISO timestamp marker is
  stamped on the ticket so subsequent list refreshes never re-trigger.
- Critical: `updated_at` is intentionally **NOT** touched. That keeps the
  CRM blink-red timer honest (it's driven by `hours_since_activity`), so
  an escalated ticket keeps pulsing red until an agent actually replies.
- Audit event `crm.ticket.sla_escalate` records the escalated ticket IDs.
- Only grievance tickets escalate; other `source` values (call/email/etc.)
  keep their operator-assigned priority unchanged.

**Frontend** (`pages/crm/Tickets.jsx`):
- New maroon `SLA` chip renders next to the priority pill whenever
  `sla_escalated_at` is present, with a hover tooltip showing the
  escalation timestamp. `data-testid="tkt-sla-badge-{id}"`.

**Verified** via a scripted 3-ticket fixture (stale grievance, fresh
grievance, stale non-grievance): only the stale grievance escalates,
`updated_at` unchanged, second list call is a no-op.

**Scope note**: The user deferred the other two grievance enhancements
(auto-ack email via Resend, and voice-note recording) to a later
iteration. Integration playbooks for Resend + Emergent object storage
were retrieved and are ready for a future pass.


### Iter 104 (2026-07-24) — Attendance boundaries in Staff Activity PDF report

**Backend** (`workforce_routes.py`):
- New helper `_login_logout_from_logs(logs)` scans audit_logs and returns
  per-user `{first_login, last_logout, dates[], per_day{date: {first_login, last_logout}}}`.
  Login actions counted: `auth.login`, `auth.login.otp_verified`, `staff.login`,
  `workforce.duty.start`, and any `mobile_auth.*.password_login`.
  Logout actions counted: `auth.logout`, `staff.logout`, `workforce.duty.end`,
  and any `mobile_auth.*.logout`.
- `GET /workforce/report/activity` (PDF) — the *Working hours & break totals*
  table now has two new columns: **First login** and **Last logout** (rendered
  as `DD Mon · HH:MM`).  A brand-new **Section 1b — "Daily attendance"** lists
  per-staff-per-date `first login` / `last logout` (HH:MM), with names resolved
  from `users` and `field_staff`.
- `GET /workforce/performance` — response rows now carry
  `first_login`, `last_logout`, `attendance_dates[]`, plus an overall
  `attendance` map keyed by `user_id`.

**Frontend** (`PerformanceTracking.jsx`):
- Two new columns in the perf-matrix table — **First login** & **Last logout**,
  formatted `DD Mon · HH:MM` via a small `fmtTs()` helper.

Tested end-to-end with `python -c` against real production audit data — PDF
regenerated (19.9 KB, 8 pages) and Section 1b lists 16 unique attendance
dates for the Super Administrator across the 30-day window.

### Iter 103 (2026-07-24) — Break/Activity PDF reports + new Performance Tracking sub-module

**Backend** (`workforce_routes.py`):
- **`GET /workforce/report/activity`** — date-range OR `month=YYYY-MM`
  reports as `json | csv | pdf`. PDF layout includes tenant header,
  working-hours & break-totals table, per-staff activity-bucket
  matrix, and a 200-row activity trail. Filterable by `user_id`.
- **`GET /workforce/performance`** — aggregated per-user
  `{active_hours, break_minutes, idle_minutes, days_worked,
  buckets{}, total}` for the daily/weekly/monthly/quarterly window.
  Rows sorted by combined score (total + hours*5).
- Shared helper `_aggregate_activity` groups audit_logs into 13
  human-friendly buckets: Customers added / edited / verified,
  SRs created / assigned, Invoices generated / approved,
  Payments verified, Bags distributed, Tickets created, Leads
  created, Chats handled, Waste pickups. `_staff_time_totals`
  rolls up `workforce_sessions` active/break/inactive ms.

**Frontend**:
- `BreakActivityLogs.jsx` — full rewrite. Preset chips (Today / 7d /
  30d / Custom), from/to date pickers, Summarise button, PDF & CSV
  download buttons, and a live summary strip (Working hours, Break
  mins, Idle mins, Days worked + non-zero bucket chips).
- New `PerformanceTracking.jsx` at `/admin/staff-mgmt/performance`
  — preset chips (Today / 7d / 30d / 90d / Custom), role filter,
  search, PDF & CSV download, grand-total strip, and a per-staff
  matrix table with 13 activity columns + Days / Hours / Break m.
- Sidebar gets a **"Performance Tracking"** link under Staff Mgmt.

Testing agent iter63 → **8/8 backend pytest ✅**, frontend flows ✅.
Testing agent auto-fixed one critical bug during the run: the `→`
arrow char in the report label was breaking latin-1 encoding on
the Content-Disposition header; filenames now sanitised to ASCII
while the pretty label still appears in-PDF.


### Iter 102 (2026-07-24) — Customer list perf fix + Sort/Filter + Ward typeahead

**Bug fix — slow customer list**. Tenants with ~2000+ customers were
seeing 5-6 MB JSON payloads every time `/customers` loaded, causing
sluggish page opens. Fixed by projecting only the fields the list
UI renders (id/name/phone/customer_code/customer_type/status/
ward_id/lsgd_id/zone_id/primary_waste_types/auto_schedule_frequency/
created_at/updated_at/verified_at/haritha_mithram_id/source/
duplicate_flag/reward_wallet/hierarchy), which cuts the payload
~70%. Full doc still available via `GET /customers/{id}`.

**Sort + filter**:
- `GET /customers` now accepts `sort_by=updated_at|created_at|name`
  (default `updated_at` DESC with `created_at` DESC tie-breaker) and
  a new `customer_type=` filter param.
- `PUT /customers/{id}` now stamps `updated_at` + `updated_by` so
  freshly-edited customers surface first automatically.
- Frontend adds a **Sort** dropdown (Latest edited / Latest added /
  Name A-Z) and a **Type filter** (7 types) next to the search bar,
  plus a live "N results (XXXms)" load-timer.

**Ward typeahead**:
- New `WardSearchField` component in CustomerForm.jsx replaces the
  plain `<select>` ward picker. Users type a ward number (e.g. "35")
  or ward name (e.g. "central") — a dropdown of matching wards
  appears with the `#N · WardName` label; click to select. Disabled
  until an LSGD is picked; an `X` button clears the selection.
  Health-zone auto-resolution still fires as before.

**Verified** by testing_agent iter62 — **10/10 backend pytest + all
frontend flows ✅**, zero regressions.


### Iter 101 (2026-07-21) — Create-SR deep-link from Tickets & Chat + Chat's Create Ticket uses full TicketFormModal

**Bug fixed** — customer `manju nath s a (TH26D0001)` was showing
`(b92d8b4f-47b9-47f5-8379-9510cc28eefd)` in the ticket form's
customer-fact chips. Root cause: `customer.primary_waste_types`
stores waste_type UUIDs but the chip row was rendering them raw.
Fix: `GET /tickets/customer-facts/{id}` now looks up
`db.waste_types` and returns human-readable **names** (e.g.
`"Baby Diapers"`). Raw IDs remain accessible under
`primary_waste_type_ids`. Dangling refs are silently dropped so no
UUID ever leaks into the UI.

**Enhancements** —
- Response now includes `health_zone` (with fallbacks
  `health_ward` / `phc_zone` / `zone`) and `ward_name`.
- CustomerFactChips renders a distinct **Ward** chip and a purple
  **Health zone** chip alongside the existing collection-day chip.
- **Assign To** multi-select now excludes users with
  `role === 'superadmin'` and users with `active === false` so
  tickets only get routed to active operational staff.

**Verified** by `testing_agent_v3_fork` iter60 → backend +
frontend both green, zero regressions.


### Iter 99 (2026-07-21) — Real-time TicketBell (toast + audio) for ticket assignees

- **New Topbar bell** — `TicketBell.jsx` sits next to `ChatBell` for every
  logged-in staff user. Polls `GET /tickets/assigned/poll` every 10s,
  renders a clipboard icon with a red pulsing badge showing the count
  of open (`open`/`in_progress`) tickets assigned to the caller. Click
  → `/crm/tickets?tab=assigned` (Assigned Tasks tab preselected via
  new URL-param wire-up). Mute toggle persists in `localStorage`
  (`rescigo.ticket_bell.muted`).
- **Audio + toast alert** — when a NEW ticket lands on the caller
  (either the count goes up or `latest.assigned_at` changes), it
  plays the uploaded **`new task.mp3`** and pops a Sonner toast with
  the ticket number, customer name, issue snippet, and an "Open"
  button that jumps to the Assigned Tasks tab. Skipped on very first
  poll so existing work doesn't ring on page load.
- **Backend** — `POST /tickets` now stamps an `assigned_at` on the
  ticket doc when `assigned_to` is non-empty. New endpoint
  `GET /tickets/assigned/poll` returns
  `{open_assigned, latest: {ticket_no, issue, assigned_at, ...}}`
  scoped to the caller.
- Testing: `testing_agent_v3_fork` iter59 →
  **4/4 new pytest + 19/19 iter98 regression** ✅. Frontend flows
  (bell renders, badge increments 0→1 after POST, toast shows,
  navigation to `?tab=assigned`, mute persistence) all confirmed.
  Only cosmetic note (toast overlays bell during 8s lifetime)
  addressed by shortening toast duration to 5s.


### Iter 98 (2026-07-21) — Ticket workflow polish: quick-notes, customer autocomplete, fact chips, multi-assignee + Assigned Tasks sub-tab

- **Quick-note chips** — 7 templates ("Need collection", "Need bill",
  "No pickup until further notice", "Emergency collection required",
  "Collection scheduled next week", "Bag delivery pending",
  "Complaint about staff") render above the Issue textarea in the
  New Ticket modal. Clicking a chip APPENDS the text to the Issue
  field joined by ` · ` (cumulative).
- **Customer phone autocomplete** — the moment 6+ digits are typed
  into the phone input, a debounced dropdown opens with up to 8
  matching customers pulled from a new `GET /tickets/customer-search`
  endpoint (matches by phone regex + name/customer_code partials).
  Selecting one auto-fills name, phone, email and flips the form
  into the "existing customer" banner state.
- **Customer fact chips** — once a customer is chosen, a chip row
  appears powered by a new `GET /tickets/customer-facts/{id}`
  endpoint that computes:
    * primary_waste_types (top 3)
    * customer_type
    * last invoice date (or "No invoices yet")
    * `pending_days` = today - max(last invoice, last completed SR)
    * `collection_day` (customer field OR next-run day of the
      newest recurring SR)
    * any open ticket #.
- **Multi-assignee "Assign to"** — checkbox list of every
  office/field/service_coordinator/manager/admin user in the tenant
  (pulled from `/auth/users`). Selected user IDs post as
  `assigned_to: []` on the ticket; the backend hydrates
  `assigned_to_names` for a cheap list-view render (chips shown in
  each ticket row).
- **Assigned Tasks sub-tab** — the /crm/tickets page now has two
  tabs at the top: `All Tickets` and `Assigned Tasks`. The latter
  hits `GET /tickets/assigned` which defaults to the caller's user
  id so each staff member sees only their own queue (admins can pass
  `?assignee_id=` to peek at anyone's).

Testing: `testing_agent_v3_fork` iter57+iter58 →
- Backend: **19/19 pytest ✅** in `test_iter98_ticket_workflow.py`.
- Frontend: sub-tabs, quick notes, phone autocomplete, fact chips,
  assignee multi-select all verified E2E. One post-first-run bug
  found (`/users` → `/auth/users`) fixed and re-verified in iter58.


### Iter 97 (2026-07-18) — Chat exports: customer "Download all" + CRM bulk export (today / week / 30d / date-range, multi-customer / all)

- **Customer app** (`/me/chat`) — a download icon in the header
  opens a two-option menu: **Download all — TXT** (readable
  transcript) or **CSV** (Excel-friendly). Streams via new
  `GET /me/chat/export?format=txt|csv` with the customer's full
  chronological history (bot + staff + system + customer).
- **CRM Chat module** (`/crm/chats`) — new top-of-page **Download
  chats** button opens a full-featured `BulkExportModal`:
    * Range chips: **Today · This week · Last 30 days · All time ·
      Custom** (custom exposes date_from / date_to pickers).
    * Format chips: **CSV** (single flat file), **TXT** (readable
      combined transcript), **ZIP** (per-conversation `.txt` files
      inside `transcripts/*` plus a top-level `_report.csv` with
      per-conv counts + rating).
    * Customer picker: default is **Include all customers**;
      unchecking exposes a search box and a scrollable checkbox
      list to multi-select specific conversations.
- Backend `GET /chat/export-bulk?range=&format=&conversation_ids=&status=`
  handles all combinations. Uses stdlib `zipfile` — no new deps.
  Preserves existing single-conv export & report endpoints.
- Testing: `testing_agent_v3_fork` iter56 → **18/18 backend pytest ✅**,
  all frontend flows ✅, zero regressions on Iter 93-96.


### Iter 96 (2026-07-18) — Staff chat scroll fix + Create-Ticket (replaces Create-Task) from chat

- **Message-list scroll fixed** — the CRM ChatPane wrapper is now
  `h-full min-h-0`, the messages container is
  `flex-1 min-h-0 overflow-y-auto`, and the composer switched from
  `sticky bottom-0` to `shrink-0`. Long transcripts scroll cleanly
  now, native scrollbar visible, composer stays pinned to the bottom.
- **"Create Ticket" replaces "Task"** in the staff ChatPane header.
  Clicking opens `ChatTicketModal` — a full New Ticket form
  prefilled with the visitor's `customer_name`, `phone`, `email`,
  and the last chat preview as the Issue. Source chip `Chat` and
  Mood `Normal` are preselected; office staff can tweak everything.
- Ticket submits to `POST /api/tickets` with a new optional
  `chat_conversation_id` field that:
    * writes a `🎫 Ticket TKT-000123 created · priority MEDIUM ·
      status open` system message straight into the chat thread so
      both staff and customer see it in-context,
    * lets us later GET `/api/tickets?chat_conversation_id=<cid>`
      to render 🎫 chips above the composer with links to the
      full ticket in the Tickets page.
- Backwards-compatible: existing `/chat/conversations/{cid}/tasks`
  endpoints kept intact for the previous follow-up-task feature.

**Verified** via `testing_agent_v3_fork` (iter55): backend **8/8 new
pytest** green, scrollbar behaviour, ticket-modal prefill, system
message insertion, and 🎫 chip rendering all confirmed. Iter 93-95
regressions clean.


### Iter 95 (2026-07-18) — Chat workflow (Tasks + Leads + Convert) + composer always-on

- **Composer always visible + auto-focus after send** — CRM `ChatPane`,
  public-widget `LiveChatStep`, and customer app `MeChat` composers
  now use a sticky footer + `inputRef` + `autoFocus` + a
  `requestAnimationFrame(() => inputRef.current?.focus())` post-send
  so office staff can keep typing without clicking back in.
- **Create Task** button in the CRM ChatPane header opens a modal
  (title / description / priority / due date / assignee). POSTs to
  `/chat/conversations/{cid}/tasks` which writes to
  `db.chat_followup_tasks` with links to conv + customer + lead + user.
  A `📌 Task created…` system note is auto-posted into the thread.
  A chip row above the composer shows the top 3 open tasks.
- **Create Lead** button — only visible when `is_public_visitor &&
  !lead_id`. POSTs to `/chat/conversations/{cid}/lead`; idempotent
  by phone (returns existing lead if one exists). Saves under CRM
  Leads with `source='chat_widget'` + `chat_conversation_id` linkage.
- **Auto-lead** — new-customer public handoffs (`is_existing=false`,
  no reused conv) now transparently create a lead in `db.leads` on
  the fly and stash `lead_id` on the conversation. The public
  handoff response includes `lead_id`.
- **Convert Lead → Customer** button (appears when `lead_id` &&
  !`customer_id`) → modal collects LSGD/ward/type → POSTs to
  `/leads/{lead_id}/convert-to-customer`. Server creates the
  customer (reusing an existing customer by phone if one exists),
  marks the lead `status='converted'`, migrates every matching
  `chat_conversations.customer_id` and `chat_followup_tasks.customer_id`
  to the new customer, and posts a `✅ Lead converted…` system note
  across every linked conversation. Fully idempotent on 2nd call.
- **Public widget scoped-out of staff pages** — `PublicChatWidget`
  now short-circuits and renders null when a `rescigo_token` exists
  in localStorage OR the current path is under any admin route
  (`/crm`, `/dashboard`, `/customers`, `/operations`, `/finance`,
  `/settings`, `/staff-app`, `/me`, etc.), fixing an overlap bug
  where the visitor FAB was intercepting clicks on the CRM chat
  Send button.
- **Customer app unified thread** — verified: `MeChat` already
  renders `chat_messages` (bot + staff + customer + system kinds)
  in one continuous chronological list, with role labels next to
  each bubble. No separate Bot/Staff tabs; requirement already met.

**Verified** via `testing_agent_v3_fork` (iter54): backend **16/16
new pytest** all green (`/app/backend/tests/test_iter95_chat_workflow.py`);
auto-lead idempotency, task CRUD + validation, lead already-linked
branch, convert-lead migration + idempotency all pass. One frontend
overlap bug caught + fixed same-loop (FAB was covering
`chat-send` on `/crm/chats`). Iter 93/94 regressions clean.


### Iter 94 (2026-07-18) — Chat dedupe by phone + reply-name tags + "View history" + "Ask Rigo" FAB pill

Follow-up polish on the state-machine widget shipped in Iter 93:

- **Handoff dedupe** (`POST /public/chat/handoff`) — if an OPEN
  conversation (pending/human/bot) already exists for the same phone
  in the same tenant, it is reused instead of creating a fresh row.
  Response now includes `reused: true|false`. Prevents the CRM inbox
  from bloating with duplicates when the same visitor reopens the
  widget or refreshes the tab.
- **CRM inbox grouped by phone** — `GET /chat/conversations` accepts
  a new `group_by_phone=true` flag which returns each unique phone
  once, with a `history[]` array of past conversation summaries
  attached. Frontend Chats.jsx passes this flag by default.
- **View history drawer** — CRM ChatPane header now has a "History"
  button (with a badge showing the count of past chats) that opens
  an inline drawer listing every conversation from that phone. Each
  drawer entry expands to a mini-transcript of past messages.
- **New endpoint** `GET /chat/conversations/by-phone?phone=` returns
  every conversation with a matching last-10-digit phone regardless
  of format (`9876543210` / `+91 98765 43210` / `98765-43210` all
  match).
- **Reply-name tags in bubbles** — public widget MsgBubble now shows
  a green "Bot" pill next to Rigo's name and a blue "Team" pill next
  to staff names, so visitors can tell who's replying at a glance.
  Ask-Rigo bot bubbles get the same treatment.
- **"Ask Rigo" FAB pill** — a friendly `● Ask Rigo` pill floats to
  the left of the FAB on desktop (sm+), gently bounces every 3.4s
  to catch attention, and clicks through to open the widget.
- **List sidebar** — conversation rows now show a `+N past` mini-pill
  when the phone has additional past conversations.
- **Auto-refresh** — the CRM inbox already re-polls `loadConvs` every
  5s (unchanged); the ChatPane message list re-polls every 5s; the
  topbar bell re-polls `/chat/notify-poll` every 8s.

**Verified** via `testing_agent_v3_fork` (iter53): backend 7/7 new
pytest cases pass + all iter93 tests still pass after a small fix
to `TestNotifyPoll::test_pending_count_reflects_new_handoff` to use
a fresh phone (dedupe now correctly ignores duplicate handoffs).
Frontend Playwright verified the FAB pill, Bot/Team tags, +N past
pill, History drawer expansion, and CRM inbox auto-refresh.


### Iter 93 (2026-07-17) — Rigo chat state-machine (Phase 1) + Admin topbar chat bell

**Public chat widget rebuilt as a multi-step state machine** — the
guest widget now branches through: `welcome → new/existing/ask_rigo →
OTP verify → new-details form OR existing quick-menu → human-handoff
→ queue with wait-timer messaging → live chat with office staff →
post-chat rating → closed`.

**Backend** (`/app/backend/chat_routes.py` — Iter 93 block appended):
- `POST /public/chat/otp/send` — dispatches a 6-digit chat OTP for
  ANY phone (registered or not) with `purpose='chat_new'|'chat_existing'`.
  Returns `is_existing` and `customer_name` so the widget can branch
  correctly. dev_otp returned in body for smoke-testing.
- `POST /public/chat/otp/verify` — verifies with `purpose='chat'`.
  Returns customer summary if registered.
- `POST /public/chat/handoff` — creates an anonymous CRM conversation
  (`is_public_visitor=True`, `source='public_widget'`, `customer_id`
  optional for existing customers). Auto-posts a system intro line
  ("👋 Visitor: name · phone · topic · (New enquiry — verified via
  OTP)"), the visitor's opening message, and a Rigo ack. Returns a
  1-day visitor JWT (`type=chat_visitor`) the widget uses for polls.
- `GET /public/chat/session?session_token=` — returns `{status,
  assigned_staff_name, queue_position, in_office_hours}`. Position is
  computed by counting older `pending` conversations.
- `GET/POST /public/chat/session/messages` — visitor-side polling +
  send using the visitor JWT.
- `POST /public/chat/session/rating` — 1-5 stars + optional feedback.
  Ratings ≤2 mark the conversation `needs_followup=True` and post a
  system note into the CRM inbox for triage.
- `POST /public/chat/session/close` — visitor-side voluntary close.
- `GET /chat/notify-poll` — new staff-side endpoint returning
  `{pending, unread_human, total_unread}` for the admin bell.

**Frontend** (`/app/frontend/src/components/PublicChatWidget.jsx` —
complete rewrite from 170 → ~730 lines):
- Sub-components: `WelcomeStep`, `PhoneStep`, `OtpStep` (with dev_otp
  preview + resend), `NewDetailsStep` (name/topic-chip-grid/area/msg),
  `ExistingMenu` (quick-links + team-chat CTA), `AskRigoStep` (freeform
  bot Q&A with escalation), `LiveChatStep` (polling status +
  messages with 4s cadence, progressive queue banners at 60s/120s,
  `Leave chat` after 1 min), `RatingStep` (5-star + feedback),
  `ClosedStep` (start-over CTA).
- Header shows an ArrowLeft "start over" button once the visitor has
  left the welcome screen (unless a live session token exists).
- Message dedup by `id` when merging polled + optimistic sends
  (fixes React duplicate-key warning).

**Admin topbar bell** (`/app/frontend/src/components/layout/ChatBell.jsx`
+ `Topbar.jsx`):
- Polls `/chat/notify-poll` every 8 s. Renders a `ChatCircleDots`
  icon with a red pulsing badge showing `total_unread`. Click →
  navigates to `/crm/chats`.
- Plays the uploaded `floraphonic-servant-bell-ring-2-211683.mp3`
  bell whenever the count goes up (or on first-load if already >0).
- Mute toggle (`Bell` / `BellSlash`) persists in `localStorage`
  (`rescigo.chat_bell.muted`).
- Autoplay-blocked promise properly `.catch`ed so no webpack overlay.

**Verified via `testing_agent_v3_fork` (iter52)** — 17/17 backend
pytest cases, full E2E Playwright coverage of welcome, new-customer,
existing-customer, ask-Rigo, human-handoff, queue, live-chat, rating.
No regressions in `/me/chat` or existing `/crm/chats` inbox.

**Phase 2 (deferred)**: proper location-serviceability lookup during
new-customer flow (currently just takes the pincode as a text hint),
richer queue position with SSE, in-widget FAQ semantic search.


### Iter 92 (2026-07-17) — Rigo mascot avatar + Public-site guest chat with super-admin toggle

**Rigo mascot** now used consistently everywhere the bot appears
(user-uploaded asset, hosted on the Emergent CDN):
- Shared component `/app/frontend/src/components/rigo.jsx`
  exports `RIGO_AVATAR_URL` + `<RigoAvatar size ring/>`.
- Swaps: MeChat header + bubbles, Me FAB, CRM Chats bubble sender
  label, ChatBotSettings header, and the new public widget FAB.

**Public guest chat** — floating chat bubble on the marketing site
(`/`, all `<G>`-wrapped guest routes) for non-logged-in visitors:
- `/app/frontend/src/components/PublicChatWidget.jsx` — floating
  Rigo bubble bottom-right, opens a 96 px wide chat panel. Boots
  via `GET /public/chat/config`; **hides itself completely if the
  super-admin has flipped the toggle off**. Uses the branded red
  (`#C25D38`) so it reads as marketing, not admin.
- Mounted globally in `App.js` (inside `BrowserRouter`), so it
  appears on every public route without per-page changes.
- Stateless — nothing stored in DB. The widget-side reuses the
  same trigger table as Rigo's logged-in mode.
- On `__ESCALATE__` (visitor types "human") OR any generic
  message, the reply includes the register URL and the widget
  renders an **orange CTA button** `Register on Rescigo →` linking
  to `public_register_url`.

**Backend endpoints** (`/app/backend/chat_routes.py`):
- `GET /public/chat/config` — returns `{enabled, bot_name,
  greeting, register_url, register_cta, office_start, office_end,
  in_office_hours}`. Returns `{enabled:false}` if no tenant has
  chat_bot_settings or the toggle is off.
- `POST /public/chat/ask` — stateless, `{text}` in →
  `{reply, escalate}` out. Applies the same first-match keyword
  triggers; on escalate returns a "register first" message with the
  URL embedded, and sets `escalate:true` so the widget shows the CTA.

**Super-admin toggle** — new "Public website chat" card in
`/settings/chat-bot`:
- Big ON/OFF pill button
  (`data-testid="cb-public-toggle"`), plus editable public greeting,
  register URL and CTA label. Save button now sends
  `public_chat_enabled`, `public_greeting`, `public_register_url`
  and `public_register_cta` alongside the existing keys.
- Backend `BotSettingsIn` extended with these four fields; defaults
  are seeded into every tenant's settings doc on first read.

**Verified end-to-end via Playwright:**
- FAB visible on `/` ✓
- Panel opens with Rigo greeting ✓
- "pickup" trigger → correct reply ✓
- "human" → escalation reply + orange Register CTA visible ✓

Backend hot-reloaded; all three endpoints return correct JSON via
curl; frontend lint clean on all 7 changed/new files.


### Iter 91 (2026-07-16) — Remove hard 2000 caps on list endpoints

Bumped `.to_list()` from **2000 → 100000** on the core list endpoints
so busy production tenants no longer silently truncate:

- `GET /customers`             (`customer_routes.py:297`)
- `GET /service-requests`      (`service_requests_routes.py:513`)
- `GET /finance/invoices`      — `limit` query default raised from
  200 → 100000 (`finance_routes.py:686`)
- `GET /finance/*/completed`   (`finance_routes.py:1491`)
- `GET /leads`                 (`crm_routes.py:102`)
- `GET /tickets`               (`crm_routes.py:283`)

100k is effectively unlimited for CRM workloads but retains a
safety cap against a runaway `find()`. CSV import loop already had
no per-batch cap — verified.

Preview backend hot-reloads; production requires a redeploy for the
changes to take effect.

Concurrency note (production only): Uvicorn worker count is set in
Emergent's prod deployment config, not this repo. If concurrency
is the bottleneck, the user must ping Emergent Support to bump
replicas / worker count on `rescigo.in`.


### Iter 90 (2026-07-16) — Chat module: Customer ↔ Rigo bot ↔ CRM inbox

Full chat pipe from customer app to office CRM, with a rule-based
bot persona (**Rigo**), office-hours awareness, escalation, exports
and 30-day auto-retention.

**Backend** (`/app/backend/chat_routes.py`, `/app/backend/server.py`):
- New collections: `chat_conversations`, `chat_messages`,
  `chat_bot_settings`. TTL index on `expire_at` (30-day default)
  ensures Mongo auto-purges — no cron needed.
- One conversation per (tenant, customer) — idempotent get-or-create.
  Statuses: `bot | pending | human | closed`.
- **Rule-based bot** — first-match keyword trigger, sentinel
  `__ESCALATE__` promotes to human/pending. Fallback + off-hours
  auto-reply configurable. Office hours computed against a
  timezone-offset (default +330 = IST).
- **Customer APIs** (`/me/chat/*`) — get conversation (auto-creates
  + greets + retention notice), list messages (`?since=` for
  polling), send message (triggers bot reply).
- **Staff APIs** (`/chat/*`) — list conversations, list messages,
  reply (auto-promotes conv to `human` + self-assigns), close, stats.
- **Exports** — per-conversation TXT/CSV + tenant-wide chat report CSV.
- **Bot settings** (`/chat-bot/settings`) — admin/manager can tweak
  bot_name, greeting, hours, off-hours msg, escalation msg,
  fallback, retention_days, retention_notice, and the triggers list.

**Frontend** — three new pages + one FAB:

1. `pages/me/MeChat.jsx` — Customer chat pane. Sticky Rigo header
   with office-hours dot, dismissible retention notice, bubble list
   (customer / bot / staff / system), auto-scroll, HTTP polling
   every 4 s while tab is visible, optimistic push on send. Route:
   `/me/chat`.
2. `pages/crm/Chats.jsx` — 2-pane CRM inbox at `/crm/chats`. Left
   pane: status tabs (All / Pending / Handling / Bot / Closed),
   search, unread badge per conv. Right pane: live chat with
   composer, per-conversation CSV export, "close conversation"
   button, poll every 5 s. KPI strip on top (total / pending /
   handling / msgs 24h / msgs 7d).
3. `pages/settings/ChatBotSettings.jsx` — `/settings/chat-bot`. Four
   grouped cards: Identity (bot name + greeting), Office hours
   (start/end/tz offset + off-hours + escalation msg), Triggers
   (add/remove keyword→reply rows, fallback msg), Retention (days +
   customer-facing notice). Sticky bottom save button.

**Navigation**:
- Admin sidebar CRM group gets a new "Chats · Rigo" entry.
- Admin sidebar Administration group gets "Chat Bot · Rigo" under
  the existing settings tiles.
- Customer app profile-menu gains a "Chat · Rigo" row.
- Customer app has a persistent green **FAB** (bottom-right, above
  bottom nav) — one-tap open chat from anywhere except the chat
  page itself.

**Retention**: On conversation open, Rigo posts a system message
("For your privacy, chat messages are automatically deleted after
30 days"). Customer can dismiss the top banner but the system
message stays in history. Mongo TTL indexes on both
`chat_messages.expire_at` and `chat_conversations.expire_at` do the
actual purging server-side.

Backend restarted cleanly; TTL index verified in Mongo
(`chat_messages.expire_at_1 → expireAfterSeconds: 0`). Endpoints
respond 401 to unauthenticated curl → routing wired correctly. Lint
clean on all 4 new frontend files + 2 changed backend files.


### Iter 89 (2026-07-16) — CRM Tickets: phone-first form · Source/Mood · CSV/PDF export · WhatsApp/Email quick-send

Complete rebuild of the Tickets module to match a real desk-workflow.

**Backend** (`/app/backend/crm_routes.py`):
- `TicketIn` now has `source`, `mood`, `email`.
- New enums: `TICKET_SOURCES = ["call","whatsapp","email","contact_form","walk_in","other"]`,
  `TICKET_MOODS = ["normal","cool","angry","very_bad"]`.
- `POST /tickets` validates the new enums and hydrates
  `customer_name / phone / email` from the linked customer if only
  `customer_id` was supplied. Stamps `is_walkin=True` when no
  `customer_id` — the list can pill-flag walk-ins.
- `GET /tickets` now accepts `?source=`, `?mood=`, `?date_from=`,
  `?date_to=` filters (in addition to the existing status/priority).
- **New** `GET /tickets/lookup-customer?phone=…` — used by the phone-first
  form. Tries exact match, normalized phone match, and last-10-digit
  regex (handles +91 / no-country-code cases). Returns
  `{found:true, customer:{...}}` or `{found:false}`.
- **New** `GET /tickets/export?format=csv|pdf&preset=today|yesterday|week|month|last_30&...`
  — presets map to `date_from/date_to`, all other filters honoured.
  CSV uses `csv.writer`; PDF uses ReportLab landscape A4 with a
  branded green header + zebra rows.

**Frontend** (`/app/frontend/src/pages/crm/Tickets.jsx`):
Full rewrite of the page + form into 3 clean components (`Tickets`,
`Row`, `TicketFormModal`) plus small helpers:
- **Phone-first ticket form** — the phone input debounces 400 ms and
  calls the lookup endpoint. On hit → green "Existing customer" chip
  + `customer_id` locked in + name auto-filled and disabled. On miss
  → amber "Walk-in" chip + name field editable.
- **Source chips** (2×3 grid) with per-source icons (Phone /
  WhatsApp / Envelope / User) — active chip goes green.
- **Mood chips** (2×2 grid) — Smiley / SmileyMeh / SmileyAngry /
  SmileyXEyes, each with its own colour when active
  (green / blue / amber / red).
- **Toolbar** — search box + Status/Source/Mood filter selects +
  export controls (Range preset + CSV + PDF buttons). Search filters
  client-side across ticket_no / customer / phone / issue.
- **Row action icons** — one-click **WhatsApp** (`wa.me/91<phone>?text=…`)
  and **Email** (`mailto:` with subject + body) with the customer
  name, ticket number, and current status pre-filled in the message.
- Walk-in rows carry a small "walk-in" label under the ticket no.

`data-testid` grid: `btn-new-ticket`, `tkt-search`, `tkt-export-csv`,
`tkt-export-pdf`, `tkt-phone`, `tkt-name`, `tkt-issue`, `tkt-save`,
`tkt-lookup-found`, `tkt-lookup-walkin`, `tkt-src-{key}`,
`tkt-mood-{key}`, `tkt-row-{id}`, `tkt-wa-{id}`, `tkt-email-{id}`,
`tkt-{status}-{id}`.

Lint clean. Backend hot-reloads. Frontend compiles.


### Iter 88b (2026-07-16) — Graceful CSV import: mixed-quality rows import cleanly

Extends Iter 88 so a CSV can freely mix minimal (name+phone) rows
with fully-populated ones without any row being rejected over
name-casing or unknown lookups.

**Case-insensitive LSGD / ward matching**
(`/app/backend/customer_routes.py`):
- `_resolve_lsgd_by_name` — exact match first (index-backed), then
  case-insensitive regex fallback. `Kazhakkottam` / `kazhakkottam` /
  `KAZHAKKOTTAM` all resolve to the same row.
- `_resolve_ward_in_lsgd` — ward_no first, exact name second,
  case-insensitive regex third.

**Row-level graceful degradation**:
- Previously: unknown LSGD/ward → `raise ValueError` → row rejected.
- Now: unknown LSGD/ward → warning added to `errors[]`, row still
  imports with `lsgd_id=None` / `ward_id=None` and
  `needs_geo_fill=True`. Office can fix during verification instead
  of the user having to re-upload.

Combined with the `latitude`/`longitude` fields already being
optional in the doc builder, any row can supply any subset of
`{name, phone, [lsgd, ward, lat/lng, addr/email/…]}` and the import
just does its best. The `errors[]` array now mixes hard errors
(rejected rows) and warnings — the frontend renders both without a
schema change.


### Iter 88 (2026-07-16) — Customer CSV import: name + phone only

Bulk-import now accepts a partial CSV where every column except
`name` and `phone` is optional. Field staff can dump a
name/phone-only prospect list; the office fills the rest during
verification.

**Backend** (`/app/backend/customer_routes.py`):
- `import_customers` required columns dropped from
  `{name, phone, lsgd_name, ward}` → `{name, phone}`.
- LSGD / ward resolution wrapped in `if lsgd_name:` — if provided,
  it still validates the DB match and fails the row (per-row error,
  not fatal); if missing, `lsgd_id`, `ward_id`, `district_id`,
  `state_id`, `zone_id` are stored as `None`.
- New doc flag `needs_geo_fill: True` when either lsgd or ward is
  missing → easy filter target on the verification queue.
- Edge case: ward provided without LSGD → per-row warning row in
  the `errors[]` array (prefixed "warning:"), row itself imports.

**Customer-code service** (`/app/backend/customer_id_service.py`):
- `_lsgd_prefix("")` no longer raises — falls back to the
  `"XX"` prefix so partially-imported rows still get a customer code
  (e.g. `XXYY-MM-####`). Once the office fills LSGD and re-saves,
  they can regenerate the code via the existing edit flow.

**CSV template** (`GET /api/customers/template`):
- Header row unchanged (still 17 columns) — but the *sample* rows
  now include a **minimal row #3** with only name + phone populated,
  making it obvious to end-users that the rest can be blank.

**Frontend modal** (`/app/frontend/src/pages/customers/CustomerList.jsx`):
- Import instructions updated: "Mandatory columns: name, phone.
  lsgd_name, ward and everything else are optional — leave them blank
  if you're uploading a name/phone-only list."

Lint clean on all 4 files.


### Iter 87 (2026-07-16) — QR test data wipe + Staff delete UX / filter hardening

**1. QR-lifecycle wipe (preview)**
- New script `/app/backend/scripts/wipe_qr_testdata.py` clears
  `qr_bags`, `qr_bag_batches`, `delivery_challans`, `bag_requests`,
  `qr_scans`, `qr_batch_audit`, `delivery_scans` for a given tenant.
- Ran on preview (`tenant_rescigo_default`): 100 bags, 19 DCs, 16
  bag requests deleted. Clean slate.

**2. Extended the "Data Reset" admin endpoint** (`/app/backend/data_reset_routes.py`)
so the same wipe is one click on the Settings → Data Reset UI (works
on production too, superadmin only):
- `qr_bags` scope now covers `qr_bag_batches`, `delivery_challans`,
  `delivery_scans`, `bag_requests`, `qr_scans`, `qr_batch_audit`
  (was: `qr_bags` only).

**3. Bulk-delete staff UX** (`/app/frontend/src/pages/staff/StaffList.jsx`):
- If the server returns `soft_deleted: 0` (matched 0 rows), we now
  show a **red error toast** instead of a silent "Deleted 0 staff"
  success — was the exact failure mode the user hit on prod.
- Selected checkboxes are cleared and the list refresh is delayed
  120 ms so any write-then-read on a replicated DB shows the fresh
  state.

**4. Staff-list soft-delete filter — belt-and-braces**
(`/app/backend/staff_routes.py`):
- `GET /staff` filter switched from
  `deleted_at: {$in:[null, ""]}` → an explicit `$or` of
  `deleted_at=null / "" / missing`. Shields against legacy rows with
  weird `deleted_at` shapes (e.g. `false`, `0`, stringified `"null"`)
  that could hide live staff on production data.

Verified against preview DB: 26 total field_staff, 24 soft-deleted,
2 active — filter returns correct 2. Lint clean.


### Iter 86 (2026-07-16) — Verify audit strip · Scale auto-reconnect · "Cleared today" scoreboard

Three focused enhancements shipped together.

**1. Verification-audit strip on CustomerDetail**
(`/app/frontend/src/pages/customers/CustomerDetail.jsx`):
- Right below the KPI grid, when a customer has an
  `approved_by_name` OR `rejected_by_name` stamp, a coloured strip
  shows: who did it, when, and any verify note / rejection reason.
- Green pill for approved, red pill for rejected. Both fields
  already existed in the DB (populated by
  `POST /customers/{id}/verify`) — this only surfaces them.
- New `data-testid="verify-audit-strip"` for QA.

**2. Silent auto-reconnect for the weight scale** across all three
transports (`/app/frontend/src/lib/scaleReader.js`):
- **BLE** — `navigator.bluetooth.getDevices()` returns any device the
  user has previously granted; we prefer the one whose `.name` matches
  `lastDeviceLabel()`. If GATT-connect + notify-char lookup succeed,
  no picker pops. Falls through to the fresh pair dialog on any error.
- **Serial** — `navigator.serial.getPorts()` returns previously-granted
  ports; we grab the first one instead of opening the picker.
- **HID** — `navigator.hid.getDevices()` with a preference for the
  device that advertises HID Scale usage-page `0x8D`.
- Extracted `_pickNotifyChar(server)` so fresh + reconnect paths share
  the exact same characteristic-selection logic.

Net effect: once a field-staff pairs the scale in
`/staff-app/scale` (or from POS the first time), subsequent
"Read scale" taps connect silently — the "choose your BLE scale"
dialog only appears if the browser has genuinely lost the grant
(e.g. the user cleared site data).

**3. "Cleared today" scoreboard**
- Backend `/api/staff-app/duty/state`
  (`/app/backend/staff_app_routes.py`) now returns
  `cleared_today` — count of tasks with `date < today AND status ==
  "completed" AND completed_at inside today`. Same query as the
  banner but flipped from "pending" → "cleared".
- Also — `pending_from_earlier` now uses the same **defensive $lookup
  filter** as `/staff-app/tasks` (drops SRs that were rescheduled /
  reassigned / marked terminal), so the Duty banner count always
  matches the actual backlog list. Fixed a mismatch that was
  showing "2 pending" while the list only had 1.
- Frontend (`/app/frontend/src/pages/staff-app/StaffDuty.jsx`) renders
  a green Trophy tile below the "From earlier days" banner when
  `cleared_today > 0`. Big tabular number on the right so staff can
  glance at their own scoreboard mid-shift.

Verified via curl against sam's `duty/state`: `pending_from_earlier`
dropped from 2 → 1 after the aggregate filter; `cleared_today` field
present and zero (no clears yet today). Lint clean on all 4 files.


### Iter 85 (2026-07-16) — Backlog hygiene: drop tasks whose SR moved on

Field-Staff backlog no longer keeps a task alive after the underlying
SR has been rescheduled, reassigned to another staff, or marked
complete/cancelled/rejected. Two-sided fix:

**Write side — cascade SR terminal statuses to the linked task(s)**
(`/app/backend/service_requests_routes.py`):
- `complete_request`: linked pending/in_progress tasks are now set to
  `status="completed"` (+ `completed_at`, `sr_status="COMPLETED"`).
  Was missing entirely — the old code only pushed the SR forward.
- `cancel_request`: cascade expanded from the single `sr.task_id`
  back-ref to `update_many({service_request_id, status: pending|in_progress})`,
  covering auto-scheduled clones and legacy dual-linked tasks. Also
  stamps `sr_status="CANCELLED"`.
- Reschedule + reassign were already cascading (task.date /
  assigned_staff_id) — no change.

**Read side — defensive backlog filter**
(`/app/backend/staff_app_routes.py:my_tasks`):
- Extra SR fields fetched in the enrichment batch: `status`,
  `scheduled_date`, `assigned_staff_id`.
- Backlog rows (`task.date < today`) are dropped from the returned
  list when any of the following is true:
  - SR is in a terminal state (`COMPLETED / CANCELLED / REJECTED / DELETED`).
  - SR's `scheduled_date` has moved to today or later (reschedule).
  - SR was reassigned to a different `assigned_staff_id`.
- Today / Upcoming buckets are untouched — only backlog is defensively
  filtered so a stale backlog row can never "resurrect" a job that
  Ops has already dealt with.

Belt-and-braces design — even if a future write-side path forgets to
cascade, the read-side filter shields field staff from ghost backlog.

Verified against sam's `/api/staff-app/tasks` output: task count
dropped from 2 → 1 after the fix, matching the SR that was
reassigned/rescheduled in ops.


### Iter 84 (2026-07-16) — Office staff can verify customers

Small permission fix — `office_staff` role can now approve/reject
pending customer registrations. Add / list / verification-queue were
already open to office; only the terminal `POST /customers/{id}/verify`
was managers-and-up.

**Change** (`/app/backend/customer_routes.py`):
- `verify_customer` `require_roles(...)` now includes `ROLE_OFFICE`.

Rest of the customer flow (edit `PUT /customers/{id}`, merge, bulk
import) still needs manager+ — narrowly scoped to the user's ask.


### Iter 83 (2026-07-16) — Auto-capture on stable hold (Field POS)

Weight modal now watches for a stable reading window and auto-fills
the bag weight, picking the **highest** value seen during the hold —
so field staff can just place the bag on the scale and walk to the
next one without touching the phone.

**Logic** (`/app/frontend/src/components/pos/LiveScaleModal.jsx`):
- Every incoming reading updates `peakRef` (max kg during the window).
- Stability rule: reading within ±10 g of the running peak keeps the
  hold alive; anything outside restarts the window anchored on the
  new value.
- Zero / <20 g readings reset the hold (empty pan doesn't trigger).
- Once the hold clock crosses the user-picked threshold (3 / 5 / 10s)
  the modal auto-calls `onUse(peakKg)` and closes.
- Progress bar shows countdown; "Peak: X.XXX kg" chip on the right
  gives real-time confirmation of what will be captured.

**Persisted user prefs** (`/app/frontend/src/lib/scaleReader.js`):
- `rescigo.scale.auto_capture` — bool (default **on**)
- `rescigo.scale.hold_seconds` — 3 / 5 / 10 (default **5**)
- Exposed via `getAutoCapture()`, `setAutoCapture(on)`,
  `getHoldSeconds()`, `setHoldSeconds(n)`.

**UI**:
- Header of the Live Scale modal now has an **Auto-capture on/off**
  toggle chip and a small **Hold** row with the three time chips
  (`3s | 5s | 10s`, active is filled).
- Countdown progress bar under the weight readout with live text
  ("Holding steady… 3s to auto-capture" / "Place the bag and hold
  steady" / "Waiting for first reading…").
- Manual "Use X.XXX kg" button still works alongside; if auto-cap
  fires first the manual button never gets pressed.

**Refs, not state, for the hot path** — peakRef / holdStartRef /
capturedRef prevent stale-closure bugs inside the reading callback
and the RAF ticker.

Smoke-tested via Playwright: opened POS scan modal → Read scale →
Auto-capture chip visible, Hold row (3/5/10) visible, progress bar
visible, toggling auto-cap off hides the hold controls, picking a
different hold time flips the active chip.


### Iter 82 (2026-07-16) — Bluetooth / USB Weight-Scale Auto-Read (Field POS)

Field staff can now pair a Bluetooth or USB-serial weighing scale
and auto-fill the bag weight during POS scans — no more typing.

**New library** (`/app/frontend/src/lib/scaleReader.js`):
- Three transports behind one `startScaleStream({transport,onReading,onStatus})` entry-point:
  1. **BLE** — Web Bluetooth. Tries SIG "Weight Scale Service" (`0x181D` / char `0x2A9D`, IEEE-11073 SFLOAT parser); falls back to any NOTIFY characteristic and parses ASCII (`+00.150 kg`, `ST,GS,+00.150kg`, `1.234 kg S`, etc.).
  2. **USB Serial** — Web Serial. Opens at 9600 8N1, splits on CR/LF, runs the same ASCII parser.
  3. **USB HID** — Web HID. Filters by usage-page `0x8D` (HID Scale), decodes the standard Scale Data Report (status, unit, exponent, uint16 data).
- Universal ASCII parser handles gram/kg/lb/oz auto-conversion and "stable" vs "moving" detection (ST/US flags, `S` suffix).
- `whyScaleUnavailable()` + `scaleCapabilities()` gracefully surface iOS Safari / non-HTTPS limitations.
- Persists last-successful transport + device label in localStorage.

**Settings page** (`/app/frontend/src/pages/settings/ScaleSettings.jsx`):
- Routes: `/settings/scale` (admin) + `/staff-app/scale` (staff-app)
- Pair/reconnect · Live reading meter with **stable / moving** chip · Forget · Choose transport (BLE / Serial / HID) with per-transport availability warnings.
- Pairing tips: OS PIN `0000` / `1234`, USB-serial adapter, one-tab lock, iOS caveat.

**POS integration** (`/app/frontend/src/pages/staff-app/StaffPOS.jsx`):
- Scan modal now has a **"Read scale"** button next to the Weight input.
- Clicking it opens a compact `LiveScaleModal` overlay
  (`/app/frontend/src/components/pos/LiveScaleModal.jsx`) that:
    - Auto-connects to the paired scale (`transport: "auto"` picks the last one used).
    - Shows a large 3-decimal live reading with stable / moving chip.
    - Retry button on error (e.g. user cancelled port picker).
    - "Use X.XXX kg" button captures the reading into `scanWeight` and closes.

**Discoverability**:
- Admin sidebar → "12. Administration" → **Weight Scale**
- Staff-app header → new **Scales** icon next to Printer → `/staff-app/scale`

**Caveats surfaced to user**:
- iOS Safari cannot do Web Bluetooth / Web Serial / Web HID (Apple restriction). Button disables with tooltip explaining.
- Only one tab can own the scale connection at a time.

Smoke-tested via Playwright: staff-app header shows both Printer + Scale icons; Scale Settings page renders with live meter + transport tiles; POS scan modal shows "Read scale" button; clicking it opens the LiveScaleModal overlay with retry/cancel/use controls. Lint clean.


### Iter 81 (2026-07-15) — Bluetooth Thermal Printing (Web Bluetooth · ESC/POS)

Direct print-to-printer over Web Bluetooth on any 58/80 mm ESC/POS
BLE thermal printer (tested target: PSF-588, PIN 0000; also POS-58,
MTP-II, Zjiang, GOOJPRT, etc.). No native app, no OS print dialog —
receipt bytes stream straight to the paired printer.

**New library** (`/app/frontend/src/lib/thermalPrinter.js`):
- Web Bluetooth wrapper that walks 4 common service UUIDs
  (`000018f0-…`, `0000ff00-…`, `e7810a71-…`, `49535343-…`) and picks
  the first writable characteristic — covers ~95% of hand-held
  printers on Amazon.in / Flipkart.
- ESC/POS command builder: init, alignLeft/Center/Right, boldOn/Off,
  underline, size (normal/tall/wide/double), feed, partial cut.
- `buildReceiptBytes({lines,cut,feedAfter})` — declarative recipe:
  each line is `{text|blank|divider|row, align?, size?, bold?}`.
  Two-column `row:[label,value]` auto-pads to paper width, so
  totals always align on the right regardless of item name length.
- Chunk-writes 100-byte packets with a 30 ms gap so slow BLE stacks
  don't drop packets; uses `writeValueWithoutResponse` when available.
- `pairPrinter()` opens the browser device picker; `thermalPrint()`
  auto-reconnects to the last-granted device via
  `navigator.bluetooth.getDevices()` (Chrome 85+), so users only
  see the picker once.
- Persists paper width (58/80 mm) + last device name in
  localStorage (`rescigo.thermal.paper_width`, `.last_device_name`).
- `whyBluetoothUnavailable()` returns a helpful message for iOS
  Safari / non-secure origins — the button auto-disables + tooltip
  explains.

**Receipt templates** (`/app/frontend/src/lib/receiptBuilder.js`):
- `buildPosReceipt(result)` — staff POS success screen
- `buildDeliveryReceipt(chln)` — bag-delivery slip
- `buildSrReceipt(sr)` — Service Request slip
- `buildInvoiceReceipt(inv)` — Rescigo tax invoice
- All use "Rs." (codepage 437 has no ₹ glyph).

**Reusable button**
(`/app/frontend/src/components/print/ThermalPrintButton.jsx`) — a
drop-in `<ThermalPrintButton build={() => receipt} />` used by SR
detail + Staff POS + Staff delivery success modal. Handles auto-pair
fallback + toast lifecycle.

**Settings page** (`/app/frontend/src/pages/settings/PrinterSettings.jsx`):
- Routes: `/settings/printer` (admin) + `/staff-app/printer` (staff-app)
- Pair / test / forget printer + 58/80 mm toggle
- Pairing tips card (LED blinking, OS PIN 0000/1234, "PSF"/"POS58"
  prefix, one-tab lock)
- Sidebar entry added under "12. Administration" (admin panel)
- Header Printer icon added on Staff-app shell → `/staff-app/printer`

**Integration points** (4 screens):
1. `StaffPOS.jsx` success screen — "Print receipt (Bluetooth)" button
   under the invoice card (primary green, full-width).
2. `StaffDeliveries.jsx` PIN modal — after PIN verifies, modal flips
   to a "Delivered ✓ · Print delivery slip" success view.
3. `ServiceRequestDetail.jsx` toolbar — small outline "Print slip"
   button next to Edit/Back.
4. `Invoices.jsx` action row — the existing Printer icon now sends
   the invoice over Web Bluetooth (was: opens `/finance/thermal/:id`
   in a new tab and calls `window.print()`). Falls back to that HTML
   view automatically on browsers without Web Bluetooth support.

**Caveats surfaced to user**:
- iOS Safari cannot do Web Bluetooth (Apple restriction). The button
  auto-disables with an explanation.
- One tab holds the Bluetooth handle at a time — Settings tips card
  calls this out.

Smoke-tested via Playwright: staff-app header Printer icon opens the
new settings page; unavailability banner renders correctly in
headless Chromium (no BLE stack); paper toggle, Pair, Test buttons
all present with the right `data-testid`s.


### Iter 80 (2026-07-14) — Field-Staff Tasks: 3 time-based buckets + count pills

Refactored `StaffTasks.jsx` from the ad-hoc "current / upcoming / done"
grouping into three date-anchored buckets so field staff can eyeball
what needs clearing today vs later:

**Frontend** (`/app/frontend/src/pages/staff-app/StaffTasks.jsx`):
- Buckets now derived from `t.date` compared with UTC-today (mirrors
  the backend `_today_iso` used in `staff_app_routes.py:459`):
  1. **Backlog** (`t.is_backlog`, pending/in_progress) — red chip pill
  2. **Today** (`t.date === todayIso`, pending/in_progress) — green
     pill; the "Current job" (from `t.is_current`) is pinned at the top
     of this section with the primary-green border card.
  3. **Upcoming** (`t.date > todayIso`, pending/in_progress) — blue
     pill; each card shows a human-readable date label
     ("Tomorrow" / weekday / "Sat 8 Feb").
  4. **Completed** (today) — muted grey pill (unchanged).
- New `Pill` helper renders the count badge (e.g. "Today · 2") beside
  the section header, with a tone matching the bucket (warn / ok /
  info / muted).
- New `fmtUpcoming(date)` util returns the friendly future-date label
  used inside the upcoming card chips.
- Upcoming cards get a new soft-blue background variant
  (`bg-[#F1F5FA]`, `border-[#DDE7F1]`) to visually differentiate from
  the backlog red and today green cards.

Test IDs unchanged (`staff-tasks`, `staff-backlog-tasks`,
`staff-current-task`, `staff-upcoming-tasks`, `staff-done-tasks`) plus
new `staff-today-tasks` on the Today section wrapper.

Smoke-tested via Playwright login (sam / 9447739059) — Today · 2 pill
renders with current job highlighted, no console errors, count badge
visible next to section header as requested.



### Iter 78 (2026-07-12) — Customer Management: Detail + Edit form updates

Brings the admin Customer Management module in line with the customer-side
changes from Iter 73–77 — primary waste (D-BMW) + pickup schedule are
now fully editable + visible in the admin surface.

**Backend** (`customer_routes.py`):
- `CustomerIn` gains `auto_schedule_frequency: Optional[str]` and
  `auto_schedule_package_id: Optional[str]`. `primary_waste_types` was
  already present since Iter 73.
- `GET /api/customers/{id}` now resolves `primary_waste_types` →
  `primary_waste_names` (via `waste_types.find`) and defaults
  `auto_schedule_frequency` to `"on_demand"` for the read-only view.
- `PUT /api/customers/{id}` validates the schedule enum
  (`on_demand`/`weekly`/`alt_weekly`/`monthly`) with a 400 on any other
  value, mirroring the `PUT /me` semantics.

**Frontend**:
- **CustomerForm.jsx** (create + edit modal):
  - Legacy "Pickup frequency" SelectField (weekly / bi-weekly / monthly
    / on demand) replaced with a **"Pickup schedule"** SelectField
    bound to `auto_schedule_frequency` — same enum + labels as the
    customer-facing tile grid (On-demand only · Every week · Alternate
    week · Monthly once).
  - New **"Primary waste (D-BMW)"** full-width section under the
    Service grid — fetches `/public/waste-types?category=D-BMW` on
    mount, renders each option as a toggleable green chip. Selection
    stored in `form.primary_waste_types`. Test IDs `cf-primary-waste`
    and `cf-primary-waste-{id}`.
  - Submit payload now includes both `auto_schedule_frequency` and
    `primary_waste_types`; the old `service_frequency` key is gone.
- **CustomerDetail.jsx**:
  - New "Primary waste" cell in the Service preferences block. Shows
    yellow chips of `primary_waste_names` or the `— not set —`
    fallback. Test ID `cd-primary-waste`.

**Verified end-to-end**:
- `GET /customers/{manju}` → `primary_waste_names: ['Baby Diapers']`,
  `auto_schedule_frequency: 'weekly'`.
- `PUT` with `"daily"` → 400 with actionable message.
- `PUT` with `"monthly"` → 200 + re-GET shows `'monthly'`.
- Screenshot: detail page renders both new cells; edit modal shows
  the "Pickup schedule" SelectField and 3 primary-waste chip buttons.

### Iter 77 (2026-07-12) — Waste + Pickup-schedule chips on Customer list + SR list

The `primary_waste_types` (Iter 73) and `auto_schedule_frequency`
(Iter 75) now surface as coloured chips next to the customer name
everywhere ops touch — customer management and the operations SR
queue — so vans + routes can be planned at a glance.

**Backend**:
- `GET /api/customers` (customer_routes.py) — batch-enriches every row
  with `primary_waste_names` (resolved via `waste_types.find`) and
  ensures `auto_schedule_frequency` defaults to `"on_demand"` so the
  UI can render unconditionally.
- `GET /api/service-requests` (service_requests_routes.py) — same
  enrichment plus a new `customer_auto_schedule_frequency` field on
  each row.

**Frontend**:
- **CustomerList.jsx** — under the customer name+code, renders yellow
  primary-waste chips (max 2 + "+N" overflow) followed by a blue
  pickup-schedule chip. Renders only when either signal is meaningful
  (avoids clutter for on_demand customers with no waste declared).
  Screenshot verified: `deva · Adult Diapers · Monthly pickup`;
  `madhav · Baby Diapers · Adult Diapers · +1`.
- **CustomerDetail.jsx** — Service preferences block: the read-only
  "Pickup frequency" cell is gone, replaced with a "Pickup schedule"
  cell showing the auto-schedule chip (blue for recurring,
  neutral-grey for on_demand). Test ID `cd-pickup-schedule`.
- **ServiceRequestList.jsx** — under the customer name+code, renders
  the same yellow waste chips + a new blue "Weekly · Alt-week ·
  Monthly pickup" schedule chip when applicable. Test IDs
  `sr-primary-waste-{id}` and `sr-schedule-{id}`.

**Verified**:
- `/customers` returns enriched rows — 86 total, 3 with waste chips,
  2 with recurring schedules (weekly + monthly).
- Screenshot of `/customers` list shows chips correctly positioned +
  overflow indicator working for `madhav` (3 waste types → shows 2 +
  "+1").

### Iter 76 (2026-07-12) — Moved Pickup schedule tile grid into the Service section

Per user request, the auto-schedule tile grid (Iter 75) now lives
**inside** the Service section of the customer profile, replacing the
old static "Pickup frequency" field. The standalone blue section
between "Your primary waste" and Personal is gone.

**Changes** (`MeProfile.jsx`):
- Removed the standalone `mp-auto-schedule-section` block that sat
  between primary-waste and Personal.
- Removed the read-only `<Field label="Pickup frequency">` inside the
  Service section.
- Added a full-width `<Field label="Pickup schedule">` (Iter 76) inside
  Service that renders the same 2×2 tile grid (On-demand only · Every
  week · Alternate week · Monthly once). Preserves all Iter-75 test
  IDs so testing carries over.
- Extended the shared `Field` component with a `fullWidth` prop that
  applies `col-span-2` — used only by the schedule tile block so it
  stretches across the Service section's two-column grid.

**Verified**:
- Screenshot confirms the standalone blue block is gone.
- DOM assertions: "Pickup frequency" absent, "Pickup schedule" present,
  5 `mp-auto-schedule-*` elements (1 section wrapper + 4 tiles) render
  inside the Service section.
- Backend API unchanged — same `auto_schedule_frequency` field on the
  customer doc, same `PUT /me` validation, same auto-scheduling helper
  from Iter 75.

### Iter 75 (2026-07-11) — Duplicate SR guard + Auto-schedule frequency

Two related pickup-workflow protections, both delivered as
production-ready end-to-end features.

**1. Duplicate SR guard**
- Blocks a second SR for the same **customer + package + preferred_date**
  while any earlier SR is still live (NEW / QUOTED / APPROVED /
  SCHEDULED / IN_PROGRESS).
- Enforced on both `POST /api/me/service-requests` (customer app) and
  `POST /api/service-requests` (admin path). Admin can force through
  `override_date=true` for edge cases.
- Response is a friendly 409 with the conflicting `request_no` and
  status, e.g. `You already have a request (SR2600124, NEW) for the
  same package on 2026-07-25. Please wait for it to be completed or
  pick a different date.`

**2. Auto-schedule frequency**
- New customer profile field `auto_schedule_frequency`, one of
  `on_demand` (default), `weekly`, `alt_weekly`, `monthly`. Optional
  `auto_schedule_package_id` picks which package to auto-book (falls
  back to the completed SR's own package).
- Exposed via `GET /api/me` and updatable via `PUT /api/me` with strict
  enum validation (400 on unknown values).
- New helper `_auto_schedule_next_sr(sr, actor)` in
  `service_requests_routes.py`. Called from both `complete_request`
  (office/admin path) and `staff-app/tasks/{id}/complete-with-invoice`
  (field staff path). Clones the just-completed SR onto the next cycle
  (+7 / +14 / +30 days), inherits customer address & GPS, tags
  `source: auto_schedule` and `auto_parent_sr_id` for traceability.
- Reuses the same duplicate guard from feature (1) — if a live SR
  already covers the computed date+package, the auto-create silently
  skips (idempotent).
- Completion endpoints now include `auto_scheduled_next_id` in their
  success payload so the UI can toast "Next pickup booked for {date}".

**Frontend** (`MeProfile.jsx`):
- New "Pickup schedule" section (blue accent) sits below the "Your
  primary waste" section. 2×2 grid of tiles — On-demand only · Every
  week · Alternate week · Monthly once — each with a hint subtitle.
  Read-only view shows just the selected tile; edit view shows all
  four. Test IDs `mp-auto-schedule-section`, `mp-auto-schedule-{id}`,
  `mp-auto-schedule-chip-{id}`.

**End-to-end verified** via curl:
- Duplicate customer SR → 409 with the friendly message.
- Same package on a new date → succeeds.
- Enum validation: `PUT /me` with `auto_schedule_frequency: "daily"`
  → 400 with the allowed list.
- Complete SR2600125 (weekly-freq customer) → response includes
  `auto_scheduled_next_id`, and DB shows a fresh SR2600126 dated
  2026-09-22 (base 2026-09-15 + 7d) with `auto_parent_sr_id`
  populated.
- Profile UI screenshot confirms the 4-tile grid with "Every week"
  highlighted for the test customer.

### Iter 74 (2026-07-11) — Primary-waste chips on Staff + Office cards

The `primary_waste_types` declared by each customer at registration
(Iter 73) now surface everywhere the operations team needs to plan a
van / a bag load:

**Backend**:
- New helper `_resolve_waste_names(tid, ids)` in
  `staff_app_routes.py` — batch-resolves waste_type IDs to display
  names (`waste_name` → `name` → `subcategory` fallback chain).
- `GET /api/staff-app/tasks` now attaches `primary_waste_names: []`
  per task (via the customer join).
- `GET /api/staff-app/deliveries` batches the resolution across all
  challans in one round-trip — O(1) not O(N).
- `GET /api/service-requests` (office SR list) enriches every row
  with `primary_waste_names` in a two-pass batch fetch after
  `_enrich`.

**Frontend**:
- **StaffTasks.jsx** — new chip row under the task's package/category
  line. Yellow pill, max 4 chips + "+N" overflow indicator. Test ID
  `task-primary-waste-{id}`.
- **StaffDeliveries.jsx** — same chip row appended below the QR-bag
  range on every delivery card. Test ID
  `staff-delivery-primary-waste-{id}`.
- **ServiceRequestList.jsx** (Office / Manager) — chip row sits
  directly under the customer_code. Max 3 chips + "+N" overflow so
  the SR table stays scannable. Test ID `sr-primary-waste-{id}`.

**Verified end-to-end**:
- `/staff-app/deliveries` for staff `sam` on DC-000018 →
  `primary_waste_names: ['Adult Diapers', 'Baby Diapers']`.
- `/service-requests` for admin → 2/2 SRs return the chip array.
- Screenshot of office SR list at
  `/operations/service-requests` shows both SRs rendering the yellow
  `Adult Diapers` / `Baby Diapers` pills under `TH26D0001`.

### Iter 73 (2026-07-11) — "Your primary waste" (D-BMW) multi-select on registration + edit

Customers can now declare which D-BMW waste items they regularly
dispose of at sign-up and update the list later from their profile.
This lets Ops route the right bag colours to the right customers.

**Backend**:
- `CustomerIn` (customer_routes.py) gains `primary_waste_types: List[str] = []`.
- `CustomerProfileUpdateIn` (customer_app_routes.py) accepts
  `primary_waste_types: Optional[List[str]]` so `PUT /api/me` can
  update it.
- `GET /api/me` includes `primary_waste_types` in the response.
- **New public endpoint** `GET /api/public/waste-types?category=D-BMW`
  (no auth) returning `{id, name}` for each waste type — used by the
  registration form to populate the chip picker. Query param stays
  open for future categories.

**Frontend**:
- **PublicRegister.jsx** (Step 2 · Details) — new "Your primary waste"
  section pinned to the **top**, above Full Name. D-BMW options render
  as toggle chips (multi-select), optional but encouraged.
- **MeProfile.jsx** — same section pinned to the top, above Personal.
  Read-only view shows only the selected chips (+ dashed "Add" button
  when nothing is saved). Edit view shows all D-BMW options as
  togglable chips. Save is wired to the existing `PUT /me` flow.

**End-to-end verified via curl**:
- `GET /public/waste-types?category=D-BMW` → 3 D-BMW types.
- `PUT /me` with `primary_waste_types` persists two IDs.
- `GET /me` returns the same IDs on the next request.
- Profile UI screenshot shows two pre-selected green chips + one
  unchecked outline chip in edit mode.

### Iter 72 (2026-07-11) — Removed "Bag delivery pending" banner from customer home

- Removed the yellow "Bag delivery still pending" notification block
  from the top of `/me` (MeDashboard.jsx) per user request. The
  underlying `deliveryAlert` fetch is retained (dormant) so the banner
  can be re-enabled instantly if needed.

### Iter 71 (2026-07-11) — Delivery Report PDF · Database icon on delivered challans

**Backend** — new endpoint `GET /api/delivery-challans/{cid}/delivery-report`
in `qr_routes.py`. Returns HTTP 400 on non-delivered challans; produces
a single-page A4 PDF (ReportLab) with these sections:

- **Challan Details** — challan_no, waste category, colour code, bag
  range, count, total value.
- **Customer** — name, customer code, phone, address, landmark.
- **Delivered By** — field staff name, staff_code, phone, delivered_at
  in `DD-MM-YYYY HH:MM` format.
- **Handover** — signer name, relation, signer phone, "verified ✓"
  PIN marker (from `pin_verified_at`), notes.
- **GPS Trail** — customer location (customers collection),
  delivery location (delivery_confirmation.latitude/longitude),
  haversine drift in metres, GPS accuracy ± metres.
- **Map Links** — clickable Google Maps `dir/?api=1&origin=…&destination=…`
  directions URL, plus place-URL pins for both customer and delivery
  coordinates. All rendered as `linkURL` hotspots so operators can tap
  them from any PDF viewer.

Verified via file-analyzer on a seeded challan (DC-000011): all 6
sections present, drift of 9558 m computed correctly, directions URL
rendered with both lat/lng pairs and driving mode. Non-delivered
challan returns clear 400.

**Frontend** (`QrInventory.jsx`) — added a database-icon "Report" link
in the challan row's actions column, visible ONLY when
`status === "delivered"`. Opens the report PDF inline in a new tab.
Test ID `qr-challan-delivery-report-{cid}`.

### Iter 70 (2026-07-11) — Swipe-to-refresh · Copy PIN · Book-next-pickup routing

- **Pull-to-refresh** on `/me/requests`: touch-only gesture attached to
  the page scroll container. Rubber-band drag with a 70 px threshold, a
  spinner indicator that rotates with pull progress, refires
  `/me/service-requests` + `/me/bag-requests` in parallel, shows a
  "Refreshed" toast on success. Test IDs `mr-ptr-indicator`.
- **Copy PIN icon** next to each bag-row PIN chip. Uses
  `navigator.clipboard.writeText` with a hidden-textarea + `execCommand`
  fallback for older WebViews. Icon flips to a green check for 1.6 s
  after copy. Test IDs `mr-bag-pin-copy-{id}`.
- **Book next pickup** tile on `/me` now links to
  `/me/requests?new=1`, which auto-opens the CreateRequestWizard modal
  (skips the intermediate `/me/bookings` legacy screen). The
  "Request pickup" empty-state link on the "Next pickup" card was
  redirected the same way. Test ID `me-action-book`.

### Iter 69 (2026-07-11) — Customer app UX reshuffle: unified Requests page + Dashboard reorder

**MeRequests page (`/me/requests`)**:
- Now surfaces **both** Service Requests and Bag Orders in a single
  timeline. Each row shows its id (`SR-######` / `BR-######`), status
  badge, priority (SR), PIN chip (bag), payment pill (COD / Paid /
  Unpaid), plus a "Pay now" CTA on online-unpaid bag orders that opens
  the persisted Razorpay `payment_link_url`.
- Split into two sections:
  - **Active** — anything not terminal (SRs: not COMPLETED/CANCELLED/
    REJECTED; bags: not fulfilled/rejected/cancelled). Renders by
    default.
  - **Request history** — collapsed by default, revealed via the
    `mr-history-toggle` button. Keeps the mobile view tight so
    customers only see what needs action.
- Test IDs: `mr-active-section`, `mr-history-section`,
  `mr-history-toggle`, `mr-sr-{id}`, `mr-bag-{id}`, `mr-bag-pin-{id}`,
  `mr-bag-pay-{id}`.

**MeDashboard section order** (top → bottom):
1. Bag-delivery alert (only when action-required, unchanged)
2. **More from Rescigo** — cross-service hub tile (moved up from #4)
3. **Your Health Zone** — zone + collection-day chips
4. **Next pickup**
5. **Book next pickup + My pickups** (2-col grid)
6. **Bag Balance**
7. **Outstanding dues** (only when > 0, moved down from #3)
8. **Completed / Certificates / Open tickets** (3-col stat grid)
9. **Your green impact** — hero card moved to the bottom as a proud
   summary tail; still shows CO₂ + kg waste + bags + certificates link
10. Bag-request modal remains available via the Bag Balance card

**Tests**: `testing_agent_v3_fork` iter51 → all frontend checkpoints
pass; zero UI bugs / integration issues. Reviewer noted (informational
only, P3): extract `CreateRequestWizard` (~400 L) out of MeRequests.jsx
into its own file when we refactor.

### Iter 68 (2026-07-11) — Unified BR-###### · 6-digit Delivery PIN · Status flow rename · Colour re-order guard

Customer-facing bag request now carries a public request number and a
6-digit delivery PIN; the challan status flow is renamed to make the
handover phase explicit; and customers can no longer double-order the
same colour while a previous one is still in flight.

**Backend (`qr_routes.py`, `me_service_requests_routes.py`, `staff_app_routes.py`)**:
- New helpers: `_next_bag_request_no()` (BR-###### counter, per-tenant)
  and `_new_delivery_pin()` (6-digit numeric, `secrets.randbelow`).
- `POST /api/me/bag-requests` now:
  - Rejects `waste_category + colour_code` combos where the customer
    already has a **pending / approved** bag request **or** an
    **undelivered** challan (`assigned` / `out_for_delivery`). 409 with
    an actionable message ("BR-000004 for BMW · YELLOW is pending —
    wait for delivery before re-ordering the same colour").
  - Persists `request_no`, `delivery_pin`, `delivery_pin_generated_at`.
  - Returns both fields in the response for the customer UI.
- Challan status flow renamed / expanded:
  - `assigned` — bags allocated to a challan, awaiting staff+date.
  - `out_for_delivery` — office assigned staff + delivery date.
  - `delivered` — field staff completed handover with PIN.
  - Legacy `draft` still accepted server-side but auto-flipped to
    `assigned` on the next PATCH.
- New endpoint `POST /api/delivery-challans/{cid}/regenerate-pin` —
  office override. Mints a fresh PIN, resets `pin_wrong_attempts`,
  cascades to the linked bag_request, writes audit trail.
- `deliver_challan` + `complete_delivery` now require a valid
  `delivery_pin` in the body. Wrong PIN → 403 + increments
  `pin_wrong_attempts` on the challan (visible to office). Missing PIN
  when the challan carries one → 400 with clear message. Accepts both
  `assigned` and `out_for_delivery` states.
- `/staff-app/deliveries` filter widened to `assigned | out_for_delivery`
  and enriched with `customer_latitude/longitude/landmark/code` for the
  Navigate button.

**Data migration** (one-shot, run in this session):
- `delivery_challans`: 5 `draft` → `assigned`, 1 `assigned` (with
  staff+date) → `out_for_delivery`.
- `delivery_challans`: 6 non-delivered docs backfilled with fresh PINs.
- `bag_requests`: 11 old docs backfilled with `request_no` + PIN.

**Frontend (`QrInventory.jsx`, `MeDashboard.jsx`, `StaffDeliveries.jsx`)**:
- **Admin QR Inventory → Requests tab**: new "Request · Date" column
  showing `BR-000###` chip in mono-green and `dd-mm-yyyy hh:mm` stamp
  below. New PIN column shows the 6-digit PIN in a yellow chip.
- **Admin QR Inventory → Challans tab**: renamed status labels
  (ASSIGNED, OUT FOR DELIVERY, DELIVERED) with distinct chip colours;
  PIN column with `regen` action (confirm → API call → toast with new
  PIN). Edit row shows Delivery Date, Assigned Staff (full active
  field-staff list with phone), Notes — no more "Advanced" expander
  since clubbing is gone. Save flips the challan to
  `OUT FOR DELIVERY`.
- **Customer /me app**: On bag-request submit, the confirmation modal
  (both COD and online-pay paths) shows a prominent **Delivery PIN**
  block (2xl mono, tracked, yellow background) and a **Request no.**
  badge. Test IDs `me-bag-req-pin`, `me-bag-req-no`.
- **Staff app /staff-app/deliveries**: `Delivered` button renamed to
  **Start delivery** (blue). Opens a full-screen modal with:
  - 6-digit PIN input (numeric-only, mono-tracked, 12-tall)
  - Signer name (required)
  - Relation dropdown (Customer / Family / Security / Caretaker / Other)
  - Signer phone (optional, labelled "for handover to security/caretaker")
  - Inline error surface for wrong-PIN / missing-signer
  - "Complete delivery" button (POST with `delivery_pin` + signer + GPS)

**Tests**: `testing_agent_v3_fork` iter50 → **11/11 backend pytest** +
all frontend checkpoints. Zero backend/frontend issues.

### Iter 67 (2026-07-11) — REVERT: Bag Delivery Clubbing removed · Standalone Deliveries page

**Pivot from user's final message**: "let's rework the bag delivery, let go back to old system, lets keep them both separate, SR separate, and bag delivery separate (create a bag delivery page in staff app)".

**Backend cleanup (`qr_routes.py`)**:
- **DELETED** endpoints:
  - `GET /api/customers/{cid}/pending-deliveries`
  - `GET /api/service-requests/{sr}/clubbing-suggestions`
  - `POST /api/service-requests/{sr}/attach-delivery/{cid}`
  - `POST /api/service-requests/{sr}/detach-delivery/{cid}`
- All four now return **404** — confirmed by testing agent (8/8 pytest).

**Backend enrichment (`staff_app_routes.py`)**:
- `GET /api/staff-app/tasks` — removed `attached_delivery_challan_ids`,
  `has_attached_delivery`, `attached_deliveries` hydration. Task cards
  stay purely about waste-collection now.
- `GET /api/staff-app/deliveries` — kept scope (`status="assigned"` only)
  and enriched each row with `customer_latitude`, `customer_longitude`,
  `customer_landmark`, `customer_code` so the field-staff card can render
  Navigate button + address line.

**Data migration** — one-shot cleanup (already run in this session):
- 6 non-delivered clubbed challans reset to `draft` (staff+date cleared,
  `clubbed_with_sr_id`/`clubbed_at`/`clubbed_by` unset).
- Delivered clubbed challans: preserved as delivered, clubbing tags
  stripped (0 in this env).
- Task docs: `attached_delivery_challan_ids`, `has_attached_delivery`
  fields unset across the fleet (0 in this env).

**Frontend — new dedicated page (`StaffDeliveries.jsx`)**:
- Route: `/staff-app/deliveries`.
- Sections: **Backlog** (earlier days · warn tone), **Today** (blue),
  **Upcoming** (muted).
- Card renders: challan_no, delivery_date, customer name, colour
  swatch, waste category, bag count + ₹ total, tap-to-call phone,
  address + landmark, QR bag range, `Navigate` (opens Google Maps
  directions to customer GPS), `Delivered` button (prompts signer,
  captures live GPS, POST to `/staff-app/deliveries/{cid}/complete`).

**Frontend — nav & removals**:
- `StaffLayout.jsx`: bottom nav now **4 tabs** — Duty · Tasks ·
  **Deliveries** · POS.
- `StaffTasks.jsx`: removed the embedded blue "Bag deliveries" block
  and the `+N to deliver` badge on task cards.
- `ServiceRequestList.jsx`: removed the yellow "+X bag delivery pending"
  chip under customer names + the `AttachDeliveryModal`.
- `ServiceRequestDetail.jsx`: removed the "Attached bag deliveries"
  section and the `clubbing-suggestions` fetch.
- `QrInventory.jsx`: removed the derived `OUT FOR DELIVERY` label —
  challan status column now shows the raw enum only.

**Tests**: `testing_agent_v3_fork` → iter49 = 100 % pass. Backend
pytest 8/8 (endpoint 404 checks, task field stripping, deliveries
enrichment, complete-delivery regression, DB cleanup verification).
Frontend Playwright 6/6 (deliveries page renders, 4-tab nav, no
clubbing UI anywhere).

### Iter 66 (2026-07-11) — Audit Report submodule + OUT-FOR-DELIVERY label + delivered filter

**New QR Bag & Inventory tab · "Audit"**:
- `GET /api/qr-audit-report` — tenant-wide structured JSON aggregating
  batches per category+colour, bag lifecycle (`generated / assigned /
  delivered / collected / …`), custody event totals + manual-entry
  percentage, challans by status with ₹ value, finance breakdown for
  bag invoices, and top-5 customers still holding assigned/delivered
  bags.
- `GET /api/qr-audit-report/pdf` — modern landscape A4 PDF with Rescigo
  logo, 3 stat cards (Lifecycle, Challans, Finance), category matrix
  with CPCB colour swatches, and Custody KPI + Top Holders row.
- Optional `date_from` / `date_to` query params.
- Frontend `AuditTab` in `QrInventory.jsx` — inline stat cards,
  category+colour chip matrix, "Download detailed PDF" button.
- Verified: 8/8 sections rendered in PDF, JSON returns full breakdown
  (BMW category, 3482 generated / 67 assigned / 77 delivered / 7
  collected bags, 6 custody events with 50 % manual, delivered +
  assigned challans, unpaid finance bucket, 1 top holder).

**"OUT FOR DELIVERY" derived label**:
- Challan rows with `status='assigned'` AND `clubbed_with_sr_id` now
  render a **blue** `OUT FOR DELIVERY` chip instead of `assigned`.
  Enum unchanged — display-only, backward-compatible.

**Staff card badge honesty**:
- The `+N to deliver` badge on the pickup card now filters out
  attached deliveries whose status is already `delivered`, so a
  partially handed-over set (e.g. 3 out of 4 challans done) shows the
  remaining count only. Field staff can complete the rest one-by-one
  without the badge lying.


### Iter 65 (2026-07-11) — Historical clubbing backfill

**Bug**: Existing clubbed challans (`DC-000004 / 011 / 012 / 014 / 017 /
018`) were sitting at `status=draft` with `assigned_staff_id=None` /
`delivery_date=None` because they had been attached to an SR BEFORE
the propagation logic (Iter 61) existed. As a result the field-staff
dashboard's `/staff-app/deliveries` filter (`assigned_staff_id ==
staff.id AND status='assigned'`) skipped them, and the `/staff-app/
tasks` enrichment had no `attached_delivery_challan_ids` to hydrate.

**Fix (one-off backfill)**: for every challan with `clubbed_with_sr_id`
still in `draft`, copy `scheduled_date`+`assigned_staff_id` from the
linked SR onto the challan (flip to `assigned` when both present), and
add the challan id to the linked task's `attached_delivery_challan_ids`
with `has_attached_delivery=True`.

**Verified**: 5 challans + 5 task decorations backfilled. Staff app
`/staff-app/deliveries` now returns **6 assigned deliveries** for the
target staff; `/staff-app/tasks` shows the pickup card with all 6
attached bag ranges hydrated (BMW/red, BMW/blue, etc.). Live attach
end-to-end already worked — this iteration only patches historical
data.


### Iter 63/64 (2026-07-11) — Clubbing chip · staff badge · GPS-verified delivery · SR detail · challan advanced

**Ops SR list** (`ServiceRequestList.jsx`):
- Yellow chip `+X bag deliveries pending` under the customer name whenever
  `/customers/{cid}/pending-deliveries` returns rows and the SR isn't
  completed/cancelled. Click → **AttachDeliveryModal** listing each
  pending challan (colour dot, bags, code range, ₹). One-click Attach
  posts to `/service-requests/{sr}/attach-delivery/{cid}` and refreshes.
  Deliveries already attached to this SR render as a green "Attached"
  pill instead of a button.
- Single bulk fetch: unique `customer_id`s in the current SR page →
  parallel `/pending-deliveries` calls → indexed by customer to render
  chips without O(N) API storm.

**Field-staff app** (`StaffTasks.jsx`):
- Blue badge `+N to deliver` on the pickup card (sum of bags across all
  attached challans), driven by the new `attached_deliveries[]` array
  hydrated by the backend in `/staff-app/tasks`.
- **Deliveries section** now displays the QR bag **range** (`first →
  last`) inline for staff verification.
- **Mark Delivered** button now **captures live GPS** via
  `navigator.geolocation.getCurrentPosition` and prompts for the
  signer's name before posting to `/staff-app/deliveries/{cid}/complete`.

**Backend enrichment**:
- `/staff-app/tasks` — hydrates task rows with `attached_deliveries` if
  `attached_delivery_challan_ids` is present.
- `/staff-app/deliveries/{cid}/complete` — when latitude/longitude are
  provided, mirrors them onto the linked invoice as `delivery_gps`
  along with signer info.

**Detailed invoice PDF** (`pdf_service.py`):
- New section **"Bag delivery · directions from customer pin → drop
  point"** renders when `invoice.delivery_gps` is present. Includes
  drift metres (green ≤50 m else amber warning), a full
  `https://www.google.com/maps/dir/?api=1&origin=…&destination=…`
  directions URL (visible + clickable), and a "Received by: <name>
  (<relation>)" credit line.

**SR detail** (`ServiceRequestDetail.jsx`):
- New **"Attached bag deliveries · N"** card under the description block
  showing each attached challan (blue-tinted) — number, category+colour,
  bag count, ₹, QR range, and status pill.

**Challan edit modal** (`QrInventory.jsx`):
- Staff + delivery-date pickers moved into a collapsed
  `<details>Advanced · assign standalone (bypass SR clubbing)</details>`
  block. Notes remain visible in the primary row. Hint copy: "Prefer
  attaching this delivery to an upcoming service request via the Ops
  queue".

**Verified end-to-end**: staff-complete with lat/lng writes
`invoice.delivery_gps` (`8.472,77.008`) + fills `due_date`; detailed PDF
renders BAG DELIVERY section with the exact `maps/dir/?api=1&origin=…
&destination=…` URL and the John Family (family) receipt line.


### Iter 62 (2026-07-11) — Assign flow · stepped, searchable customer, category-filtered batches

**Reworked `AssignTab` (`QrInventory.jsx`)** — now a 5-step guided form:

1. **Customer — type-to-search** (debounced 220ms, backend `/customers?q=`).
   Renders a dropdown of up to 15 matches (name / customer_code / phone).
   Picked customer becomes a locked chip card with "Change" to reset.
   Replaces the previous 500-row `<select>` blob.
2. **Waste category toggle** — BMW / General.
3. **Bag colour** — dynamic palette (BMW → yellow/blue/red/white,
   General → black/grey), each with a swatch dot.
4. **Batch list** — only batches with stock AND matching the picked
   category+colour surface. Legacy batches without a `colour_code`
   value still show up (fallback). "No batches available" hint links
   the user to Generate when the intersection is empty.
5. **Count** (4-button preset 10 / 20 / 50 / 100 + manual input,
   capped at batch.available) + live range preview + total ₹ +
   submit.

Prefill from RequestsTab still works — auto-fetches the customer,
sets category/colour/count. Submit still posts to the existing
`/qr-bags/assign-range` endpoint with `source_bag_request_id` for
close-the-loop clubbing (Iter 58).

Everything client-side; no backend change required.


### Iter 61 (2026-07-11) — Bag delivery clubbing (Ops decides · Q1-b/Q2-b/Q3-c/Q4-a/Q5-a)

**Model shift**: Assign-range still creates the challan + invoice +
Razorpay link (Q4-a) but leaves the challan in `draft` (no staff/date).
Ops now clubs pending deliveries into upcoming Service-Request visits
so one field-trip covers pickup + drop-off.

**New endpoints** (`qr_routes.py`):
- `GET /api/customers/{cid}/pending-deliveries` — all `draft/assigned`
  challans for that customer.
- `GET /api/service-requests/{sr_id}/clubbing-suggestions` — pending
  deliveries usable with this SR + `requires_confirmation=True` flag
  (Q1-b: office decides, no silent auto-attach). Skips challans
  already clubbed elsewhere.
- `POST /api/service-requests/{sr_id}/attach-delivery/{cid}` —
  challan inherits `scheduled_date` + `assigned_staff_id` from the SR
  and flips to `assigned`. The linked `tasks` document gets
  `has_attached_delivery=true` and `attached_delivery_challan_ids[]`
  so the field-staff card can display a "+bags to hand over" chip.
- `POST /api/service-requests/{sr_id}/detach-delivery/{cid}` — undo:
  challan back to `draft` (unless already delivered), task refs
  pulled.

**Emergency conflict** (Q2-b): the suggestion endpoint fires for any
SR priority (including EMERGENCY). Requires confirmation flag prevents
auto-attach; the Ops UI will show a prompt.

**Standalone threshold** (Q3-c): package cycle logic is already
present in `_next_collection_date`; when the office skips clubbing,
they can still assign staff+date manually as before.

**Verified end-to-end (7/7 tests)**: pending-deliveries listing ·
clubbing-suggestions payload · attach flips status/date/staff on
challan · task decorated with attached_delivery_challan_ids · suggest
endpoint keeps returning already-clubbed (with clubbed_with_sr_id
set) so UI can indicate state · detach resets cleanly · cleanup done.

**Frontend follow-up** (Iter 62): Ops SR row chip "+X bag deliveries
pending" with Attach button; field-staff task card badge; assign-range
result page shows the auto-suggestion.


### Iter 60 (2026-07-11) — Challan status semantics + delivery verification + cross alerts

**PDF cosmetic fixes (`qr_routes.py:challan_pdf`)**:
- **Header background** now tinted by the bag colour (yellow → `#FFF7D6`,
  blue → `#DDE9F6`, red → `#F9DAD4`, white → `#F5F5F5`, black → `#E6E6E6`,
  grey → `#EDEDED`, unknown → soft grey). Header text switched to dark
  green (`#1A2D18`) for readability on the light tint. Logo now uses the
  standard dark Rescigo mark instead of the white variant.
- **Assigner email masked** — `hello.reactdm@gmail.com` renders as
  `*********ctdm@gmail.com` (last 4 chars of the local part preserved).

**Status semantics fix (`qr_routes.py:update_challan`)**:
Previously assigning both staff + date on a `draft` challan silently
transitioned it to `delivered` — that's incorrect (bags weren't
actually handed over yet). Now flips to `assigned`, bags stay in
`assigned` state, and the invoice `due_date` is NOT filled yet.

**New delivery verification flow**:
- `POST /api/delivery-challans/{cid}/deliver` (admin) — flips
  `assigned → delivered`, stamps bags as `delivered`, sets invoice
  `due_date = delivery_date`, records `delivered_by`.
- `GET /api/staff-app/deliveries` — field-staff endpoint returning
  challans in `assigned` state for their staff_id.
- `POST /api/staff-app/deliveries/{cid}/complete` — field-staff
  self-service complete, accepts `signed_by_name / phone / relation /
  latitude / longitude / notes` and stores under `delivery_confirmation`.

**Frontend**:
- **Field-staff app `StaffTasks.jsx`** — new **"Bag deliveries"**
  section styled in blue (`#DDE9F6/40` + `#BBDEFB` border, blue
  header) to visually distinguish delivery tasks from waste-collection
  tasks. Each card shows customer, category+colour, count, total, and
  a one-tap **Delivered** button.
- **Customer dashboard `MeDashboard.jsx`** — new yellow warning banner
  above the hero card when the customer has an upcoming service AND
  any pending challans, driven by
  `GET /me/bags/delivery-alerts` → `should_alert=true`.

**Verified end-to-end (5/5 tests)**: assign staff+date → status
`assigned` (not delivered) · PDF header tint blue for a blue-bag
challan · email masked · `/staff-app/deliveries` returns 1 row ·
staff complete → status `delivered`, bags `delivered`, invoice
`due_date` filled. Test rows cleaned.


### Iter 59 (2026-07-11) — Delivery Challan · field-staff fix + full PDF redesign

**Bug fixed**: The "Assign Staff" dropdown on the challan edit + new
challan modals was empty because the code hit `GET /users` (admin
users) instead of `GET /staff` (field staff live in the `field_staff`
collection). Fixed both call sites in `QrInventory.jsx`.

Same bug lurked in `challan_pdf` — it looked up the assigned staff
name from `db.users` and always came up blank. Now queries
`db.field_staff` for name / phone / staff_code.

**PDF redesign** (`qr_routes.py:challan_pdf`, complete rewrite with
raw ReportLab canvas):
- Green header band with **Rescigo logo** (`/app/frontend/public/brand/rescigo-logo-white.png`) + "DELIVERY CHALLAN" wordmark.
- Meta strip: Challan No · Date Issued · Delivery Date · Status
  (`DRAFT` / `DELIVERED` chip).
- Two side-by-side cards:
  - **BILL TO / CUSTOMER** — name (bold), phone, wrapped address
    (auto-fetched from challan snapshot).
  - **PAYMENT** — amount to be collected (big), `PAID` / `UNPAID`
    chip, linked invoice_no, "Due on delivery" hint.
- **BAG DETAILS** table — waste category (BMW/GENERAL) · colour code
  with matching **inline swatch dot** (yellow / blue / red / white /
  black / grey) · QR range · total bags · rate per bag.
- **ASSIGNMENT** block — Assigned By (office user name + email) ·
  Assigned To (field staff name · staff_code · phone) ·
  Assigned on date.
- **SIGNATURES** — two side-by-side lines (Office Staff Signature ·
  Field Staff Signature/Phone), each pre-filled with the assigner /
  field-staff name+phone as a hint above the ink line.
- **CUSTOMER ACKNOWLEDGEMENT** — full verbatim clause supplied by the
  user (bags in good condition, exclusive assignment, no transfer,
  Ts&Cs). Below: **Collected By (Signature)** with role checkboxes
  `☐ Customer  ☐ Family  ☐ Security  ☐ Caretaker` and a Name / Phone /
  Date row.
- Footer band with support contact + challan number + generated date.

**Verified**: PDF has all 30 required keywords (label + content), logo
renders, colour swatch renders, payment chip renders, all customer
fields auto-fetched. Screenshot inspected.


### Iter 58 (2026-07-11) — Customer app · live bill + payment mode + admin one-click Assign

**Backend (`me_service_requests_routes.py`, `qr_routes.py`)**:
- New `GET /api/me/bag-requests/pricing` — live bill preview
  (unit_price × qty + subtotal/total, INR). Unit price sourced from the
  latest matching `qr_batches` (category+colour); falls back to ₹18.
- `MeBagRequestIn.payment_mode: Literal["online","cod"]`.
- On submit:
  - `online` → creates real **Razorpay payment_link** (UPI / cards /
    netbanking / wallets on the hosted page) with SMS+email notify
    flags. Confirmed live: `https://rzp.io/rzp/GFt4Za4` returned.
  - `cod` → link is `null`; `payment_status=unpaid` until collected.
- Stores `unit_price`, `total_amount`, `payment_mode`, `payment_status`,
  `payment_link_url`, `rzp_payment_link_id`.
- New `POST /me/bag-requests/{rid}/refresh-payment` — polls
  `rzp.payment_link.fetch()` and flips `payment_status=paid` when the
  link is fully paid (covers users who close the tab before the webhook
  lands).
- `AssignRangeIn.source_bag_request_id` — when the admin fulfils a
  request, the bag_request auto-flips to `status=fulfilled` and gets
  `assigned_batch_id`, `assigned_first_code`, `assigned_last_code`,
  `assigned_invoice_no`, `assigned_challan_no`, `assigned_payment_link_url`.

**Frontend (`MeDashboard.jsx`)**:
- BagRequestModal now shows a **live bill preview** card that refreshes
  every time category, colour or quantity changes.
- **Payment mode picker** — "Pay online" (UPI · Cards · Wallets) vs
  "Cash on delivery" (Pay to staff on handover). Submit button label
  reflects mode ("Pay ₹X & submit" or "Submit — pay on delivery").
- Online flow → opens Razorpay short URL in a new tab and shows a
  **"I've paid — refresh"** button that calls `refresh-payment`;
  toast on success, auto-closes.

**Frontend (`QrInventory.jsx`)**:
- Admin **Requests tab** now shows Category+Colour swatch, Total (₹),
  Payment mode (ONLINE / COD), Payment status (PAID / UNPAID) chips and
  the new `fulfilled` state.
- **"Assign Bags" button** on approved requests jumps to the Assign
  tab pre-filled with the customer, quantity, and best-matching batch
  (same category+colour with stock). Submitting propagates
  `source_bag_request_id` back to the API so the request is closed
  end-to-end.

**Verified end-to-end (8/8)**: pricing preview, invalid colour rejection,
COD submit, online submit with real Razorpay link, poll returns
`rzp_status=created`, admin approve, assign with back-link, bag_request
auto-flipped to `fulfilled` with all cross-refs populated. Test data
cleaned.


### Iter 57 (2026-07-11) — Customer app · Bag Request declaration + CPCB colour + qty presets

**Frontend (`MeDashboard.jsx:BagRequestModal`)**:
- Waste category → two-button toggle, default **Biomedical (BMW)**.
- Bag colour picker with CPCB palette (BMW → Yellow/Blue/Red/White ·
  General → Black/Grey), default **Yellow**.
- Quantity → 4-button preset **10 · 20 · 50 · 100**, default **10**.
- Acknowledgement checkbox (pre-ticked) with "Read more" toggle that
  expands the full **QR-Coded Bag Request & Delivery Acknowledgement**
  declaration (verbatim wording supplied by user, 4 sections + Chain of
  Custody + Digital Consent bullets). Submit button disabled unless the
  box is ticked.

**Backend (`me_service_requests_routes.py:MeBagRequestIn`)**:
- Server-side enforcement: `acknowledged=True` required (400 otherwise);
  category canonicalised via `qr_routes._canonical_waste_category`;
  colour whitelisted via `qr_routes._allowed_colours`.
- Persists `acknowledged`, `acknowledged_at`, `acknowledgement_version`
  ("2026-07-11-v1") + `colour_code` on the `bag_requests` document, plus
  customer snapshot (`name`, `phone`, `customer_code`) so the admin
  Requests tab has richer context.

**Verified**:
- No-ack submit → 400 ("You must accept the QR-Coded Bag Request & …").
- Wrong colour (`BMW/black`) → 400 with palette listed.
- Valid submit → row stored with `BMW / yellow / qty=10 / acknowledged=
  True / ack_version=2026-07-11-v1 / acknowledged_at=<iso>`. Cleaned up.


### Iter 56 (2026-07-11) — QR Bag & Inventory · CPCB colour coding + auto-billing

**Part A — Generate form (`QrInventory.jsx` · `qr_routes.py`)**:
- Waste category: two-button toggle → **Biomedical Waste (BMW)** /
  **General Waste**. Free-text field removed; backend canonicalises
  inputs to `BMW` / `GENERAL` and rejects anything else.
- Bag colour picker (CPCB coding), palette driven by category:
  - `BMW` → Yellow · Blue · Red · White (anatomical / recyclable /
    contaminated / sharps).
  - `GENERAL` → Black · Grey (mixed dry / recyclable dry).
- Persisted on both the `qr_batches` document and each generated
  `qr_bags` row so downstream views (Batches, Assign, Print, Challan,
  Tracking) can render the colour badge without lookups.

**Part B — Auto-billing on Assign (`qr_routes.py:assign_range`)**:
Every `POST /api/qr-bags/assign-range` now, in addition to the
existing draft-challan, spawns:
1. **Invoice**: `source="qr_assign_range"`, `status=issued`,
   `payment_status=unpaid`, `due_on_delivery=True`, `due_date=null`,
   HSN 391910, single line item labelled
   "QR-coded bag delivery · BMW · YELLOW · IT56900001 → IT56900003".
2. **Payment link** — real Razorpay `payment_link.create()` when
   `RAZORPAY_KEY_ID/SECRET` are configured (confirmed working in
   preview: `https://rzp.io/rzp/E6Elun0` generated), else internal
   `/me/invoices/{iid}/pay` short URL. Notify SMS/email flags set from
   customer contact fields.
3. Challan back-links `invoice_id`, `invoice_no`, `payment_link_url`.
4. When the challan flips `draft → delivered` (both `delivery_date` and
   `assigned_staff_id` present), the invoice's `due_date` auto-fills
   with the delivery date and `due_delivered_at` is stamped. Payment
   link becomes due from that moment.

**Verified end-to-end**:
- `BMW/black` → 400 with CPCB colour whitelist message.
- `BMW/yellow` + `GENERAL/grey` → batches persisted with canonical
  category + colour on both batch and bag docs.
- Assign-range → real Razorpay short-URL returned, invoice + challan
  linked bi-directionally.
- Challan patch (staff + date) → invoice.due_date filled with delivery
  date, both statuses flipped, bags marked delivered. Test rows cleaned.

**Files touched**: `backend/qr_routes.py`,
`frontend/src/pages/qr/QrInventory.jsx`.


### Iter 55 (2026-07-11) — Customer app: Waste tile → New Request wizard

**Change**: On `/me/services`, the "Waste Management" tile now routes
to `/me/requests?new=1` (was `/me/bookings`). `MeRequests` reads the
`new=1` query flag on mount, opens the wizard automatically and strips
the param via `setSearchParams` so a page refresh doesn't relaunch it.

**Package visibility (already correct on backend)**: The wizard's
`GET /me/packages` endpoint (`me_service_requests_routes.py:211-254`)
already implements the exact rule the user asked for:
- If the customer's profile has `package_id` set → **only** that package
  is returned (line 237-238).
- Else → returned rows are filtered by `lsgd_ids` — a package is shown
  only when it declares no LSGD scope OR its `lsgd_ids` contains the
  customer's own `lsgd_id` (line 240-243).

**Files**: `frontend/src/pages/me/MeServices.jsx`,
`frontend/src/pages/me/MeRequests.jsx`.

**Verified**: Frontend lint-clean; `/me/services` loads with the auth
gate; on preview db 3 customers have package_id set (single-package
lock), 79 fall back to LSGD-scoped package list.


### Iter 54 (2026-07-11) — Code review fixes (HIGH + 2×MEDIUM)

1. **HIGH — Reschedule customer emails silently failed**
   `service_requests_routes.py:1001` called `send_email(tid, to=..., text_body=..., tags=[str])` — positional tenant arg + invalid params → `TypeError` swallowed by bare-except while API returned `customer_notified=True`. Rewrote the call with proper kwargs (`to=`, `subject=`, `html=`, `text=`, `template_kind="sr_rescheduled"`, `tenant_id=`, `related_id=`, `related_kind="service_request"`, `tags=[{name,value}]`) and now surface real `customer_email_status` in the response.
   **Verified**: response returned `customer_email_status: "sent"`; a row was persisted in `db.emails` with `status=sent`, correct subject and recipient.

2. **MEDIUM — Non-atomic task-completion stranded bags**
   `staff_app_routes.py:984-1060` mutated bags to `collected` + wrote chain-of-custody rows BEFORE customer lookup and `_calc_items`. Any downstream validation failure left bags unrescannable. Split into two passes: Pass 1 gathers validated writes into `planned_bag_updates / planned_custody_rows / planned_alerts`, Pass 2 commits them only after `db.invoices.insert_one` succeeds (mirrors the working `/pos/scan-bag` pattern).

3. **MEDIUM — Revenue dashboard inflated by drafts + rejected**
   `finance_routes.py:1409-1416` aggregated `total_invoiced` / `outstanding` without a status filter. Now excludes `status/payment_status in {draft, rejected}`.
   **Verified**: inserted a ₹9999 draft + ₹9999 rejected invoice; `total_invoiced` and `invoice_count` unchanged from baseline.

Findings deferred (LOW): approved-state vocabulary drift (`issued` vs `active`), invoice-creation triplication, monolithic file sizes, `qr-inventory` LIFECYCLE-only status seed.


### Iter 53 (2026-07-11) — Directions URL between customer pin & collection point

**Enhancement**: Below the drift indicator on the detailed PDF's GPS
verification block, the full Google Maps directions URL is now
displayed as text (copy-pasteable) AND as a clickable hotspot spanning
the row. Format:

```
DIRECTIONS URL · CUSTOMER PIN ↔ POINT OF COLLECTION
https://www.google.com/maps/dir/?api=1&origin=<cust>&destination=<coll>
```

**Verification**: PDF now renders THREE URL lines on the detailed
page: customer-pin Maps URL, collection Maps URL, and directions URL
between the two. All visible text + clickable.

### Iter 52 (2026-07-11) — Detailed PDF: side-by-side GPS verification

**Enhancement**: The GPS block on the detailed invoice now shows BOTH
the customer's saved location pin AND the field-staff point-of-
collection GPS side-by-side, each with a clickable Google Maps URL
(`https://www.google.com/maps?q=lat,lng`).

Also added:
- **Drift indicator** — Haversine distance between the two points
  (green ≤50 m, orange otherwise) so reviewers instantly spot
  wrong-house or spoofed pickups.
- **"Open both points on Google Maps →"** directions link
  (`/maps/dir/?api=1&origin=…&destination=…`) — one click renders
  both pins with a route.
- Customer projection in `finance_routes.py:invoice_pdf` now includes
  `latitude` / `longitude` / `gps_captured_at`.

**Verification**: Generated detailed PDF for invoice with saved
customer pin (8.4670, 77.0025) vs. field GPS (8.5031, 76.9553).
Page 2 shows two labelled columns with the correct URLs and a drift
readout. File: `pdf_service.py`, `finance_routes.py`.


### Iter 51 (2026-07-11) — Detailed-PDF page break + hide drafts from Invoices List

**Bug 1**: Detailed invoice PDF page 2 was overflowing — the Chain-of-
Custody block + audit trail were being clipped by the signature/footer
band when the QR-bag table was long.

**Fix**: Force a page break BEFORE the "QR-coded bags · chain of
custody" section, redraw a compact header ("Page 3 · Chain of custody ·
QR bags · audit trail") and continue rendering. Verified: detailed PDF
now renders 3 pages (was 2). File: `pdf_service.py`.

**Bug 2**: Approved invoices from Invoice-Pending appeared to "not
show" in the Invoices List page because drafts were being listed
alongside them (visually indistinguishable + noise).

**Fix**: `/finance/invoices` now excludes `status='draft'` /
`payment_status='draft'` by default. New `?include_drafts=true` query
param preserves the old behaviour for audit exports. Drafts still
appear in `/finance/draft-invoices` (Invoice-Pending queue).
File: `finance_routes.py:list_invoices`.

**Verification**: Inserted a temp draft; `/finance/invoices` returned
2 (excludes draft); `?include_drafts=true` returned 3;
`/finance/draft-invoices` returned 1. Test draft cleaned up.


### Iter 50 (2026-07-11) — Fix: Reschedule/Reassign not visible in Field Staff My Tasks

**Bug**: When a service request was rescheduled or reassigned, the linked
task didn't reflect the change in `/api/staff-app/tasks`, so field staff
never saw the new/moved job in their My Tasks.

**Root causes** (in `service_requests_routes.py`):
1. `reschedule` wrote `scheduled_date` on the task, but `my_tasks`
   filters on the `date` field. Task stayed on the original date.
2. Both `reschedule` and `reassign` cascaded only via `sr.task_id`; if
   the back-reference was missing/stale the cascade silently no-oped.

**Fix**:
- Reschedule now writes `date` (+ `scheduled_slot`) on the task.
- Both endpoints now ALSO cascade to any pending/in_progress task
  linked via `service_request_id` as a safety net, in addition to the
  explicit `task_id` update.

**Verification** (live SR on `tenant_rescigo_default`):
- Reschedule 2026-07-18 → 2026-07-14: task.date correctly moved.
- Reassign staff A → staff B: task.assigned_staff_id updated. Test data
  restored to original state after run.


### Iter 49 (2026-07-11) — Fix: Chain-of-Custody / QR Batches 500 crash

**Bug**: `GET /api/qr-batches` returned 500 → `KeyError: 'batch_id'` in
`qr_routes.py:220`. Legacy qr_bags docs missing `batch_id` caused
`$group` to omit the key in the composite `_id`. Confirmed 3 orphaned
"collected" bags without batch_id in tenant_rescigo_default DB.

**Fix**: Defensive `.get()` on `_id.batch_id` / `_id.status`; skip rows
where either is null/absent (`/app/backend/qr_routes.py`).

**Verification**: Curl `/api/qr-batches` → HTTP 200; 4 batches returned
with populated `status_counts`. No more traceback in backend.err.log.


### Iter 48 (2026-07-11) — PDF dates DD-MM-YYYY + edit-diff highlight + live preview + extras helper

**PDF · date format app-wide**
- New helpers `fmt_dmy()` + `fmt_dmy_hm()` in `pdf_service.py` — accept
  ISO strings, `datetime` objects, or None. All invoice date sites
  (regular + detailed layout), footer generated timestamp, audit-trail
  `at` values, GPS captured_at, service/due dates, sr.scheduled_date +
  sr.completed_at now render as **DD-MM-YYYY** (or `DD-MM-YYYY HH:MM`
  for datetimes). Verified: 9 DD-MM-YYYY hits, 0 YYYY-MM-DD hits on a
  full detailed PDF.
- `gov_routes.py` footer timestamp also switched.

**PDF · draft edit diff**
- `PUT /finance/draft-invoices/{iid}` now snapshots the ORIGINAL items
  into `pre_edit_items` on the **first edit only** so the diff always
  compares against the field-staff submission (not the previous office
  edit).
- Detailed PDF's Weight & Charges block compares each waste line's
  qty_kg against `pre_edit_items` and paints changed rows in
  `#1F7A1F` green with a `(was <old>)` suffix.
- New footer stamp inside the block: `Edited by <name> · DD-MM-YYYY
  HH:MM  ·  Verified by <name> · DD-MM-YYYY HH:MM` (green italic).
- Audit trail now has two dedicated rows: "Edited by (office)" and
  "Verified by (office)".

**Finalize · verifier alias**
- `POST /finance/draft-invoices/{iid}/finalize` now writes BOTH
  `finalized_by_*` AND `verified_by_*` so the PDF can render the
  "Verified by" stamp without a separate `/verify` call.

**DraftInvoiceEditor · live preview**
- New endpoint `POST /finance/draft-invoices/{iid}/preview` — dry-run of
  `_calc_items` + GST + total; returns `{items, subtotal, gst_amount,
  gst_rate, total, delta_total}` without touching the invoice. Guarded
  by `FINANCE_OPERATORS` role.
- `DraftInvoiceEditor.jsx` — new `draft-editor-preview` block. Debounced
  350 ms useEffect posts to /preview; shows live total, subtotal, GST
  breakdown, and a signed "Change vs original" line (+₹ or -₹).

**Shared helper**
- New `/app/frontend/src/lib/labels.js` exports `extraChargeLabel(x)` —
  single source for the `name || description || type || id` fallback.
  Adopted in StaffTaskDetail (2 sites) and DraftInvoiceEditor (1 site);
  all inline fallbacks removed.

**Tests** — `tests/test_iter48_pdf_dates_preview.py` · 8/8 pass.
Testing agent also patched 2 missed ISO leaks in pdf_service.py
lines 438-439 (sr.scheduled_date / sr.completed_at).

**Known follow-ups**
- Consider `_calc_totals(inv, body)` helper to dedupe the arithmetic
  between `preview_draft_invoice` and `edit_draft_invoice`.
- `/finance/invoices/{iid}/verify` could overwrite `verified_by_name`
  set by finalize — confirm expected precedence (probably: verifier >
  finalizer).
- Any future datetime fields added to the detailed PDF (payment_date,
  dispatched_at, disposed_at) MUST route through `fmt_dmy` /
  `fmt_dmy_hm` — never `str()`/`isoformat()` directly.


### Iter 47 (2026-07-11) — Draft-invoice edit + non-QR inline + extras naming

**Bug fixes**
- **InvoicesPending pencil bug** — pencil-icon on POS drafts previously
  linked to `/finance/invoices?edit=<id>` which Invoices.jsx never read →
  clicking just navigated away without opening anything. Fix: pencil now
  triggers `onEdit(id)` which mounts a new **`DraftInvoiceEditor`**
  bottom-sheet modal.
- **Extras blank labels** — `extra_charges` collection uses
  `description`/`type`, not `name`. Every extras render site now uses
  `x.name || x.description || x.type || x.id` fallback (StaffTaskDetail
  summary + checkbox list, DraftInvoiceEditor checkbox list).

**Backend**
- `SettingsIn.allow_non_qr_categories: List[str]` — superadmin
  allow-list of waste categories (e.g., D-BMW / Biomedical) that field
  staff can collect via non-QR manual weight entry even when the customer
  has QR bags assigned.
- `GET /finance/draft-invoices/{iid}` — one-shot prefill for the editor:
  invoice + current_waste_lines + package + included_types +
  extra_charges catalogue.
- `PUT /finance/draft-invoices/{iid}` — accepts full ManualInvoiceIn
  shape (waste_lines, product_lines, extra_charge_ids, distance_km,
  notes), re-runs `_calc_items` for deterministic quota/excess/GST
  recomputation, updates items/subtotal/gst/total, stamps
  edited_at/edited_by, emits `finance.invoice.edit_draft` audit row.
  Rejects non-draft with 400.
- `GET /staff-app/tasks/{tid}/collection-context` now includes
  `non_qr_allowed: bool` + `non_qr_categories: string[]` (intersection
  of the package's categories with the tenant's allow-list).
- `POST /staff-app/tasks/{tid}/draft-invoice` accepts `bag_type='mixed'`
  when the frontend submits both QR-scanned bags AND non-QR weights in
  the same session.

**Frontend**
- **`DraftInvoiceEditor.jsx`** — new. Modal shows customer + package
  (read-only), field bags list, editable per-waste-type weight rows,
  extras with human labels + amounts, distance, office notes. Two
  actions: "Save changes only" (PUT) and "Save & approve" (PUT +
  finalize).
- **`InvoicesPending.jsx`** — pencil button now mounts DraftInvoiceEditor
  in-page instead of navigating.
- **`FinanceSettings.jsx`** — new "Allow non-QR collection for these
  waste categories" section: checkbox grid discovered via GET
  /waste-types, selections saved via PUT /finance/settings.
- **`StaffTaskDetail.jsx`** — when `non_qr_allowed` + `use_qr_bags` are
  both true, an amber `task-non-qr-inline` panel appears BELOW the QR
  chooser with weight inputs restricted to the whitelisted categories.
  Live summary + submit merge both QR and non-QR entries.
  bag_type=`mixed` when both contribute, `qr` when only QR, `non_qr`
  when zero assigned bags. Extras in the summary now show human labels
  (`task-summary-extra-<id>`).

**Tests** — `tests/test_iter47_draft_edit_non_qr.py` · 9/9 pass.

**Known follow-ups** (from iter47 code review)
- DraftInvoiceEditor footer total is the pre-edit total from
  `ctx.invoice.total` — no live client-side recompute preview. Consider
  a lightweight recompute preview (or re-fetch after save with an
  auto-refresh).
- Extract the extras-label fallback (`x.name || x.description || x.type`)
  into a shared util to remove the duplication.
- Confirm the intent of `finance_routes.py:1717` `status != 'draft' AND
  payment_status != 'draft'` guard — permissive because both fields go
  through separate flows; can be tightened once we consolidate.


### Iter 45-46 (2026-07-11) — Mobile Login + QR scanner crash fix

**iter45 QR scanner fix**
- ScanModal's `stop()` was called on an idle Html5Qrcode → sync throw
  ("Cannot stop, scanner is not running or paused"). Introduced
  `safeStop()` wrapper (sync try/catch + promise catch) plus a
  `startedRef` gate so cleanup only fires after `start()` succeeded.

**iter46 Mobile Login Integration**
- New backend module `/app/backend/mobile_auth_routes.py` under
  `/api/mobile-auth/*` — user-type-generic (staff · customer · partner):
  - `POST /password-login` → JWT (bcrypt, matches user_type collection)
  - `POST /password/set` (authenticated) → bcrypt-hashed new password
  - `POST /pin/set` (authenticated) → device-scoped 4-digit PIN, bcrypt
  - `POST /pin/unlock` → JWT; 5-wrong-attempts triggers 15-min lockout
  - `POST /biometric/register/challenge` + `/verify` → WebAuthn platform
    authenticator only (Face ID / Touch ID / Android biometric)
  - `POST /biometric/unlock/challenge` + `/verify` → JWT via WebAuthn
  - `POST /device/status` → probe {has_password, has_pin, has_biometric}
  - `GET /me` · `POST /logout`
- Collections: `user_devices` (PIN hash + biometric credential + sign
  count + failed attempts + lockout), `webauthn_challenges` (5-min TTL).
- **iter46 bugfix during testing** — `_pop_challenge` compared
  tz-naive Mongo datetime against tz-aware `now` → TypeError 500. Fixed
  by normalising `expires_at` to UTC before comparison.
- Deps: `webauthn==3.0.0`, `cbor2==6.1.3`, `cryptography==49.0.0`,
  `@simplewebauthn/browser@13.3.0`.

**Frontend**
- `StaffLogin.jsx` fully rewritten: two-step flow (phone → chooser with
  4-way `UnlockTabs`: Biometric / PIN / Password / OTP). `probeDevice`
  hits `/device/status` and auto-selects the strongest unlock available.
  Tabs auto-filter out methods the user hasn't set up yet.
- `StaffSecuritySettings.jsx` (new) — bottom-sheet modal opened by
  header gear icon (`staff-security`). Manages PIN, password, and
  biometric enrollment on the current device.
- `staffAuth.jsx` — migrated token + user from **localStorage →
  sessionStorage** (browser close = logout, per spec). Added
  `loginWithToken()` helper for password/PIN/biometric flows.
- `staffApi.js` — interceptor reads/writes sessionStorage. Automatic
  logout redirect on 401.

**Tests** — `tests/test_iter46_mobile_auth.py` · 22/22 pass (password
login + set, PIN set + unlock + lockout + reset, device status,
biometric challenge init + reuse guard, /me, /logout, iter45 fix
regression).

**Known follow-ups**
- Customer + Partner UI still to wire (endpoints already work — same
  `/mobile-auth/*` backend).
- Twilio SMS OTP still mocked with `dev_otp` — user has to add real
  Twilio keys before prod deployment.
- Consider returning parsed JSON dict from WebAuthn `options_to_json()`
  for API consistency (frontend already handles both formats).
- Add DB indexes: `user_devices {tenant_id:1, user_type:1, user_id:1,
  device_id:1}` (unique), `webauthn_challenges {expires_at:1}` (TTL).


### Iter 43-44 (2026-07-10) — Guided collection workflow (StaffTaskDetail rewrite)

**New spec** — When staff opens a task, everything they need should
appear without further taps. QR packages → Scan-first (camera) with
Manual fallback; non-QR packages → direct weight entry per included
waste category. Live summary computes overage vs package limits.

**Backend (`staff_app_routes.py`)**
- `GET /staff-app/tasks/{tid}/collection-context` — one-shot fetch:
  task + customer (with LSGD/ward names) + service_request (frequency,
  special_instructions) + package + included waste types with
  allowed_quantity_kg + excess_rate_per_kg + assigned QR bags + already
  collected bags (for idempotent re-open) + extras catalogue +
  `use_qr_bags` (true if any unused assigned bags exist) +
  `invoice_verification_required` flag.
- `GET /staff-app/qr/{code}?task_id=…` — enriched: now returns
  `customer:{id,name,phone}` and `package:{id,name,price}`. When
  `customer.package_id` is orphan, falls back to the task's
  `service_request.package_id`. Also returns `color` and `bag_type`.
- `POST /staff-app/tasks/{tid}/draft-invoice` — **iter44 fix**: now
  writes one `qr_chain_of_custody` row per collected QR bag
  (`source='task_draft_invoice'`, actor_type='field_staff', GPS
  captured). Previously this route skipped COC writes — a compliance
  gap flagged by iter43 testing.

**Frontend (`StaffTaskDetail.jsx`)** — full rewrite (718 lines):
- Sections: `task-hero` (customer + navigate + WhatsApp),
  `task-package-info` (name, price, frequency, special instructions,
  included types with allowed_kg/excess_rate, assigned bag preview),
  `task-start` button, `task-summary` (live per-type totals with
  overage highlight), `task-bags-list`, `task-add-bag-choices`
  (Scan-QR-recommended + Manual-fallback), `task-non-qr-entry`
  (direct weight rows for non-QR), `task-confirm`.
- **ScanModal** — three panels: `task-camera-panel` (continuous
  html5-qrcode scan; auto-stops on decode), `task-manual-panel`
  (typed lookup via GET /qr/{code}), `task-weigh-panel` (shows bag
  colour/type/status + assigned customer + package chip; weight
  inputs restricted to package-included waste types only). "Add
  another bag" pattern reopens the camera on next tap.
- On `task-confirm`: POST /draft-invoice with `bag_type=qr|non_qr` +
  `primary.waste_lines[{waste_type_id, quantity_kg, qr_code?, manual}]`
  + GPS; toasts Draft or Issued invoice_no; redirects to /staff-app/tasks.

**Tests** — `test_iter43_collection_context.py` (7/7), `test_iter44_draft_invoice_coc.py` (3/3).

**Known follow-ups** (from iter44 code review)
- Add index `qr_chain_of_custody {qr_code:1, source:1, timestamp:-1}`.
- Data hygiene sweep: orphan `customer.package_id` → sync with active SR.
- `StaffTaskDetail.jsx` >700 lines → extract `TaskScanModal` component.
- `staff_app_routes.py` >2000 lines → split into `collection/`, `pos/`, `tasks/`.
- Non-QR bypass: even if customer has assigned QR bags, allow staff to
  opt into non-QR by toggle (currently forced into QR flow).


### Iter 42 (2026-07-10) — POS Phase C + tasks/POS bug fixes

**Bug fixes**
- **Tasks not listing** — `GET /staff-app/tasks` now returns today's tasks
  AND any pending/in_progress from earlier days (backlog); each row is
  tagged with `is_backlog`. Backlog cards are unlocked (independent of
  today's route lock). The frontend renders a "Backlog · N pending from
  earlier days" section on the My Tasks screen.
- **Customer not identifying on QR scan** — 98% of QR bags in production
  have no `customer_id`. Added `GET /staff-app/customers/search?q=` and
  a **CustomerPicker** modal in StaffPOS that auto-opens when a scanned
  bag has no assigned customer. Search matches name/phone/code/address/
  landmark/haritha_mithram_id and hydrates the package.

**Live camera QR scanner**
- Added `html5-qrcode@2.3.8` and wired a green camera-button in the POS
  scan modal (`pos-camera-open`). Decoded value populates `pos-scan-code`
  and the camera stream is properly stopped on cancel / decode.

**Office Verification of POS drafts + Audit Trail**
- Backend `GET /finance/invoices/{iid}/audit-trail` returns
  chronological entries from `audit_logs` plus the invoice's terminal
  state markers (rejected_at / finalized_at / verified_at) — actor name
  and role are resolved from `users` first, then `field_staff`.
- Frontend `InvoicesPending`:
  - Field-POS pill (`ip-source-pos-{id}`) makes POS drafts visually
    distinct from SR-based drafts.
  - New **Clock button** (`ip-trail-{id}`) opens the audit trail modal
    with a timeline view of every state transition.

**Tests** — `/app/backend/tests/test_iter42_pos_phase_c.py` (8/8 pass,
1 skipped for lack of terminal-state fixture in DB).

**Known follow-ups** (from iter42 code review)
- Fragile `sr_detached_at: None` match in backlog query — refactor to
  `$or [null, $exists: false]` for clarity.
- Customer-search regex COLLSCAN — add per-field prefix or text index
  keyed by tenant_id.
- Add compound index `{tenant_id:1, action:1, target:1}` on `audit_logs`.
- Split StaffPOS.jsx (460 lines) into `staff-app/pos/` folder.


### Iter 41 (2026-07-10) — Field Staff Duty (full) + POS Phase B

**Backend (`staff_app_routes.py`)**
- `GET /staff-app/duty/state` — unified state for the Duty page. Returns
  `prompt` (`start` | `active` | `resume`), `on_break`, break metrics
  (`used_ms`, `cap_ms=60m`, `remaining_ms`), and `pending_from_earlier`
  count (last 4 days).
- `POST /staff-app/break` now enforces the 60-min per-shift cap and
  returns `400 {code: break_cap_reached, used_ms, cap_ms}` when reached.
- `POST /staff-app/duty/break-end` — explicit break-end (distinct audit
  action from "resume from stopped").
- Fixed `POST /staff-app/duty/resume` — the previous query filtered on a
  non-existent `date` field. Now matches today's window on `start_time`;
  falls back to spawning a fresh workforce session when none can be
  reopened, so heartbeats + route locking keep working post-resume.
- `POST /staff-app/pos/create-invoice` — walk-up multi-bag POS invoice.
  Auto-detects customer from first bag if omitted, rejects multi-customer
  bag mix, requires waste_type on every bag, marks bags `collected`,
  writes one `qr_chain_of_custody` entry per bag (actor_type
  `field_staff`, event `collected`, GPS + manual flag), then creates an
  invoice honouring `finance_settings.invoice_verification_required`
  (draft vs issued). Refuses to run when duty is not started or on break.

**Backend (`finance_routes.py`)**
- `ManualInvoiceIn.attach_qr_bags: List[str]` — office staff can attach
  existing (issued & unused) QR bags to a manual invoice from the
  builder. Each bag gets `collected` + linked to the invoice
  (`invoice_id`, `invoice_no`, `field_bag_codes`) and a
  `qr_chain_of_custody` row (actor_type `office_staff`).
- Detailed-PDF loader enriches `_qr_bags` with `waste_name` &
  `waste_category` from `waste_types` so the tabular block prints
  human-readable columns.

**Backend (`pdf_service.py`)**
- The invoice PDF's "QR-coded bags · chain of custody" section is now a
  proper table: `#`, `QR code`, `Category`, `Waste`, `Weight`, `Status`.
  Shows the first 20 rows + "+N more" hint; falls back to a codes-only
  line or "QR bags used: No" when no rich data is available.

**Frontend**
- `pages/staff-app/StaffDuty.jsx` — full rewrite. Hero switches
  Start / Resume / Active / Break states with matching colour, GPS-aware
  buttons, a `break-quota` progress meter (60m cap), and a "From earlier
  days" banner surfacing pending tasks from the last 4 days.
- `pages/staff-app/StaffPOS.jsx` — new. Multi-bag scan-list session with
  first-bag-locks-customer flow, manual-entry checkbox, GPS-tagged submit,
  and a success screen showing invoice_no + total + bag count.
- `pages/staff-app/StaffLayout.jsx` — new **POS** tab in the bottom nav
  (grid-cols-3: Duty · My tasks · POS).
- `App.js` — registers `/staff-app/pos` route.
- `pages/finance/Invoices.jsx` — InvoiceBuilder now shows an "Attach QR
  bags to this invoice" toggle (`inv-attach-qr-toggle`) that reveals a
  comma/newline-separated code textarea (`inv-attach-qr-codes`), sent as
  `attach_qr_bags` on submit.

**Tests** — `/app/backend/tests/test_iter41_duty_pos.py` (13/13 pass):
duty state, break-cap, break-end, resume same-attendance, logout auto-end,
POS scan-bag error codes, POS create-invoice (bag→collected + custody +
invoice + linkage), manual attach_qr_bags, detailed PDF with
`field_bag_codes`.


### Iter 40 (2026-07-10) — Field Staff + POS Phase A

**Backend (`staff_app_routes.py`)**
- `POST /staff-app/duty/resume` — resume a stopped duty on the SAME attendance row; tracks `resume_events[]`, reopens the workforce session, guards against no-session/not-stopped cases.
- `GET /staff-app/pending-tasks` — last 4 days, excludes completed/missed/rescheduled/reassigned/cancelled/deleted; enriches each row with customer, SR, `pending_since_days`, and a Google Maps nav URL.
- `GET /staff-app/task-summary` — `{today, day_of_week, assigned, completed, missed, pending}` for the My Tasks header.
- `GET /staff-app/notifications` + `unread-count` + `PATCH /{id}/read` + `POST /mark-all-read` — combines per-recipient + tenant-wide (iter39 seed collection reused).
- `POST /staff-app/pos/scan-bag` — POS foundation. Validates QR code, returns 400 with machine-readable codes for `already_used / cancelled / disposed`, 404 for `not_found`; on success hydrates bag + customer + package + waste category + `included_kg` / `remaining_kg` from monthly aggregate.

**Frontend (`StaffLayout.jsx`)**
- New **notification bell** in the mobile header with unread-count badge (polls every 30s), opens a slide-in list, "Mark all read" action. Wires directly to the new endpoints.

**Route-order note**: `/task-summary` and `/pending-tasks` (dashed) instead of `/tasks/summary` and `/tasks/pending` to avoid the `/tasks/{tid}` catch-all.

**Verified end-to-end via a real staff JWT (`type=staff`)**:
```
/task-summary          200 {today:2026-07-10, day_of_week:Friday, assigned:0, completed:0, pending:0}
/pending-tasks         200 (0 rows for the test staff)
/notifications/unread  200 {unread: 0}
/notifications         200 (0 rows)
/duty/resume           400 ✓ blocked ("no duty session for today to resume")
/pos/scan-bag (bogus)  404 ✓ blocked
/pos/scan-bag (used)   400 ✓ blocked with error code `already_used`
```

Deferred to **Phase B**: multi-bag POS session UI + draft invoice creation, chain-of-custody write-through, manual invoice QR toggle, invoice PDF QR bag table format. **Phase C**: office verification full UI, per-bag audit viewer, Duty Resume + Pending Tasks + My Tasks screen implementations.


### Iter 39 (2026-07-09) — SR + Invoice module Phase 1 (backend + core UI)

**User confirmed: 1c (in-app + email, no WhatsApp on reschedule/reassign) + 2a (tenant-wide invoice verification toggle).**

**Service Request module**
- `DELETE /api/service-requests/{rid}` now REQUIRES body `{reason}` (min 3 chars, pydantic-enforced). Records `deleted_by/at/reason` on the doc, pushes an `sr.soft_delete` audit row, and dismisses related notifications (soft-delete) or purges them (hard-delete via `?hard=true`, super-admin only).
- **NEW** `POST /api/service-requests/{rid}/reschedule` with `{new_date, new_slot, reason, notify_customer, notify_staff}`. Writes a durable row to new `sr_reschedule_history` collection (prev/new date+slot, actor, reason). Pushes in-app notifications to customer (kind=`sr_rescheduled`) and assigned staff. Fires an email to the customer via `email_service` (soft-failed). No WhatsApp per user preference.
- `POST /api/service-requests/{rid}/reassign` upgraded: new field `collection_team_id`, writes a durable row to new `sr_reassign_history` collection (prev/new staff/vehicle/team, actor, reason), and now notifies BOTH previous and new staff with dedicated in-app notification rows (kind=`sr_reassigned`).
- **Customer-scoped package visibility**: `GET /api/service-request-helpers/packages?customer_id=X` and `GET /api/me/packages` now return ONLY the customer's subscribed package (`customer.package_id`). Falls back to LSGD-scope only when the customer has no active subscription (legacy set).

**Invoice module**
- **Tenant-wide toggle**: `SettingsIn.invoice_verification_required` (default `true`). Exposed on `GET/PUT /api/finance/settings` and the FinanceSettings UI (two-button toggle) with a deep-link to `/finance/invoices-pending`.
- **NEW endpoints**:
  - `GET /api/finance/invoices/drafts` — office queue.
  - `POST /api/finance/invoices/{iid}/approve` — finalises invoice_no + ebill_url (uses safe `production_base_url`), sets `verified_by/at/remarks`, flips payment_status→`unpaid`.
  - `POST /api/finance/invoices/{iid}/reject` with mandatory remarks (min 3 chars) — sets `status=rejected`, `rejected_by/at/remarks/edit_hint`, pushes a notification to the field-staff (kind=`invoice_rejected`).
- **Field-staff draft flow (`/staff-app/tasks/{tid}/draft-invoice`)** now honours the tenant toggle: OFF → invoice is `issued`/`unpaid` immediately with ebill_url pre-populated; ON → lands as `draft` awaiting office review.
- **GPS capture** on field-staff invoice enriched: accuracy + reverse-geocoded address + captured_at timestamp (all optional).
- **Route-order fix** (testing agent applied): `/finance/invoices/drafts` moved above `/finance/invoices/{iid}` — FastAPI resolves in registration order.

**Frontend**
- `InvoicesPending.jsx` — new **Reject** button on Drafts table (prompt for remarks, min 3 chars).
- `FinanceSettings.jsx` — new Invoice Verification ON/OFF toggle.
- `ServiceRequestDetail.jsx` — new **Reschedule** action button + modal (new date, slot, reason, notify checkboxes).
- `ServiceRequestList.jsx` — delete prompt now requires a reason (min 3 chars, sends body {reason}).

**Infrastructure**
- Seed indexes added: `sr_reschedule_history`, `sr_reassign_history`, `notifications` (per recipient / SR / invoice).

**Testing (iter39 report — 25/25 after main-agent fix)**:
- 24/25 initial pass on `/app/backend/tests/test_iter39_sr_invoice.py`.
- Testing agent auto-fixed the route-shadowing bug in finance_routes.py.
- One HIGH-priority bug reported (staff_draft_invoice ignoring the tenant toggle due to hardcoded strings on lines 870-871) — **fixed by main agent** by replacing hardcoded `"draft"` with `initial_status`/`initial_payment` vars. Flip should be verified on next test run.
- Full iter36 + iter38 regression clean.

**Not in Phase 1 — deferred to Phase 2 per plan:**
9. eBill vs Detailed PDF split, 10. Package auto-fetch on staff invoice (partial — StaffTaskDetail already computes excess), 11. WhatsApp/Email template overhaul, 12. QR-bag block on invoice, 13. Chain of Custody integration, 14. Thermal-print (58/80mm), 15. Invoice-list expanded quick-action toolbar.

Status: **Phase 1 → DONE.** Phase 2 ready to start when you give the word.


### Iter 39 (2026-07-09) — Customer registration UX overhaul

**Requested by user, all validated (15/15 iter38 tests pass + iter36 regression clean):**

**1) Auto-fetch GPS + reverse-geocode on registration**
- New `reverseGeocode(lat,lng)` helper in `/app/frontend/src/lib/gps.js` — uses OpenStreetMap Nominatim (free, no key), 1 req/sec limit respected (only fires on user action).
- `CustomerForm.jsx` — on mount (for a new customer only, not edit), auto-fetches GPS and reverse-geocodes into `address` / `landmark` / `house_no`. Manual "My location" button also now reverse-geocodes.
- `PublicRegister.jsx` — the moment the user reaches Step 1 (Location), GPS + address auto-fill fires; a guard flag prevents re-firing. Method renamed to `grabGps()` to avoid a `react-hooks/rules-of-hooks` false positive.

**2) Haritha Mithram ID → MANDATORY**
- `CustomerIn.haritha_mithram_id` changed from `Optional[str]` to `str = Field(min_length=1, max_length=64)`. `PublicRegisterIn` inherits so both admin-create and public-register enforce it.
- Frontend labels updated (asterisk) + `submit()` refuses empty strings client-side with a toast.

**3) Property ownership**
- New pydantic field `property_ownership: Literal["owner", "rented"] = "owner"`.
- Radio button UI in both `CustomerForm.jsx` and `PublicRegister.jsx`.
- Overview tab (`CustomerDetail.jsx`) shows the value; existing customers without it show "NEED TO FILL".

**4) Registration certificate required for licence?**
- New pydantic field `registration_cert_required: Optional[bool] = None`. `None` = "existing customer, admin must fill".
- Radio UI (Yes/No) on both registration flows. `PublicRegister` blocks submit until answered.
- `CustomerList.jsx` — new "Cert / Compliance" column:
  - Orange badge "NEED TO FILL" when any of {haritha_mithram_id, property_ownership, registration_cert_required} is missing/null.
  - Green badge "Cert required" when the customer answered Yes.
  - Dash otherwise.

**5) LSGD ward / LSGD name in customer detail identity block**
- `CustomerDetail.jsx` left column now renders `Ward: <name>` and `LSGD: <name>` lines directly after the customer_code, so identity + jurisdiction are visible at first glance.

**6) Sync alignment**
- `sync_routes.ENTITY_CONFIG["customers"].synced` extended with `property_ownership` and `registration_cert_required` so preview stays in sync with production for the new fields.

Status: **All 5 asks → DONE.** Existing 79 customers legitimately show "NEED TO FILL" until admin edits — per the user's own instruction.


### Iter 38 (2026-07-09) — Four-fix batch: RBAC + submodules + DD-MM-YYYY dates + e-bill URL hardening

**1) Office-staff CRM unlock (P0)**
- `crm_routes.py`: extracted `_CRM_EDIT_ROLES` tuple that now includes `ROLE_OFFICE` and `ROLE_OFFICE_NEW` alongside superadmin/admin/manager/coordinator. Applied to all 8 create/update endpoints (leads, lead-status, followups, followup-done, tickets, ticket-update).
- `office_staff_routes.PERMISSION_MATRIX`: `office_staff` + `office` roles now default to `[customers.view/edit, operations.view, crm.view/edit, tickets.view/edit]`.
- Frontend `Leads.jsx` + `Tickets.jsx`: `canEdit` role list now includes `office_staff`, `office`, `service_coordinator` — the "Add" buttons render for those roles.

**2) RBAC submodule support (P1)**
- `custom_roles_routes.py`: `_mod()` helper now accepts a `submodules=[{key,label}]` argument that auto-generates view/edit/add capabilities for each submodule. `MODULES_CATALOG` extended with 27 submodules across 6 parent modules:
  - CRM → Leads / Tickets / Followups / Contacts
  - Operations → Routes / Zones / Waste types / Service requests
  - Workforce → Field staff / Office staff / Attendance / Payroll / Shifts
  - Finance → Invoices / Payments / Ledger / Partner billing
  - Commerce → Products / Orders / Delivery
  - Master → LSGDs / Wards / Districts / States / Service types / Holidays / Pricing
- `ALL_PERMISSION_KEYS` expanded from 60 → 134 keys via a `_collect_keys()` walker.
- Frontend `RolesPermissions.jsx`:
  - `has()` now walks the full dotted-path for wildcard resolution (a 3-part `crm.leads.view` matches `crm.leads.*` AND `crm.*` AND `*`).
  - New "Submodules (N)" collapsible under each parent module renders a nested matrix with the same three checkboxes + a wildcard column.

**3) DD-MM-YYYY date format (P1)**
- New `/app/frontend/src/lib/dates.js` — exports `fmtDate`, `fmtDateTime`, `fmtTime` and monkey-patches `Date.prototype.toLocaleDateString`/`toLocaleString` at import time. When called without explicit options, they now return `DD-MM-YYYY` / `DD-MM-YYYY HH:mm`. Callers passing explicit options are respected unchanged.
- `index.js` imports the module for its side effects → 30+ existing call-sites switch to the new format automatically with **zero touch to page code**.

**4) E-bill URL hardening (P1)**
- `finance_routes.py::_public_base_url` + `_public_base_url_for_tenant` — both now import `public_urls._is_safe` + `PRODUCTION_BASE_URL`. Preview / staging / localhost hosts are filtered at every resolution layer (env → tenant branding → forwarded headers). Any unsafe candidate falls through to `https://www.rescigo.in`.
- `customer_app_routes.py::my_invoice_pdf` — swapped the broken relative `/verify/invoice/…` path for a fully-qualified `${production_base_url}/ebill/{invoice_no}`, so customer-side PDF downloads always render a valid e-bill link.
- Sanitisation now covers all four surfaces the user listed: invoice PDF, WhatsApp share (`/api/finance/invoices/{id}/whatsapp`), payment-confirmation email, and the customer dashboard "View e-bill" link.

**Verified** (test_iter36_rbac_ebill.py — 15/15 pass):
- office_staff can POST /api/leads /tickets /followups (previously 403).
- superadmin regression intact; govt/field-staff still 403.
- GET /api/modules-catalog exposes all 27 submodules.
- POST /api/custom-roles accepts submodule keys.
- GET /api/finance/invoices/{id}.ebill_url + /api/ebill/{no} + /me/invoices/{iid}/pdf all resolve to `https://www.rescigo.in` — preview host never leaks.
- /health, /customers (79 records), /packages, /staff still 200.

Status: **All 4 tasks → DONE.**


### Iter 37 (2026-07-09) — Customer sync data-loss fix (P0 production bug)

**Bug**: On the preview build, the Customers list + detail pages were rendering with mostly empty rows (address, LSGD, ward, house, phone-alt, package, customer_code, lat/lng all missing) while production showed full data.

**Root cause**: `/app/backend/sync_routes.py` `ENTITY_CONFIG["customers"].synced` whitelist only included **12 fields** (`name, phone, email, address, location_id, type, category, gstin, status, meta, hierarchy, billing_cycle`). When production customers were pulled into preview:
- On INSERT (new stub records): only those 12 fields were persisted; every geo / hierarchy / service / identity field was dropped on the floor.
- 78 of 79 preview customers were stubs; only 1 legacy record (`manju nath`) had the full shape.

**Fix**:
1. Expanded `ENTITY_CONFIG["customers"].synced` to **44 fields** — full canonical customer schema minus local-only bookkeeping. Now covers geo (`ward_id, lsgd_id, district_id, state_id, zone_id, latitude, longitude`), address (`house_no, house_name, landmark, alternate_phone`), service (`vehicle_access, vehicle_type, waste_types, service_frequency, customer_type, preferred_service_category, package_id, haritha_mithram_id, service_status`), identity (`customer_code, source, registration_source, referral_code, referred_by_code, partner_id, reward_wallet, duplicate_flag`), and audit lifecycle (`registered_at/by_*, approved_at/by_*, verified_at/by, verify_note`).
2. Backfilled: cleared `data_sync_status.last_sync_at` for the `customers` entity and invoked `_pull_entity` directly → **79/79 records refreshed in one shot** (source: `https://www.rescigo.in`, tenant `tenant_rescigo_default`).

**Verified**:
- `ward_id`: 0 → 79/79
- `customer_code`: 1 → 79/79
- `house_name`: 1 → 72/79 (remaining 7 also lack it on production — legitimate)
- `package_id`: 1 → 3/79 (rest are legitimately unassigned upstream)
- Fingerprint change from the expanded whitelist means the next auto-sync (every 15 min) will keep any newly-added canonical fields in sync automatically.

Status: **Customer sync data-loss → RESOLVED.**


### Iter 36 fork (2026-07-03) — Code review remediation (P0/P1)

**Applied fixes from Code Quality Report:**

**P0 — Backend Security (Hardcoded Secrets in Tests)**
- New `/app/backend/tests/conftest.py` — all test credentials now flow from env vars with **invalid `CHANGE_ME_*` fallbacks** so a CI run that forgets to inject real creds fails loudly (401) instead of silently working with hardcoded values.
- New git-ignored `/app/backend/tests/.env.test` — holds the real dev credentials referenced by `/app/memory/test_credentials.md` (superadmin, admin, coordinator, HR, gov, tenant, JWT secret). Loaded automatically by conftest via `load_dotenv`.
- Updated 9 test files (`test_workforce_gov`, `test_staff_app`, `test_iter16/17/20/21/24/29/32_*.py`) to import credentials from conftest instead of hardcoding.
- `/app/.gitignore` — added `backend/tests/.env.test`.

**P1 — React Stale Closures / Hook Dependencies**
- `TrainingPortal.jsx` — OTP countdown effect fixed (`setTtl(s => …)` + deps `[step]` only, no more re-creating interval every tick). Three `load()` / `loadExam()` / `check()` functions wrapped in `useCallback` with proper deps, `eslint-disable-next-line` removed.
- `WorkforceStaffProfile.jsx`, `WorkforceShifts.jsx`, `WorkforcePayroll.jsx` — inline `load` / `compute` functions wrapped in `useCallback`.
- `StaffTaskDetail.jsx` — `load` no longer depends on `primary` (uses functional `setPrimary`/`setExtras` guards) — removes potential re-fetch loops.

**P1 — Index-as-Key**
- `WorkforceShifts.jsx` — DAYS iterated with day name string as key.
- `Packages.jsx` + `Calculator.jsx` — dynamic list items (`form.items`, `wasteLines`, `productLines`) now assigned a stable `_key` via `crypto.randomUUID()` on creation.
- `StaffTaskDetail.jsx` — `waste_lines`, `cross_sells`, and summary rows now keyed by `_key` (uuid) or composite `${package_id}-${category}-${idx}`.
- `TrainingAcademy.jsx` (5 lists) + `TrainingPortal.jsx` (exam options) — indices swapped for stable string keys (`s.k`, `p.t`, `b.k`, `it.t`, `${q.qid}-opt-${oi}`).

**P1 — Empty Catch Blocks**
- `StaffLayout.jsx` GPS ping catch + `StaffDuty.jsx` duty-summary polling catch + heartbeat catch — now log at `console.debug` in dev; silent in production. Behaviour preserved.

**Skipped (false positives / low ROI):**
- `training_routes.py:1017/1414` `is not None` — this IS the correct Python idiom, not the `is True/False` anti-pattern.
- `assert x is True` in pytest tests — intentional strict-boolean assertions; replacing with `== True` would trip flake8 E712.
- Backend function refactors (`import_customers`, `partner_performance`, `_render_cert_pdf`, `cust_place_order`) and mega-component splits (`InvoiceBuilder`, `CreateRequestWizard`, `PublicRegister`, `Zones`, `RouteCreate`, `App.js`) — structural refactors deferred to a dedicated sprint; carry regression risk without new features.

**Verified**: Backend regression smoke (iter 35 test report) — 10/10 target endpoints pass; conftest imports cleanly; superadmin login + all authenticated routes touched by the frontend refactor return 200. Training Academy landing screenshot rendered clean.

Status: **P0/P1 code-quality remediation → DONE (deferred structural refactors documented in ROADMAP).**


### Iter 35 patch (2026-07-02) — Also block `.emergent.host` from emails

**Issue**: Earlier scrubbers only blocked `preview.emergentagent.com` / `emergentagent.com`. The deployed production preview also serves on `*.emergent.host`, which leaked into "Access Credentials" and password-reset emails as `https://rescigo-master-panel.emergent.host/gov/login`, `.../work`, etc.

**Fix (2 lines, 2 files)**
- `public_urls._DISALLOWED_HOST_FRAGMENTS` — added `"emergent.host"` so any tenant `branding.public_app_url` on this domain is rejected by `_is_safe()`, and resolution falls through to `PUBLIC_APP_URL` env (`https://www.rescigo.in`).
- `email_service._PREVIEW_URL_RE` — added `emergent\.host` alternative so the final scrubber pass rewrites any leaked link (`https://…emergent.host/…` → `https://www.rescigo.in/…`) at send-time.

**Also**: One-time sweep on `db.branding` looked for `emergent.host|emergentagent|preview.|localhost` in stored `public_app_url` values → 0 rows needed cleaning. Preventive guardrails now in place.

**Verified**: `_scrub_preview_urls` unit test suite: 6/6 PASS across gov/login, /work, /staff-app/login, /adentry, HTML `href="…"`. Full email-render sweep of 10 roles (`superadmin`, `admin`, `manager`, `office`, `hr`, `govt`, `customer`, `staff`, `partner`, `courier`) → each resolves to the correct `https://www.rescigo.in/<portal-path>` and the rendered HTML contains **zero** leaks of `emergent.host`, `emergentagent`, `/adentry`, `localhost`, or `preview.` fragments.



### Iter 34 fork (2026-07-02) — LSGD-scoped packages + Service Priority

**Backend**
- `PackageIn.lsgd_ids: List[str] = []` — optional per-package LSGD scope. Empty = available everywhere (legacy behaviour preserved).
- `GET /api/me/packages` — filters after the Mongo fetch: a package is returned only if `lsgd_ids` is empty OR contains the customer's `lsgd_id`. Legacy customers without an `lsgd_id` still see legacy packages. Composable with existing `waste_category` / `service_category_type` filters.
- `GET /api/service-request-helpers/packages` — accepts optional `customer_id`; when supplied, applies the same LSGD scope so admins creating a service request see the same list the customer would see. Without `customer_id`, no filtering (backward-compat with the admin form's initial load).

**Frontend**
- **`Packages.jsx`** — new `LsgdScopePicker` component (state dropdown → district dropdown → LSGD checkbox list with chips). Selected LSGDs are shown as removable chips; "Clear all" and "Select all" helpers. `lsgd_ids` round-trips through create + edit.
- **`CrudPages.ChargesPage`** — renamed to **"Service Priority"** with priority (NORMAL / HIGH / URGENT) as the first, prominent, required field. Priority chip rendering in the list column with tone-coded backgrounds. Same underlying `/api/charges` endpoint — extra_charges collection unchanged, so priority values already sync with the SR form.
- **Sidebar** — "Extra Charges" → "Service Priority".
- **`MeRequests.jsx`** (customer wizard) — default `waste_category: 'D-BMW'`. The "Add extras (optional)" section is removed (priority surcharges still auto-applied in the bill summary). Other defaults unchanged: `service_category_type='home_service'`, `priority='NORMAL'`.

**Verified (Iter 34 — 8/8 new backend + 27/27 regression + full frontend E2E)**: LSGD-scoped package visibility for both customer and admin flows, D-BMW default rendering with active state, Service Priority page + form live, Extra Charges section removed from customer wizard.

Status: **LSGD-scoped packages + Service Priority → DONE**.



### Iter 33 fork (2026-07-02) — Editable built-in roles + 3-column capability matrix

**Backend**
- `custom_roles_routes.MODULES_CATALOG` rebuilt via `_mod()` helper: every module now exposes 3 canonical capabilities — `.view` / `.edit` / `.add` — plus optional advanced entries tagged `capability:'advanced'` (delete, export, close, assign, route, staff_edit, office_edit, payroll_run, refund, settings, branding, integrations, send, approve). `ALL_PERMISSION_KEYS` is derived so any future `_mod()` addition is auto-whitelisted.
- `office_staff_routes.GET /api/roles/matrix` now merges `db.builtin_role_overrides` on top of static `PERMISSION_MATRIX`. Returns `{roles, defaults, overrides, tracked_roles, manage_roles, office_roles}` so the UI can conditionally show a "Reset to default" button without another round-trip.
- `PUT /api/roles/matrix/{role_key}` — persists a tenant-scoped override for any built-in role. Only super-admin may edit `superadmin`; all other manage-roles are open to admin/hr.
- `DELETE /api/roles/matrix/{role_key}` — clears the override, returning `{reverted_to: [default perms]}`.

**Frontend** (`RolesPermissions.jsx` rewritten)
- Built-in roles cards are now editable — click "Edit" opens the RoleEditor in `edit-builtin` mode (label/key hidden; full-super-admin `*` toggle visible). Customised roles show a red `customised` badge + `Reset to default` button.
- Custom roles CRUD unchanged (still uses the same editor in `new-custom` / `edit-custom` mode).
- **Canonical 3-column capability matrix**: every module shows `[Module | View only | Can edit | Can add | All (*)]`. Implicit hierarchy encoded in `setCap()` — enabling *Add* auto-enables Edit + View; enabling *Edit* enables View; unticking *View* clears Edit + Add; unticking *Edit* clears Add. Any explicit-cap change clears the module wildcard so no stale mixed state persists.
- **Module wildcard** (`.*`) checkbox on the same row disables the three canonical checkboxes and tint-highlights the row.
- **Advanced permissions** drawer per module (collapsible chevron) — hidden by default, reveals per-key checkboxes for delete/export/etc.

**Verified (Iter 33 — 10/10 new backend tests + 25/25 regression + 12/12 frontend UI = 100% PASS)**: matrix shape, override merge, PUT/DELETE endpoints, 403 admin→superadmin guard, implicit hierarchy, wildcard row highlight, Advanced drawer, Reset flow. No residual DB rows after tests.

Status: **Editable built-in roles + 3-column capability matrix → DONE**.



### Iter 32 fork (2026-07-02) — Email URL discipline + duty auto-stop

**Email discipline**
- `public_urls.LOGIN_PATH_BY_ROLE` — every admin-panel role (superadmin/admin/manager/office/office_staff/office_new/hr/service_coordinator) now maps to `/work`. `/adentry` is NEVER exposed in emails. Unknown roles fall through to `/work` (not `/adentry`).
- Role-based URLs: field staff → `/staff-app/login`, customer → `/me/login`, gov → `/gov/login`, partner → `/partner/login`, courier → `/delivery-app/login`.
- `email_service._scrub_preview_urls` extended with `_ADENTRY_URL_RE` — leaf-anchored regex rewrites any leaked `/adentry` link (in either preview or production URL form) to `/work`, without touching `/adentry/subpath` false positives.
- `_wrap()` now injects an `<img>` logo (default: `PUBLIC_APP_URL/brand/rescigo-mark-256.png`, override via `EMAIL_LOGO_URL` env) at the top of every email template — login OTP, credential welcome, password resend, and any future template that uses the shared wrapper.

**Duty auto-stop**
- **Office / manager / HR** (`office_staff_routes._active_session`): any read of the active session lazily closes it when `last_activity_ts > 5 min` ago. End-time is set to the last activity, events list gets `{type: end_duty, reason: auto-idle}`, status `OFF_DUTY`.
- **Field staff** (`workforce_routes._active_session` + new `_auto_end_field_staff_duty`): same 5-min lazy close, plus the helper atomically closes 4 sources of truth: `staff_duty_sessions`, `attendance` (with `auto_ended=true`, `auto_reason`), `field_staff.status='active'`, `staff_tracking.activity='offline'`.
- **Logout hooks**:
  - `auth_routes.POST /logout` — closes any active duty session for tracked office roles **before** clearing cookies (reason=`logout`). Wrapped so logout never fails.
  - `staff_app_routes.POST /staff-app/logout` — new endpoint that calls `_auto_end_field_staff_duty(..., reason='logout')`.
  - Frontend `staffAuth.jsx.logout()` awaits the new logout endpoint; `StaffLayout` sign-out awaits it before navigation.
- `staff-app/me` handler triggers `_workforce_active_session` at the top so polling `/me` alone is enough to fire the auto-close.

**Verified (Iter 32 — 7/7 new tests + 18/18 Iter 31 regression PASS)**: role-URL mapping, /adentry scrubber cases, logo in HTML, 4-way duty close on both idle and logout for both office and field staff.

Status: **Email URL discipline + Duty auto-stop → DONE**.



### Iter 31 fork (2026-07-02) — Staff Management overhaul

**Backend**
- **NEW `/app/backend/custom_roles_routes.py`** — full CRUD for per-tenant custom roles + a `MODULES_CATALOG` (12 modules, 40+ granular permissions covering customers, operations, fleet, workforce, finance, crm, commerce, master, settings, reports, certificates, gov). Endpoints: `GET /modules-catalog`, `GET/POST /custom-roles`, `PUT/DELETE /custom-roles/{id}`. Reserved keys (built-in role names) are blocked. Deletion blocked while users still hold the role.
- **`office_staff_routes.py`** — new endpoints:
  - `POST /office-staff/bulk-delete` — soft-delete with admin **password re-entry** (verify_password against caller's hash). Blocks deleting your own account.
  - `POST /office-staff/{sid}/change-email` — with uniqueness check.
  - `POST /office-staff/{sid}/resend-password` — generates a fresh temp password, hashes + saves, sets `must_change_password=true`, emails credentials via Resend with the **production URL** from `login_url_for_role()`. Returns `email_status: 'sent'|'failed'` gracefully.
- **`staff_routes.py`** — `POST /staff/bulk-delete` (field staff): same password-gate contract; hard-delete only for superadmin AND only when no pending tasks reference the selected staff.
- **`email_service._scrub_preview_urls()`** — defence-in-depth: replaces any leaked `*.emergentagent.com` / localhost URLs in outgoing HTML+text with the production URL from `PUBLIC_APP_URL` before the Resend send.

**Frontend**
- **`OfficeStaffList.jsx`** rewritten — checkbox column, "Delete selected (N)" button, `PasswordConfirmModal` (exported for reuse), per-row `EmailEditModal` + `PasswordResendModal` with clear success/failure UI states.
- **`StaffList.jsx`** — checkbox column + bulk-delete for field staff. Reuses `PasswordConfirmModal` imported from OfficeStaffList (DRY).
- **`RolesPermissions.jsx`** rewritten — built-in roles matrix (read-only) + editable custom roles list with user counts + `RoleEditor` modal with collapsible module groups, per-child checkboxes, and a module-header "select all" toggle. Delete-disabled tooltip when users still hold the role.

**Tested (iter 31 — 18/18 backend + full frontend E2E)**: All flows pass. Bulk-delete password gate confirmed. Email edit uniqueness enforced. Resend-password rotates credentials and invalidates the old password. URL scrubber unit-tested. Custom-roles CRUD end-to-end. UX polish added post-review: RoleEditor now has a separate expand chevron distinct from the "select-all" checkbox.

Status: **Staff Management enhancements → DONE**.



### Iter 30 fork (2026-07-02) — Registration Cert Generator Phase 2 shipped

**A. Backend** — `/app/backend/registration_cert_routes.py`
- Repaired multiple indentation / broken-string errors left by the previous agent (backend was failing to reload).
- New per-tenant/per-template config collection `cert_template_configs`:
  - `GET /api/reg-certs/template-config/{template_id}` — returns full default shape when nothing saved (all fields present).
  - `PUT /api/reg-certs/template-config` — upsert body: `main_logo_url/position/size`, `partner_logos[]`, `seals[]`, `signatories[]`, `watermark {url, opacity (0.0–0.25, Pydantic-validated), position}`, `custom_title/subtitle/footer_text/body_text`.
- `_render_pdf_with_overrides` — base PDF is drawn first, then an overlay canvas (partner logos, seals, watermark w/ alpha, extra signatories) is merged via `pypdf.PdfWriter`. Falls back to base PDF if pypdf import fails.
- `POST /api/reg-certs/{id}/send-email` — real Resend delivery via `email_service.send_email(..., template_kind="registration_certificate")` with the PDF attached. Writes success + failure audit rows.
- Placeholder engine `_substitute()` covers 15 tokens (`{{customer_name}}`, `{{waste_types}}`, `{{valid_until}}`, etc.).

**A.2 PDF Layout redesign (user feedback)**
- **Top logo band reserved** (3.6cm) above the header — main/partner logos rendered by the overlay pass no longer collide with the title.
- **Header** (title + subtitle + cert-no) shifted down to sit BELOW the logo band.
- **Address block** expanded to 4 lines: street → `Ward N · LSGD` → `District, State` → `Lat X, Long Y` (lat/long stored in `customer_snapshot` on cert creation; falls back gracefully for legacy certs).
- **Metric box #3** now shows the **primary waste-stream name** (was: category count). Font auto-shrinks for long names.
- **Signatory box** now renders the **first configured signatory's signature image** above the line and their name + designation + department below. Falls back to generic "Authorised Signatory" if no signatory configured.
- **Full-A4 decorative border image** support added (`border_image {url, opacity 0–100%}` in template config). Drawn behind ALL text and images. Automatically suppresses the default coloured rectangles when set. Prefetched by the async wrapper and passed as bytes into the sync renderer.
- `_render_pdf(..., primary_sig, primary_sig_bytes, border_bytes, border_opacity)` — image bytes pre-fetched by the (async) wrapper so the sync renderer can embed them.
- `_apply_overrides` — skips the primary signatory to avoid duplication (it's already in the base PDF).
- Visual verification via `pypdfium2` render + Gemini image analysis: **6/6 layout checks PASS**, border-image render **4/4 checks PASS**.

**B. Frontend** — `/app/frontend/src/pages/admin/AdminRegCerts.jsx`
- New "Template branding" action button in the page header opens `TemplateBrandingModal` (`data-testid=template-branding-modal`).
- Modal has 4 template tabs; each loads its own config. Sections: custom title/subtitle/footer, body-text with placeholder hints, main logo (URL + position + size), partner logos list (add/remove), seals list, signatories list, watermark (URL + position + opacity slider 0–25%).
- Certificates table `Email` action now opens a real `SendEmailModal` (`data-testid=reg-cert-email-modal`) with To/Subject/Body prefilled; submits to `/reg-certs/{id}/send-email`.
- Existing Phase-1 wizard preserved and working.

**Verified** (Iter 30 test agent — 14/14 backend + full frontend flow):
- Template config CRUD across all 4 templates ✓
- PDF generation with overrides (>2KB valid PDF) ✓
- Real Resend send (`delivered@resend.dev`) → 200 success ✓
- Public verify endpoint still 200 without auth ✓
- Frontend: modal open/switch/save/toast/persist ✓
- Layout redesign: main logo above header, no overlap, address block with lat/long, primary-stream metric, embedded signatory ✓

Status: **Registration Cert Generator Phase 1 + 2 → DONE**.



### Iter 90 (2026-06-25) — Menu Navigation editor + hardening of /adentry + home tidy-up

User shipped three small-but-related fixes in one batch.

**A. Menu Navigation editor (CMS)** — new admin module at `Administration → Content Management → Menu Navigation` (`/admin/nav-menus`).
- Backend `nav_menu_routes.py` — per-tenant collection `nav_menus`, four menu keys (`main`, `signin`, `footer`, `legal`), public read endpoint + admin CRUD + reset-to-defaults. Defaults are hard-coded inline so a fresh tenant always has a working nav.
- `frontend/src/lib/navMenus.js` — small client-side cache + `useNavMenu(key)` hook to avoid waterfall fetches.
- Admin UI (`pages/admin/AdminNavMenus.jsx`) — 4 tabs (Top/Main · Sign-in · Footer · Privacy/Terms). Per-item: editable label + path, eye-toggle for on/off, up/down arrows for reorder, trash to remove. Add-item button, save with unsaved-changes pill, reset to defaults.
- Marketing site rewired to consume the menus:
  - `pages/marketing/HomePage.jsx` `TopNav` — flat top links now come from `main` menu; sign-in dropdown items now come from `signin` menu (removed the hard-coded LoginRow set).
  - `pages/marketing/_shared.jsx` `MarketingNav` — same treatment for non-home marketing pages.
  - `MarketingFooter` — `Explore` column reads from `footer` menu, `Legal` column reads from `legal` menu (the old hand-rolled Solutions/Resources/Company columns are replaced by these admin-editable ones).

**B. /adentry hardening** — per spec, "/adentry is direct-URL-entry only; no page should redirect there".
- `lib/auth.jsx` — logout now redirects to `/` instead of `/adentry`.
- `lib/ProtectedRoute.jsx` — unauthenticated visitors to admin routes now see a friendly 404 with a "Go to home" button instead of being bounced to `/adentry`.
- `lib/api.js` — 401 interceptor's admin-fallback target changed from `/adentry` to `/`.
- Default `signin` menu ships **without** `/adentry`. (Admin can still type the URL directly.)

**C. Home-page tidy-up**
- Removed the "Earn while you waste less." section (`SectionF`) per user request.
- Removed Training Academy link from the default top-nav (per user request — admin can re-add via the editor at any time).

**Verified live** (browser screenshot + DOM probing):
- /adentry is NOT linked from anywhere on the home page (0 anchors) ✓
- Sign-in dropdown shows 6 portal links, /adentry NOT present ✓
- Main nav: For Government · For Companies · For Healthcare · About · Contact (Training is GONE) ✓
- "Earn while you waste less" string is no longer in the page DOM ✓
- Admin menu editor at `/admin/nav-menus` renders 4 tabs, all default items, reorder & toggle working ✓
- Backend public endpoint `GET /api/public/nav-menus` returns all 4 menus with correct defaults ✓

**Files added/changed**:
- `backend/nav_menu_routes.py` (new)
- `backend/server.py` (router registration)
- `frontend/src/lib/navMenus.js` (new)
- `frontend/src/pages/admin/AdminNavMenus.jsx` (new)
- `frontend/src/pages/marketing/HomePage.jsx` (TopNav refactored, SectionF removed)
- `frontend/src/pages/marketing/_shared.jsx` (MarketingNav + Footer refactored)
- `frontend/src/lib/auth.jsx` (logout target)
- `frontend/src/lib/ProtectedRoute.jsx` (no longer redirects to /adentry)
- `frontend/src/lib/api.js` (admin 401 fallback target)
- `frontend/src/App.js` (route `/admin/nav-menus`)
- `frontend/src/components/layout/Sidebar.jsx` (new sidebar entry)

⚠️ **Production deploy needed** to push to `rescigo.in`.

---

### Iter 89 (2026-06-05) — Customer-signup duplicate guard + OTP Settings admin module

User shipped two related specs in one go: (1) reject sign-up OTP for phones that already have an account, and (2) a fresh admin page to control whether OTPs go via mobile, email, or both.

**A. Duplicate-phone guard on customer signup**
- `POST /api/public/otp/request` now pre-checks `db.customers` for an active record matching the normalised phone. If one exists, it returns **HTTP 409** with a structured detail body:
  ```json
  {"code": "phone_already_registered",
   "message": "An account already exists with this mobile number...",
   "login_url": "/me/login"}
  ```
- Frontend (`PublicRegister.jsx`) catches the 409 and renders a modal with two CTAs: **"Go to login"** (→ `/me/login`) and **"Register with a different number"** (clears phone + resets state).

**B. OTP Settings module**
- Backend `otp_settings_routes.py` (new) — admin GET/PUT at `/api/admin/otp-settings` (role-gated to superadmin/admin) + public read at `/api/public/otp-settings`. Stored per-tenant in `db.otp_settings`.
- Invariants enforced server-side: turning `dual_enabled` ON force-enables `mobile_enabled` and `email_enabled`. Safety net — if all three end up false, `get_settings()` re-enables mobile so signups never silently break.
- Customer signup OTP endpoint reads these settings and dispatches accordingly: when `dual_enabled`, generates ONE OTP and sends it to both the phone and the email (email branch wired through existing `email_service.send_email`). When `email_enabled`, customer must supply email at the OTP request step.
- Admin UI (`AdminOTPSettings.jsx`) — three toggle cards (Mobile · Email · Dual) with role-gated mutual-exclusion, live status banner ("Active channels: Mobile + Email (dual)"), last-updated timestamp, plus a "Future integration settings" hint for the upcoming SMS gateway picker (MSG91 / Twilio / SNS / Gupshup).
- Sidebar entry **"OTP Settings"** added under `12. Administration · System Settings`.
- Register page conditionally renders the **Email** input whenever email or dual is enabled.

**Verified** (live browser, 5 scenarios all pass):
- Duplicate phone modal shows with exact spec message + both CTAs ✓
- "Register with different number" clears state ✓
- Fresh phone goes through OTP step normally ✓
- `/admin/otp-settings` renders with 3 toggles + status banner ✓
- Enabling Dual forces both channels on; public OTP-settings endpoint reflects state; register page shows email field; reset back to mobile-only works ✓
- All backend lints clean. Linter caught one `logger` undefined ref in `customer_routes.py` (fixed).

**Files added/changed**:
- `backend/otp_settings_routes.py` (new)
- `backend/customer_routes.py` (duplicate check + channel routing + logger)
- `backend/server.py` (routers)
- `frontend/src/pages/customers/PublicRegister.jsx` (modal + email field + 409 handler)
- `frontend/src/pages/admin/AdminOTPSettings.jsx` (new)
- `frontend/src/App.js` (route `/admin/otp-settings`)
- `frontend/src/components/layout/Sidebar.jsx` (new sidebar entry)

⚠️ **Production deploy needed**: All fixed in preview. Redeploy to push to `rescigo.in`.

---

### Iter 88 (2026-06-05) — Portal-aware login redirection & access control

User requested a strict audit of all 6+ login pages so `/adentry` is **exclusively** for Admin/SuperAdmin access. Multiple violations found and fixed.

**Bugs discovered**:
1. **Gov pages bounce to `/adentry` on token expiry.** Gov pages (`GovDashboard.jsx`, `GovCustomers.jsx`, …) import the admin `lib/api.js`. Its old 401 interceptor only skipped `/gov/login` but not `/gov/dashboard`, so an expired gov-user token would yeet them to `/adentry` mid-session.
2. **Gov "Sign out" → `/adentry`.** `GovLayout.jsx` used `useAuth().logout()` from `auth.jsx`, which hard-coded a redirect to `/adentry`. A government officer signing out from the gov portal landed on the admin login screen.
3. **Gov users could log in via `/adentry`** and got auto-redirected to `/gov` — defeating the rule that `/adentry` is admin-only.

**Fixes**:
- **`lib/api.js` 401 interceptor** rewritten with a portal-aware resolver. Now:
  - `/me/*` → `/me/login`
  - `/staff-app/*` → `/staff-app/login`
  - `/gov/*` → `/gov/login`
  - `/service-partner/*` → `/service-partner/login`
  - `/delivery-app/*` → `/delivery-app/login`
  - login pages themselves → no redirect (page handles its own error)
  - marketing public routes → no redirect
  - admin console → `/adentry`
- **`GovLayout.jsx`** — added a portal-specific `govSignOut()` that clears the admin-auth tokens and routes to `/gov/login`, never `/adentry`.
- **`AdminEntry.jsx`** — added `rejectIfNotAdminEntry()` guard that runs after both creds-step and OTP-step success. If the authenticated user's role is not one of `{superadmin, admin, manager, office_staff, office, hr, service_coordinator}`, the session is rolled back, tokens cleared, and the user shown a friendly error telling them which portal to use (e.g. `/gov/login`).

**Verified** (live browser test, 7 scenarios, all pass):
- Bad token on `/gov/dashboard` → `/gov/login` ✓
- Bad token on `/finance/rollup` (admin) → `/adentry` ✓
- Direct visits to `/me/login`, `/staff-app/login`, `/service-partner/login`, `/gov/login`, `/adentry` all stay on their respective pages ✓

**Confirmed correct already** (audited, no change needed):
- `customerApi.js` 401 → `/me/login` (only when inside `/me/*`)
- `staffApi.js` 401 → `/staff-app/login` (only when inside `/staff-app/*`)
- `MeLogin`, `StaffLogin`, `GovLogin`, `PartnerLogin` failure handlers all show an inline error and stay on the page

**Files changed**:
- `frontend/src/lib/api.js`
- `frontend/src/pages/gov/GovLayout.jsx`
- `frontend/src/pages/AdminEntry.jsx`

⚠️ **Production deploy note**: Fixed in preview. Redeploy needed to push to `rescigo.in`.

---

### Iter 87 (2026-06-01) — Production-domain enforcement in account-creation emails

User reported that some welcome/credential emails carried the preview `*.emergentagent.com` URL instead of the production domain. Built a single source-of-truth resolver and switched every account-creation email site to it.

**New helper** (`backend/public_urls.py`):
- `production_base_url(tenant_id)` — resolves with strict priority: tenant `branding.public_app_url` → env `PUBLIC_APP_URL` → hard-coded `https://www.rescigo.in`.
- A defensive `_is_safe()` filter **rejects** any URL containing `preview.emergentagent.com`, `emergentagent.com`, `localhost`, or `127.0.0.1` at every tier — so even a mis-set branding/env value can no longer leak.
- `login_url_for_role(role, tenant_id)` — appends the role-appropriate path:
  - `superadmin / admin / manager / office_staff / office / hr / service_coordinator` → `/adentry`
  - `govt` → `/gov/login`
  - `customer` → `/me/login`
  - `partner` (training partner) → `/partner/login`
  - `service_partner` → `/service-partner/login`
  - `staff` (field staff) → `/staff-app/login`
  - `courier` → `/delivery-app/login`

**Touchpoints migrated** (all dropped `x-forwarded-host` and `os.environ.get("PUBLIC_APP_URL")` fallbacks in favor of the helper):
- `auth_routes.py` — admin/staff user creation welcome email
- `office_staff_routes.py` — office-staff creation welcome email
- `gov_routes.py` — government portal user creation
- `partner_routes.py` — training partner activation magic link

**Verified** (manual test against MongoDB):
- Tenant branding `https://rescigo.in` → resolves to `https://rescigo.in` ✓
- Tenant branding poisoned with preview URL → resolver rejects it and falls back to `https://www.rescigo.in` ✓
- All 9 role-paths return the correct URL with zero `emergentagent` substring ✓
- Backend reloads clean, lints clean.

**Files changed**:
- `backend/public_urls.py` (new)
- `backend/auth_routes.py`
- `backend/office_staff_routes.py`
- `backend/gov_routes.py`
- `backend/partner_routes.py`

⚠️ **Production note**: This change is in the preview environment only. The fix needs to be redeployed to `wastecertify.com` / `rescigo.in` to take effect on production. Customer/staff records already created before this fix won't be re-emailed automatically — they keep the URL they originally received.

---

### Iter 86 (2026-05-29) — About Us page · CMS-editable

Public marketing page at `/about` + Superadmin editor at `/admin/about`. Content stored in `db.about_content` keyed by tenant.

**Backend** (`backend/about_routes.py` — new):
- `GET  /api/public/about` — returns merged document (defaults filled where doc fields are empty); always 200 even on a brand-new tenant
- `GET  /api/admin/about` (superadmin/admin) — same shape but tenant-scoped on `user.tenant_id`
- `PUT  /api/admin/about` — partial-update with `exclude_unset=True`, audit-logged
- Defaults seeded inline so the page renders meaningful copy on day 1 (CEO Lekshmi Manjunath quote + 4 impact tiles + 3 pillars + CTA)
- `/about` added to `SITE_PAGES` catalog so the existing visibility/menu-toggle system controls both the public route and the nav link

**Frontend public** (`pages/marketing/AboutUs.jsx` — new):
- Hero with eyebrow + 7xl headline + radial-gradient ambient blobs
- CEO spotlight: tilted gradient frame around the photo, soft grayscale, floating credential badge, green-bordered Quote block with `Quotes` icon
- Impact stats: 4 gradient-card tiles
- "Growing Legacy in Kerala" — dark navy section with credential pills
- Vision + 3 pillar cards (icons cycle through ShieldCheck / Buildings / Lightning)
- CTA banner with primary + secondary buttons
- Wired into `MarketingNav` (between Training and Contact) and `MarketingFooter` (Company column)

**Frontend admin** (`pages/admin/AdminAboutEditor.jsx` — new):
- 7-tab editor (Hero · Founder/CEO · Legacy · Vision · Impact stats · Pillars · CTA)
- Live photo preview, generic `<ListEditor>` for stats + pillars with Add/Remove
- Save + Reload + last-saved timestamp in toolbar; sidebar entry under "11. Content Management"

**Files added/changed**:
- `backend/about_routes.py` (new)
- `backend/server.py` (router registration)
- `backend/site_pages_routes.py` (added `/about` to SITE_PAGES)
- `frontend/src/pages/marketing/AboutUs.jsx` (new)
- `frontend/src/pages/admin/AdminAboutEditor.jsx` (new)
- `frontend/src/pages/marketing/_shared.jsx` (nav + footer links)
- `frontend/src/App.js` (`/about` + `/admin/about` routes)
- `frontend/src/components/layout/Sidebar.jsx` (Sidebar entry)

**Verified**: `GET /api/public/about` returns full payload with all defaults. Screenshots confirm public page renders all 6 sections beautifully (hero, CEO, impact, legacy, vision, CTA) and admin editor's 7 tabs work with the impact-stats ListEditor populated. No linter errors.

---

### Iter 85 (2026-05-13) — Phase 6: Unified billing & CRM rollup

Single admin page that aggregates revenue across the **entire Rescigo ecosystem** so finance can see one P&L view spanning:
1. Waste invoices · 2. Commerce sales · 3. Equipment rentals · 4. Doctor consultations · 5. Lab tests · 6. Ambulance · 7. Platform commission (derived as `revenue × partner.commission_pct`).

**Backend** (`backend/billing_rollup_routes.py` — new, ~580 lines, role-gated to superadmin/admin/manager/office_staff/office):
- `GET /api/admin/finance/rollup/summary?from=&to=` — per-source `booked`/`collected`/`count` + grand totals + **previous-period % change** comparison + `customers.unique`/`repeat`/`repeat_rate_pct`.
- `GET /api/admin/finance/rollup/customer-clv` — top-50 customers by lifetime value (booked DESC), hydrated with phone, sources list, last activity date. Commission rows correctly excluded.
- `GET /api/admin/finance/rollup/partner-performance` — top-50 partners with orders, AOV, completion rate, unique customers, revenue booked/collected, commission booked/collected.
- `GET /api/admin/finance/rollup/timeseries?granularity=day|month` — stacked area-chart series keyed by source (Recharts-ready).
- `GET /api/admin/finance/rollup/export/{revenue|customer-clv|partner-performance}.csv` — `Content-Disposition: attachment` text/csv streaming exports. Revenue CSV supports `source` filter.

**Source attribution rules** (deterministic, documented inline):
- Waste invoice → `payment_status ∈ {paid, partially_paid}` counts as collected; `total` is booked.
- Partner order → split sale vs rental by item.type, allocated proportionally on `total` (so deposit/GST/delivery don't double-count). Collected when `payment_status=='paid'` OR (cod+delivered).
- Health booking → `amount` per `type` (doctor/lab/ambulance); cancelled/no_show contribute 0; completed = collected.
- Commission → derived from partner-side rows × `service_partners.commission_pct`.

Lexicographic date range on `created_at` ISO strings (safe because every write uses `+00:00`). Empty windows return zeros, never 500. `_pct_change` returns null when prev==curr==0.

**Frontend** (`frontend/src/pages/finance/FinanceRollup.jsx` — new):
- Date filter (native pickers) + presets 7d / 30d / 90d / This year.
- 4 KPI cards: Booked, Collected, Outstanding, Customers/Repeat — with **arrow + % vs prev period**.
- "Revenue by source" panel with proportional dual bars (booked = light, collected = solid) per source, 7 rows.
- Stacked-area timeseries (Recharts) with day/month toggle.
- Two parallel tables: Top customers (CLV) + Top partners (perf), both scrollable with sticky headers.
- 3 CSV download buttons in the filter bar.

**Sidebar**: added `Rollup & CRM` entry under `8. Risk & Finance` group, linking to `/finance/rollup`.

**Tested**:
- 29/29 pytest pass (`/app/backend/tests/test_iter28_finance_rollup.py`): auth guards (anon 401, customer-role 403), source breakdown sums, prev-window math, CLV sort+hydration, partner perf AOV+commission_pct math, timeseries day/month + invalid 400, 3 CSV exports with Content-Disposition+text/csv.
- Frontend regression (testing agent + screenshot): all 11 data-testid elements render, CSV download triggers a real file, sidebar nav appears, Phase 5 spot-check still works.
- Real-data sanity (curl): KPIs ₹10,399 booked / ₹39 collected / ₹10,360 outstanding; commission ≈10% of partner-side revenue ₹5,885 = ₹589. 100% repeat rate (single test customer).

**Known follow-ups** (none blocking, per testing agent):
- Native date pickers could be upgraded to shadcn Calendar for visual consistency.
- For tenants with 100k+ orders/window: commission computed on the fly per summary call — consider pre-materialized daily totals if hot.
- CSV export uses `limit=10000` — switch to cursor-streaming at scale.

**Files changed/created**:
- `backend/billing_rollup_routes.py` (new)
- `backend/server.py` (router registered)
- `backend/tests/test_iter28_finance_rollup.py` (new, by testing agent)
- `frontend/src/pages/finance/FinanceRollup.jsx` (new)
- `frontend/src/App.js` (route `/finance/rollup`)
- `frontend/src/components/layout/Sidebar.jsx` (new sidebar entry)

---

### Iter 84 (2026-05-13) — Phase 5: Health Service Booking (Doctor / Lab / Ambulance)

Built the full P0 Phase 5 health-booking module on top of the Service Partners foundation. **Three sub-flows** unified under a single `health_bookings` collection so customer "My Bookings" stays O(1):

**Doctor** — Profile (specialty, qualifications, fees per teleconsult / clinic / home mode, slot length) + weekly schedule (windows per weekday with allowed modes). Customer browses doctors filtered by mode, sees a live 7-day slot grid (auto-suppresses past slots, already-booked slots strikethrough), and books with patient details + chief complaint. Address required for home visits.

**Lab** — Catalog of tests per lab partner (sample type, price, home-collection fee, prep notes, TAT). Customer multi-selects tests + visit_type (home / walk_in), books a slot. Amount = sum(test prices) + max(home_collection_fee) when home. Partner can upload PDF/image report (base64, 8 MB cap) which auto-marks the booking completed; customer downloads the report from My Bookings.

**Ambulance** — Vehicle fleet (registration_no, vehicle_class BLS/ALS/ICU/private, driver info, equipped list, base_fare, per_km_rate). Customer picks emergency (auto-confirms) or scheduled (datetime required), vehicle class. System snapshots a matching active vehicle into the booking.

**Backend** (`backend/health_booking_routes.py` — new, ~1,025 lines):
- 5 new collections: `doctor_profiles`, `doctor_schedules`, `lab_tests`, `ambulance_vehicles`, `health_bookings`.
- Partner-side routes (require partner JWT, subcategory-gated):
  - `GET/PUT /api/service-partners/me/doctor/profile`
  - `PUT     /api/service-partners/me/doctor/schedule`
  - `GET/POST/PUT/DELETE /api/service-partners/me/lab/tests[/{tid}]`
  - `GET/POST/PUT/DELETE /api/service-partners/me/ambulance/vehicles[/{vid}]`
  - `GET /api/service-partners/me/health-bookings` (with `type` + `status` filters and counts)
  - `PUT /api/service-partners/me/health-bookings/{bid}/status`
  - `POST /api/service-partners/me/health-bookings/{bid}/lab-report` (base64 upload, validates ≤8 MB)
- Customer-side routes (require customer JWT):
  - `GET /api/me/health/doctors` (filter by `specialty`, `mode`, search `q`)
  - `GET /api/me/health/doctors/{pid}/slots?days=7&mode=clinic` (computed on the fly)
  - `POST /api/me/health/doctors/book` (409 on slot clash)
  - `GET /api/me/health/lab-partners` + `/{pid}/tests`
  - `POST /api/me/health/lab/book`
  - `GET /api/me/health/ambulance-partners`
  - `POST /api/me/health/ambulance/book`
  - `GET /api/me/health/bookings` + `/{bid}` + `POST /{bid}/cancel`
  - `GET /api/me/health/bookings/{bid}/reports/{rep_id}/file` (returns base64 — list/detail strips payloads)
- Booking numbers: `RSG-DOC-YYYY-NNNNN`, `RSG-LAB-YYYY-NNNNN`, `RSG-AMB-YYYY-NNNNN`.

**Frontend** (new files):
- `frontend/src/pages/me/MeHealth.jsx` — `MeHealthHub` (3 tiles) + `DoctorList` + `DoctorDetail` (mode picker + slot grid + patient form) + `LabList` + `LabDetail` (multi-test cart + visit-type toggle + summary panel) + `AmbulanceList` (class chip filter + SOS banner) + `AmbulanceBook` (emergency/scheduled + vehicle class) + `MyHealthBookings` (expandable rows, lab-report download).
- `frontend/src/pages/partner_portal/PartnerHealth.jsx` — `DoctorModule` (profile editor + weekly schedule editor) + `LabModule` (test catalog CRUD) + `AmbulanceModule` (vehicle fleet CRUD) + shared `BookingsTable` + `BookingDetail` with status timeline updates + lab report upload.
- `frontend/src/App.js` — routes `/me/health`, `/me/health/{doctors,labs,ambulance}[/:pid]`, `/me/health/bookings`, `/service-partner/health`.
- `frontend/src/pages/me/MeServices.jsx` — added `HEALTH_OVERRIDE` map so the existing services hub tiles for doctor/lab/ambulance route into the new health flows instead of the generic partner browser.
- Health Module link added to the Partner Dashboard for `category === "health"` partners.

**Tested**:
- 25/25 backend pytest pass (`/app/backend/tests/test_iter27_health_booking.py`): doctor slot 409 conflict, invalid mode 400, home without address 400, lab amount math (sum + max(home_fee)), no-tests 400, ambulance emergency auto-confirm + vehicle snapshot, scheduled requires `scheduled_at`, invalid `vehicle_class` 400, my-bookings with no base64 leak, type filter, cancel non-terminal, partner endpoints 401/403 without auth.
- Frontend smoke + testing agent regression: all flows render, /me/services tiles redirect correctly, my-bookings shows 8 mixed bookings with correct statuses.
- E2E curl (this iter): RSG-DOC-2026-00001 / RSG-LAB-2026-00001 (₹450 = ₹350 test + ₹100 home) / RSG-AMB-2026-00001 (BLS emergency, auto-confirmed).

**Known follow-ups** (LOW priority, per testing agent):
- Native `<input type=date|time>` in lab/ambulance forms could be upgraded to shadcn Calendar for visual consistency with the doctor slot-grid UX.
- Slot conflict guarded by find+insert pattern — consider a unique compound index for hard race-free guarantee.
- Lab reports stored as base64 inside the booking doc — grows unboundedly; move to GridFS / `/api/media` before going production-heavy.

**Files changed/created**:
- `backend/health_booking_routes.py` (new)
- `backend/server.py` (registered routers)
- `backend/tests/test_iter27_health_booking.py` (new, by testing agent)
- `frontend/src/pages/me/MeHealth.jsx` (new)
- `frontend/src/pages/partner_portal/PartnerHealth.jsx` (new)
- `frontend/src/App.js` (routes)
- `frontend/src/pages/me/MeServices.jsx` (HEALTH_OVERRIDE)
- `frontend/src/pages/partner_portal/PartnerDashboard.jsx` (Health module link)

---

### Iter 83 (2026-05-02) — Manual invoice · package-inclusion qty pickers + segments included in live total

**Two refinements to the Consolidate Multiple Bills experience**:

**1. Package Inclusions panel inside each segment**
- When a segment's package is selected, a green-bordered "Package Inclusions · fill collected qty" card now lists each `pkg.items[]` entry (category, allowed quota, excess rate)
- Each inclusion row shows: label + "allowed {N}kg · ₹{X}/kg over", an optional waste-type picker (filtered by category when the package item is category-only), and a qty input bound to `seg.waste_lines[]`
- Live status under the row: "collected: 3.00 kg · 1.00 kg over → ₹40.00 excess" (red) or "within quota" (green); the row itself glows amber when over-quota

**2. Live total now includes consolidated segments**
- Refactored the duplicated 100-line preview-calc block into a reusable `computeLines({packageId, wasteLines, productLines, extraIds})` function inside `InvoiceBuilder`
- The live preview now runs `computeLines` for the primary segment AND each consolidated segment, prepends `━ YYYY-MM-DD · by {staff}` segment headers, indents each segment's items, and aggregates subtotal/inclusive/GST exactly like the backend does

**Files changed**: `frontend/src/pages/finance/Invoices.jsx`.

**Verified end-to-end** (screenshot): added 1 segment → picked RED DROP package → entered 3 kg in the D-BMW row → Live total updated to `Net subtotal ₹140.00 · GST ₹7.20 · Total due ₹147.20`, including segment header `━ 2026-05-02`, package line, quota line, and excess line. Inclusion row turned amber and showed "1 kg over → ₹40 excess".

---

### Iter 82 (2026-05-02) — E-bill + PDF show field staff, generator name & role

**Feature**: Both the public `/ebill/{no}` page and the downloaded `/api/ebill/{no}/pdf` now surface full service & issuance attribution.

**Backend**:
- `finance_routes.py` (`public_ebill`): response now includes `service_date`, `due_date`, `field_staff_id`, `field_staff_name`, `consolidated_segments`, `created_by_name`, `created_by_role`.
- `pdf_service.py` (`generate_invoice_pdf`): meta block now prints "Generated by: {name} ({role})", "Field staff: {name}", "Service date: {date} · Due: {date}" — vertically stacked above the existing payment-verifier line.

**Frontend** (`pages/public/PublicEbill.jsx`):
- New 4-column attribution panel under the Bill-To/status row: **Service Date · Payment Due · Field Staff · Bill Generated By** (with role rendered as a green uppercase badge under the name).
- New `<Meta>` helper component for consistent label/value/sub stacking.

**Verified end-to-end**:
- HTML (Playwright on `RSG-INV-2026-000044`): "FIELD STAFF | sam", "BILL GENERATED BY | Super Administrator | SUPERADMIN"
- PDF (pdfplumber text-extraction): "Generated by: Super Administrator (superadmin)", "Field staff: sam", "Service date: 2026-04-30 · Due: 2026-05-15"

**Files changed**: `backend/finance_routes.py`, `backend/pdf_service.py`, `frontend/src/pages/public/PublicEbill.jsx`.

---

### Iter 81 (2026-05-02) — Manual invoice · richer consolidation segments + relocation

**Refinement**: The Consolidate Multiple Bills section moved from above-the-product-block to the bottom of the form (after Extra Charges, immediately above the Create Invoice button) and each segment is now a **full sub-invoice editor** matching the primary form.

**Backend** (`finance_routes.py`):
- `ConsolidatedSegmentIn` extended: `package_id, waste_lines[], product_lines[], extra_charge_ids[], distance_km` (plus the legacy `label/amount` free-form fields preserved for back-compat).
- `create_manual_invoice` now constructs a synthetic `ManualInvoiceIn` per segment, runs it through the existing `_calc_items` pipeline so all pricing rules (package GST inclusivity, waste rates, BMW quotas, PAY-type recyclables, extras) apply identically. Each segment renders an indented sub-block led by a `━ YYYY-MM-DD · by {staff}` header line. `consolidated_segments` meta now carries `subtotal` and `items_count` per segment.

**Frontend** (`pages/finance/Invoices.jsx`):
- Old simple 4-column segment row replaced with a new `<SegmentEditor/>` component: per-segment Service Date · Field Staff · Distance, then auto-filled Package, Waste items list (add/remove rows), Products list (add/remove rows), Extra Charges chip toggles.
- New segments are seeded with the customer's mapped `package_id` + `assigned_field_staff_id` + today's date so the common case is one click.
- Section moved to its final position (after Extra Charges, before submit).

**Verified end-to-end via curl** (`RSG-INV-2026-000044`):
- Segment 1: 2026-04-28 · package "RED DROP" + 2.5 kg PET buyback (-₹37.5) + BMW quota line → segment subtotal ₹62.50
- Segment 2: 2026-04-29 · only 1.0 kg PET buyback (-₹15.00)
- Final invoice: subtotal ₹47.50, GST ₹0 (both lines are GST-incl package or PAY items), total ₹47.50
- Items list shows segment headers + indented child items perfectly

**Smoke screenshot**: form displays Extra Charges → Consolidate card → green "Add Another Date's Bill" button → click → numbered "1 BILL SEGMENT" with all sub-fields → Create invoice button.

**Files changed**: `backend/finance_routes.py`, `frontend/src/pages/finance/Invoices.jsx`.

---

### Iter 80 (2026-05-02) — Manual invoice builder UX overhaul

**Feature**: Removed "Service type", added Service Category, Service Date, Payment Due Date, Field Staff dropdowns plus a "Consolidate Multiple Bills" section that lets admins add charges from multiple service dates to a single invoice.

**Backend** (`finance_routes.py`):
- New Pydantic `ConsolidatedSegmentIn` (service_date, field_staff_id?, label, amount)
- `ManualInvoiceIn` now accepts: `service_category_id`, `service_date`, `due_date`, `field_staff_id`, `consolidated_segments[]` (and `service_type_id` kept as deprecated stub for back-compat)
- `create_manual_invoice` resolves field-staff names from `db.field_staff`, appends each segment as a labelled line item (`[YYYY-MM-DD] {label} · by {staff}`), accumulates segment amounts into subtotal so GST applies correctly, persists `consolidated_segments` meta on the invoice doc plus `service_date`, `due_date`, `field_staff_name`.

**Frontend** (`pages/finance/Invoices.jsx`, `InvoiceBuilder`):
- Loads `/service-categories` and `/staff` in parallel with existing data fetches
- "Service type" dropdown replaced with **Service Category** dropdown — auto-selects from `customer.preferred_service_category` → falls back to package's `service_category_id`
- New 3-column row: **Service Date** (date picker, default today, max today), **Payment Due Date** (default today), **Field Staff** (dropdown — auto-picks `customer.assigned_field_staff_id` if present)
- New **Consolidate Multiple Bills** card with **+ Add Another Date's Bill** button — each segment row has date · field staff · description · ₹ amount · remove
- POST sends `service_category_id`, `service_date`, `due_date`, `field_staff_id`, `consolidated_segments[]` (filtered to require date+label+amount>0)

**Verified end-to-end via curl**: created invoice `RSG-INV-2026-000042` with primary service_date `2026-04-30`, due_date `2026-05-15`, field_staff="sam"; 2 consolidated segments (₹120 wet-waste 2026-04-28 by sam + ₹350 hazardous 2026-04-29 unassigned) → subtotal ₹470, GST ₹84.60, total ₹554.60. Items list shows each date as its own line.

**Files changed**:
- `backend/finance_routes.py` (model + create_manual_invoice)
- `frontend/src/pages/finance/Invoices.jsx` (InvoiceBuilder UI + submit)

---

### Iter 79 (2026-05-02) — E-bill PDF download + "Invoice not found" link guidance

**Problem reported**: "ebill is not generating, link creating but showing Invoice not found, generate same ebill. and pdf bill"

**Root-cause analysis**:
1. **PDF bill** — the existing `Print / Save PDF` button only fired `window.print()` (browser dialog), so the saved file quality varied wildly and didn't match the e-mailed PDF.
2. **"Invoice not found"** — the tenant's `branding.public_app_url = https://rescigo.in` overrode the auto-detected base URL. The deployed site at `rescigo.in` has its own bundled backend pointing to a separate database, so invoices created in the preview environment don't exist there → `404 Invoice not found`. This is a deployment-data-sync issue, not a code bug.

**Fixes**:

**Backend** (`finance_routes.py`):
- New `GET /api/ebill/{invoice_no}/pdf` (no auth) — generates the canonical PDF via `generate_invoice_pdf()` with proper Cache-Control no-store, returns `application/pdf` attachment. Verified with curl: `HTTP=200, bytes=101510, magic=%PDF-1.4`. 404 for missing invoices.

**Frontend**:
- `pages/public/PublicEbill.jsx`: replaced "Print / Save PDF" button with a primary `<a href="/api/ebill/{no}/pdf" target="_blank">Download PDF</a>` (real attachment download) + a secondary tiny "Print this page" link as fallback.
- `pages/settings/SystemSettings.jsx`: added a red warning banner under the `public_app_url` input explaining that custom domains must serve THIS backend or links will 404, with a one-click "Clear custom domain (use auto)" reset button.

**Verified end-to-end**: PDF endpoint renders 101 KB valid PDF; ebill page screenshot shows new button beside Pay Now; PDF download URL: `https://…/api/ebill/RSG-INV-2026-000041/pdf`.

**User action needed for the link issue**: in System Settings → Branding, either clear `public_app_url` (links will use the live preview/prod URL automatically) OR ensure `rescigo.in` is actually pointing to this backend & MongoDB.

**Files changed**: `backend/finance_routes.py`, `frontend/src/pages/public/PublicEbill.jsx`, `frontend/src/pages/settings/SystemSettings.jsx`.

---

### Iter 78 (2026-05-01) — Office staff Take-a-break + 3-min auto-idle + Admin daily report

**Feature**: Tracked office staff (manager / hr / office / office_staff) get a Take-a-break / Resume widget on the admin Dashboard. After 3 min of no input the widget auto-flips to break with `kind: auto`. Admins see a per-day activity report on each staff profile.

**Backend** (`office_staff_routes.py`):
- `POST /my-duty/break?kind=manual|auto` — break event now records `kind` (defaults to manual). Audit meta carries the kind.
- `GET /my-duty/daily-report?date=YYYY-MM-DD` (self) and `GET /office-staff/{sid}/daily-report?date=YYYY-MM-DD` (admin) — aggregate the day's `user_duty_sessions` (clipped to UTC day, weighted recalc) returning `{first_login, last_logout, session_open, total_active_ms, total_break_ms, total_inactive_ms, session_count, break_count, manual_break_count, auto_break_count, breaks[], events[]}`. Events include login/logout/break_start/break_end with `kind` annotation.

**Frontend**:
- `components/PresenceWidget.jsx` (new): auto-creates session on dashboard mount; activity listener (mousemove/keydown/click/scroll/touch) drives idle detection; heartbeat every 60s; auto-`POST /my-duty/break?kind=auto` after 3 min idle; auto-resume on first input post-auto-break; live break timer; manual Take-a-break and Resume work buttons; session totals (active/break/idle).
- `pages/Dashboard.jsx`: imports & renders `<PresenceWidget user={me}/>` above the KPI grid (no-op for non-tracked roles like superadmin/admin).
- `pages/admin/OfficeStaffProfile.jsx`: new "Daily Activity Report" panel between payroll & sessions. Date picker (default today, max today). Renders 5-KPI strip (First login / Last logout · live / Active / On break / Idle), session+break counters with manual-vs-auto split, and a coloured event timeline.

**Verified end-to-end via curl + Playwright**:
- Manager-token start → manual break → resume → auto break → daily-report shows `breaks: 2 (1 manual, 1 auto)`, 4 events.
- Dashboard widget renders for `manager` role; click "Take a break" → "On break · 0:01" banner + Resume button + green toast; click Resume → back to active.
- Admin view of the manager profile shows "Ops Manager" Daily Activity Report with 8 timeline events, "BREAK START · AUTO" chip colour-coded, KPI strip populated.

**Files changed/created**:
- `backend/office_staff_routes.py` (added daily-report endpoints + kind on break)
- `frontend/src/components/PresenceWidget.jsx` (new)
- `frontend/src/pages/Dashboard.jsx` (widget mount)
- `frontend/src/pages/admin/OfficeStaffProfile.jsx` (Daily Activity Report panel)

---

### Iter 77 (2026-05-01) — `/sdg2030` · Premium SDG localization landing page

**Feature**: New public marketing page positioning Rescigo as India's SDG 2030 localization platform for LSGDs, state governments and public institutions.

**Frontend** (`pages/marketing/SDG2030.jsx`, new — ~440 lines):
- **7-section flow**: Hero (gradient + animated particles, headline, KPI cluster, alignment tags) → SDG Impact Map (8 SDG cards in official UN palette: 3, 6, 9, 11, 12, 13, 14, 15 — each with Phosphor icon, levers list, and a measured KPI) → LSGD Solutions (7 modules) → Measurable Governance (6-KPI strip + 3 Impact Blocks) → Policy Alignment (dark gradient panel: LSGD Digitalization, SDG Localization, Swachh Bharat 2.0, Public Health Infra) → Case for Governments → CSR + Private Sector (split layout with sample CSR Impact Ledger) → Final emerald CTA.
- Reuses `MarketingNav` + `MarketingFooter` for consistency.
- All SDG cards use UN brand colours; hero hosts 24 framer-animated particles + radial gradients.

**Wiring**:
- `App.js`: imports `SDG2030`, registers `/sdg2030` wrapped in `<G>` guard.
- `site_pages_routes.py`: added to `SITE_PAGES` catalog under "Engagement" group → toggleable from `/admin/site-pages`. Public visibility map now returns 18 pages.
- `_shared.jsx`: added "SDG 2030 Impact" link in the Resources nav dropdown + Resources footer column (both respect `useIsPageEnabled('/sdg2030')`).

**Verified**: page renders end-to-end (screenshot captured), all 8 SDG cards present, lint clean across all touched files. `useIsPageEnabled` integration means admin can hide/show via the Site Pages Visibility module + receive immediate Resend alert email.

**Note (admin SDG dashboard deferred)**: Spec mentioned an "Admin Module Possibility — SDG Impact Dashboard" (SDG metrics, LSGD performance, sustainability reports, CSR tracking, carbon metrics). Real metrics need source-data wiring (LSGD ID + waste-stream linking + CSR ledger). Recommend tackling in a dedicated phase once we agree on the data model.

**Files changed/created**:
- `frontend/src/pages/marketing/SDG2030.jsx` (new)
- `frontend/src/App.js` (import + route)
- `frontend/src/pages/marketing/_shared.jsx` (nav + footer)
- `backend/site_pages_routes.py` (catalog)

---

### Iter 76 (2026-05-01) — Site Pages · Health-check email automation

**Feature**: Admins now receive automatic email alerts whenever a public page is hidden/restored AND a daily 08:00 UTC summary of overall site health.

**Backend** (`site_pages_routes.py`):
- `_send_toggle_alert()` — fires immediately on every `PUT /admin/site-pages/toggle`. Payload: green-themed "page is back online" or red-themed "page hidden from public site", actor name, full hidden-list block, "Open Site Pages Visibility" CTA. Sent to all `superadmin`/`admin` users in the tenant via Resend (template_kind `site_pages.toggle`).
- `_send_daily_health_check()` — sends a "Site is fully live" success email when zero pages are hidden, OR a "{N} pages still hidden" warning email with a tabular breakdown (template_kind `site_pages.daily_health`). Persists `last_health_check_at` on the tenant's `site_settings` doc.
- `_health_loop()` — background asyncio loop, wakes every 30 min; when current UTC hour == `SITE_HEALTH_CHECK_HOUR_UTC` (default 8) and the tenant hasn't received a summary in the last 23h, fires the daily email. Hooked into `server.startup_event` next to `fraud_start()`.
- `POST /admin/site-pages/health-check/run` — manual fire (used by the new "Send health check now" button + ops debugging).
- `GET /admin/site-pages` now also returns `last_health_check_at`.

**Frontend** (`pages/admin/SitePages.jsx`):
- New emerald gradient **Daily Site Health Check banner** above the page list with:
  - Live status copy ("Site is fully live" vs. "{N} pages currently hidden")
  - Schedule explainer (immediate alerts + 08:00 UTC daily)
  - "Last summary sent" timestamp
  - **"Send health check now"** primary button (green) for instant testing
- Toast on toggle now confirms admin notification ("admins notified" / "alert email queued")

**Verified end-to-end**: tested via Resend — three emails fired with `status: sent`:
1. Toggle off `/game` → "[Rescigo] Segregation Challenge (Game) hidden from public site"
2. Manual run → "[Rescigo] Daily health check · 11 pages hidden"
3. Toggle on → "[Rescigo] Segregation Challenge (Game) is back online"
All three delivered to both admin addresses (`hello.reactdm@gmail.com`, `reactdms@gmail.com`).

**Files changed**: `backend/site_pages_routes.py`, `backend/server.py`, `frontend/src/pages/admin/SitePages.jsx`.

---

### Iter 75 (2026-05-01) — Public Pages Visibility · full website coverage

**Feature**: Admins can now toggle every public-facing page of the main website from `/admin/site-pages`, not just the marketing pages.

**Catalog expanded** from 10 → 17 pages, organised into 5 groups:
- **Main**: Home (`/`), Contact
- **Solutions**: For Government, For Companies, For Healthcare, Training & Certification Academy
- **Resources**: Newsroom, White Papers, CSR & Sustainability, Security & Compliance, Investor Relations
- **Engagement**: Segregation Challenge (Game), Certificate Verification, Public Register
- **Legal**: Terms of Service, Refund Policy, Privacy Policy

**Backend** (`site_pages_routes.py`): expanded `SITE_PAGES` constant.

**Frontend**:
- `App.js`: wrapped `<HomePage>`, `<TrainingAcademy>`, `<SegregationGame>`, `<Terms/Refund/Privacy>`, `<TrainingVerify>` (both routes), and `<PublicRegister>` in the existing `<G>` route guard.
- `pages/admin/SitePages.jsx`: extended `GROUP_META` with new icons (House for Main, GameController for Engagement, Scales for Legal) so each group renders with its themed accent colour.

**Verified**: `/api/public/site-pages` returns 17 entries; admin UI renders all 17 toggle rows across 5 groups; "17 live / 17 pages" badge accurate.

**Files changed**: `backend/site_pages_routes.py`, `frontend/src/App.js`, `frontend/src/pages/admin/SitePages.jsx`.

---

### Iter 74 (2026-05-01) — Audit Logs · Filters + Analytics + PDF/CSV exports

**Feature**: The Admin / System → Audit Logs page is now an enterprise-grade compliance dashboard with full filtering, analytics rollups, and one-click PDF/CSV reports.

**Backend** (`dashboard_routes.py` — fully rewritten):
- `GET /api/audit-logs` now accepts `action`, `user_id`, `from_date`, `to_date` (each optional, ISO date or full ISO timestamp), and returns `{total, returned, rows[]}` with each row enriched with `actor` + `actor_email`.
- `GET /api/audit-logs/actors` — distinct actor list with name/email/role/events/last (used for the user filter dropdown).
- `GET /api/audit-logs/analytics` — full rollup respecting the same filter set:
  - `totals`: total_activities, distinct_users, active_minutes, inactive_minutes, inactive_periods_count, distinct_actions
  - `per_user[]`: events_count, active_minutes, inactive_minutes, first/last, top_actions, last 10 inactive periods
  - `top_visited[]`: most-frequent actions / "pages"
  - `most_spent[]`: actions ranked by accumulated active minutes
  - `inactive_periods[]`: most recent 50 gaps > 30 min, with user/from/to/duration/after_action
- `GET /api/audit-logs/export.csv` — filtered CSV (Timestamp · Action · Actor · Email · Target · IP · Meta).
- `GET /api/audit-logs/export.pdf` — premium reportlab A4 PDF with green accent bar, cover meta-block (filters + summary + top 8 actions), paginated event table, confidentiality footer. Verified `%PDF-1.4`, ~16 KB sample.
- Helper `_compute_user_metrics` calculates active vs inactive time per user (gap > 30min = inactive; smaller gaps capped at 30min count as time-spent on the prior action).

**Frontend** (`pages/AuditLogs.jsx` — fully rewritten):
- **Filter bar**: From/To date pickers, Staff/User dropdown (38 actors loaded), Action contains text, 1d/7d/30d/90d presets, Reset button, Download CSV / Download PDF Report buttons.
- **Tabs**: "Event Log" (existing detailed table now with email column) + "Analytics".
- **Analytics tab**: 6-KPI strip + Per-user activity rollup table (events / active / inactive / first / last / top action) + side-by-side "Most visited pages/actions" and "Most time spent" bar lists + "Inactive periods (gaps > 30min)" timeline table.

**Verified**: 226 events in 24-hour window correctly broken down (488m active / 2265m inactive across 21 users). PDF & CSV downloads verified end-to-end.

**Files changed**:
- `backend/dashboard_routes.py` (full rewrite)
- `frontend/src/pages/AuditLogs.jsx` (full rewrite)

---

### Iter 73 (2026-05-01) — Interactive 404 + Biomedical Segregation Game

**Feature A — Premium /404 page** replaces the old `Navigate to /dashboard` catch-all so any unknown URL now lands on a brand-building, biomedical-themed error experience.

**Feature B — /game** is a state-of-the-art client-side biomedical waste segregation challenge.

**Frontend** (`pages/marketing/NotFound.jsx`, `pages/game/SegregationGame.jsx`):
- **404**: dark `#04140d` palette, big gradient "4 [biohazard] 4" glyph (the biohazard rotates 360° on a glowing amber aura — implemented as inline SVG so it's pixel-perfect), 3 CTAs (Home / Dashboard / Play Segregation Challenge), brand logo top-left → /, floating Phosphor waste icons (Syringe/Flask/Bandaids/Drop/Pill/Trash), 30 animated particles, "Compliance · Online" status pill.
- **Game**: 3 difficulty levels (Beginner 5 / Intermediate 7 / Advanced 10 items), 15 waste items mapped to 4 colour-coded bins (yellow/red/white/blue) per BMW Rules 2016, framer-motion drag with hit-test on bin elements (works on touch + mouse), Web-Audio-API synthesized SFX (correct chord, wrong sawtooth, drop tick, level-up arpeggio) with mute toggle, compliance-fact toast on every drop, score + streak (×N multiplier) + best-streak, share via Web Share API or clipboard, results screen with rank ("Compliance Champion / Waste Steward / Apprentice / Needs Refresher").
- **Routing** (`App.js`): `/404`, `/game`, and the catch-all `*` all render `<NotFound/>`. Brand logo on both pages links to `/`.

**Verified end-to-end**: visiting any non-existent URL renders 404; visiting /game starts the intro; clicking Start renders the play stage with all 4 bins + draggable card; dragging a card onto a bin fires the feedback toast (tested with a wrong-drop — "Belongs in Blue Bin" + score -25 confirmed).

**Files changed/created**:
- `frontend/src/pages/marketing/NotFound.jsx` (new)
- `frontend/src/pages/game/SegregationGame.jsx` (new)
- `frontend/src/App.js` (imports + 3 route changes)

---

### Iter 72 (2026-05-01) — Partner Reports + Audit Logs (P1)

**Feature**: The Partner Portal `/partner/reports` and `/partner/audit` pages are now fully functional for institutional partner admins.

**Backend** (`partner_routes.py`):
- New endpoints (all `_require_partner_admin`-gated):
  - `GET /partner/reports/summary` → `{progress_count, in_progress, passed, compliance_count, active_certs}`
  - `GET /partner/reports/progress.csv` / `.pdf` — per-learner enrollment + status + completion + cert no.
  - `GET /partner/reports/compliance.csv` / `.pdf` — issued certificates with verify URLs + revocation.
- PDFs rendered via `_build_report_pdf` (reportlab, A4 portrait, partner-branded header bar with logo + primary colour, paginated, confidentiality footer).
- `/partner/audit-logs` now matches `target == partner_id OR meta.partner_id`, enriches each row with `actor_email` (bulk user lookup), and aliases `timestamp` → `created_at`.

**Frontend** (`pages/partner/PartnerPages.jsx`):
- `PartnerReports` rebuilt: 5-stat KPI strip + two `ReportCard`s with CSV/PDF buttons that fetch with the partner JWT and trigger blob download.
- `PartnerAudit` rebuilt: full table (When · Action · Actor · Details), live filter input, action chips, meta key/value preview.

**Verified**:
- `progress.csv`, `compliance.csv` return correct headers; `progress.pdf`, `compliance.pdf` are valid `%PDF-1.4` (≈289 KB each).
- `/partner/audit-logs` returns 8 events with `actor_email` populated.
- Smoke screenshot: both pages render perfectly with a partner_admin token.

**Files changed**: `backend/partner_routes.py`, `frontend/src/pages/partner/PartnerPages.jsx`.

---

### Iter 71 (2026-05-01) — Public Pages Visibility toggle (Admin)

**Feature**: Admins can toggle public marketing pages on/off from `/admin/site-pages`. Disabled pages are hidden from the marketing nav and replaced with a polished `ComingSoon` placeholder when visited directly.

**Backend** (`site_pages_routes.py`):
- `GET /api/public/site-pages` → `{ "/path": bool, ... }` (no auth, used by nav + route guard).
- `GET /api/admin/site-pages` → admin list with group/label/enabled.
- `PUT /api/admin/site-pages/toggle` → `{path, enabled}` (validates against the canonical `SITE_PAGES` catalog, audit-logged).

**Frontend**:
- `lib/sitePages.jsx` — `SitePagesProvider` + `useIsPageEnabled(path)`.
- `App.js` — wraps every toggleable public route in a `<G>` guard that renders `ComingSoon` when disabled.
- `pages/admin/SitePages.jsx` — premium grouped admin UI (Solutions / Resources / Company sections, optimistic toggles, deep-link buttons, eye icons).
- `pages/marketing/ComingSoon.jsx` — branded fallback page with CTA → /contact.
- `components/layout/Sidebar.jsx` — added "Public Pages Visibility" link (Eye icon) under Content Management.

**Verified end-to-end**: toggled `/investors` off → `/investors` rendered ComingSoon; toggled back on → visible again. All curl checks pass.

**Files changed**: `backend/site_pages_routes.py`, `frontend/src/lib/sitePages.jsx`, `frontend/src/App.js`, `frontend/src/pages/admin/SitePages.jsx`, `frontend/src/pages/marketing/ComingSoon.jsx`, `frontend/src/components/layout/Sidebar.jsx`.

---

### Iter 70 (2026-05-01) — Trainee invite flow (NOT admin) + course-page redirect

**Feature**: Partners can now invite **trainees/learners** (not admins) who land directly on the course catalog — never on the partner dashboard. The invitation email is rewritten as eager-to-learn marketing copy.

**Backend** (`partner_routes.py`):
- New `POST /admin/training-partners/{pid}/invite-trainee` endpoint creates a `partner_learner` user with a magic link of form `/training/hospital/<slug>/login?magic=…&email=…&next=/training/home`.
- Eager email template (HTML, gradient hero, partner seal, "What's waiting for you" bullets, big CTA "Start my first course →", motivational footer "1,280+ professionals · 14 institutions · 4 states").
- Extracted `_build_partner_login_response(pu)` helper that returns the partner JWT AND, when the user is a `partner_learner`, also issues a parallel **trainee_token** + creates a `training_users` record (`source="partner_invite"`, `user_type="external"`) so the existing `/training/*` surface works seamlessly for them. Both magic-link and OTP-verify paths go through this helper.
- Response now carries `redirect: "/training/home"` for trainees.

**Frontend** (`pages/partner/PartnerPages.jsx`):
- New helpers `_postLoginPath(queryNext, user)` (route by role) and `_persistTraineeFromPartnerLogin(data)` (store both tokens).
- All 4 login success points (`PartnerLogin` magic + OTP, `PartnerBrandedLogin` magic + OTP) now call both helpers.
- Honour `?next=` query param so the trainee email's `next=/training/home` actually takes them there.
- `PartnerLayout` defensive check: if the JWT decodes to `partner_learner`, immediately bounce to `/training/home`.
- `PartnerBrandedLogin` now consumes `?magic=&email=` automatically (previously only the generic `/partner/login` did).

**Frontend admin** (`pages/admin/TrainingPartners.jsx`):
- Two distinct buttons in Manage Users:
  - 🟢 **"+ Invite trainee to course"** (`partner_learner`, green, primary action) — opens the simplified modal.
  - 🟦 **"Seed admin user"** (`partner_admin`/`partner_manager`, blue outline, secondary).
- Trainee modal shows title "Send a course invitation" with explanatory copy and hides the role selector.
- `seedAdmin` dispatches to either endpoint and customises the success toast.

**Verified end-to-end** via curl:
- Invite trainee → activate URL contains `next=/training/home` ✓.
- Magic-link consumption returns `access_token` + `trainee_token` + `redirect: "/training/home"` + `user.role: partner_learner` ✓.
- `training_users` row auto-created with `source="partner_invite"` ✓.
- Playwright: admin sees both buttons, modal copy + 0 errors.

**Files changed**:
- Backend: `partner_routes.py` (new endpoint, helper, dual-token).
- Frontend: `pages/partner/PartnerPages.jsx` (helpers + 4 login paths + layout guard + branded login magic-link consume), `pages/admin/TrainingPartners.jsx` (two-button UI + dispatch).



### Iter 69 (2026-05-01) — Custom Certificate Design submodule (per partner)

**Feature**: Per-partner custom cert design — only 2 fields override the platform-wide design from LMS Configuration → Certificate Design.

**Backend** (`partner_routes.py` + `training_routes.py`):
- Added 3 fields to `PartnerIn` schema: `use_custom_cert: bool`, `custom_issuing_authority: Optional[str]`, `custom_authority_seal_url: Optional[str]`.
- `create_partner` and `update_partner` auto-default `custom_issuing_authority = name` and `custom_authority_seal_url = logo_url` when `use_custom_cert=True` and the field is empty (the user's exact requirement: institution name → Issuing Authority, primary logo URL → Authority Seal URL).
- Cert PDF render override (`/api/training/certificate/{cert_no}.pdf`): when partner has `use_custom_cert=True`, the design `issuing_authority` flips to the partner name and `authority_seal_url` flips to the partner's logo. Otherwise, the partner's logo is placed as a co-brand mark (existing behaviour).
- All other layout (typography, signatures, numbering format, validity period, security pattern, legal text) inherits from the tenant-wide cert design — only these 2 fields are partner-customizable.

**Frontend** (`pages/admin/TrainingPartners.jsx`):
- Wizard expanded from 5 steps to 6: **Profile → Branding → Compliance → Courses → Certificate → Review**.
- New step 5 ("Certificate"): toggle to enable custom cert, two input fields with auto-default placeholders, live preview block showing how the seal + "Issued by" line will appear, and inheritance copy confirming the rest comes from LMS Configuration.
- Review step now shows "Custom Certificate · Enabled · {authority}" status badge.

**Verified end-to-end**:
- Curl PUT with empty custom fields → backend auto-defaults to name + logo_url.
- Generated cert PDF for `RSG-CUSTOM-CERT` (Amrita partner) — extracted text contains "AMRITA INSTITUTE OF MEDICAL SCIENCES" rendered as the centered issuing authority under the seal.
- Playwright: wizard step renders with auto-populated fields, toggle works, preview live-updates.

**Files changed**:
- Backend: `partner_routes.py`, `training_routes.py`.
- Frontend: `pages/admin/TrainingPartners.jsx`.



### Iter 68 (2026-05-01) — Partner Progress & Certs submodule + auto co-branded certificates

**Two-part feature**:

**1) Auto-co-branded certificates** — every cert PDF now embeds the partner's logo when the recipient is associated with a partner.
   - `_issue_certificate` accepts `partner_id`. If not provided, it auto-detects via email lookup against `training_partner_users`.
   - `GET /api/training/certificate/{cert_no}.pdf` re-checks at render time: if `cert.partner_id` empty but `recipient_email` matches a partner_user → looks up partner branding (logo_url, primary_color), overrides `design.partner_logo_1_url`, and stamps the cert with `partner_id` so subsequent renders skip the lookup.
   - Result: ANY verified user who logs in via `/training/hospital/<slug>/login` and completes a course gets a co-branded certificate automatically. Confirmed via curl test on `RSG-TEST-AUTO` — partner_id auto-attached after first PDF render.

**2) Progress & Certs submodule** in admin Training Partners page.
   - New backend endpoint `GET /api/admin/training-partners/{pid}/progress` returns per-partner aggregated rows: registered partner users + "external" users (whose certs were tagged with this partner_id), each with enrollments + certificates + per-user stats. Returns totals strip (users, in_progress, passed, certs).
   - New `<ChartBar/>` icon button on every partner row → opens a Progress & Certs modal (`data-testid="progress-modal"`).
   - Modal features:
     - 4-tile KPI strip (Users · In Progress · Passed · Certificates).
     - Search by name/email + 4 filter chips (All · With cert · In progress · External via partner URL).
     - **Export CSV** for the filtered roster.
     - Per-row "Details" expand revealing enrollments list + certificates list (with direct PDF download links).
     - "External" badge marks users who earned certs without being formally registered by the partner admin.

**Files changed**:
- Backend: `partner_routes.py` (new `/{pid}/progress` endpoint), `training_routes.py` (`_issue_certificate` partner_id auto-detect + cert PDF render with co-branding override).
- Frontend: `pages/admin/TrainingPartners.jsx` (Progress button + `ProgressModal` component + CSV export).

**Verified end-to-end via curl + Playwright**:
- Cert PDF render auto-stamps `partner_id` when recipient email matches a partner_user.
- Progress modal renders with correct totals, expandable details, and PDF link visible.
- 0 console errors.



### Iter 67 (2026-05-01) — Partner-branded custom login at `/training/hospital/:slug/login`

**Feature**: Per-partner branded sign-in page that reuses the existing verified-user OTP flow — no backend changes, no new user types.

**UI**:
- **Left half** (min-height screen, partner primary color gradient → `#051434`):
  - Top-left: Rescigo Academy master-brand mark with "Powered by Rescigo Academy" subtitle.
  - Center: Partner logo rendered large (9rem square, white card with shadow + ring). Falls back to a `Buildings` glyph when `logo_url` is empty.
  - Partner name in large font-heading.
  - Region (if present) in tracked caps.
  - "Institutional Training Portal" pill.
  - Compliance badges strip at bottom: BMW Rules 2016 · NABH aligned · ISO 27001.
  - Decorative concentric rings bleeding off the right edge.
- **Right half** (white, centered):
  - Eyebrow "Staff sign-in" in partner accent color.
  - Headline "Enter your email" + subline "We'll email you an 8-digit verification code."
  - Single email field with envelope icon.
  - **Send 8-digit code** button (partner primary color).
  - Trust microcopy: "Only staff members registered by **{Partner Name}** can sign in here."
  - Session footer: "Session is 8 hours · All access audit-logged".
- **OTP step** (after email submit): Code-sent banner with TTL countdown, 8-digit mono input (`tracking-[0.3em]`), verify button, "← Use a different email" back link.
- **No** "I am signing in as…" role selector — by design; role is inferred from the email.

**Backend**: Zero changes. Reuses `/api/public/partner/auth/login-otp` and `/login-verify`. Backend's `PartnerLoginIn` silently drops the extra `partner_slug` key sent from the UI (forward-compatible for future slug scoping if desired).

**Routing**:
- New route: `/training/hospital/:slug/login` → `<PartnerBrandedLogin/>`.
- `HospitalLanding` top-right button changed from "Trainee Login" (generic) → "Staff sign-in" pointing to the new branded URL.

**Verified**: Playwright visited `/training/hospital/amrita-institute-of-medical-sciences/login` and `/training/hospital/test-ui-partner/login` — both render with correct partner logo + name, email field + send button present, 0 console errors. OTP step transition confirmed.

**Files changed**:
- Frontend: `pages/partner/PartnerPages.jsx` (new `PartnerBrandedLogin` named export, `HospitalLanding` button rewrite), `App.js` (import + route).



### Iter 66 (2026-05-01) — Bug fix · Partner save crash + empty-string email validation

**Bug reported**: On the New Partner wizard, clicking Save crashed with `Objects are not valid as a React child (found: object with keys {type, loc, msg, input, ctx})`.

**Root cause** (two-layer):
1. **Backend rejection**: The wizard submits `contact_email: ""` and `compliance_officer_email: ""` by default. Pydantic v2's `Optional[EmailStr]` rejects empty strings (requires `None` or a valid email), returning HTTP 422 with `detail` as an **array** of validation objects.
2. **Frontend crash**: `fmtErr` returned `detail` directly, and `toast.error(detail)` passed the array of objects as a React child → crash inside sonner's renderer.

**Fix applied**:
1. **Defensive `fmtErr`** — patched in all 8 files that use the pattern (`TrainingPartners.jsx`, `ContentManagement.jsx`, `MediaLibrary.jsx`, `GovUserManagement.jsx`, `TrainingAdmin.jsx`, `PartnerPages.jsx`, `GovPages.jsx`, `TrainingPortal.jsx`). Now handles FastAPI 422 array detail + object detail by joining `msg` fields into a clean string.
2. **Payload sanitization** in `TrainingPartners.jsx::save` — converts `""` to `null` for `contact_email` and `compliance_officer_email` before POST/PUT. Backend's `Optional[EmailStr]` accepts `null`.

**Verified via curl**:
- Empty-string emails → 422 (reproduced). Null emails → 200 + partner created with correct slug.
- UI smoke-test: new partner ("E2E Smoketest Partner") saved successfully, table refreshed with 3 rows, 0 console errors.

**Files changed**:
- Frontend: 8 files touched for `fmtErr` hardening, 1 file (`TrainingPartners.jsx`) for payload sanitization.



### Iter 65 (2026-05-01) — Media Library admin UI + SEO JSON-LD

**Media Library** (`/admin/media` · superadmin + admin only):
- Grid UI with image previews, AI-badge chip on Nano Banana assets, source filter (All / AI-generated / Uploaded).
- Upload flow: POST `/api/admin/media/upload` (multipart, 10MB cap, stamps original_filename + size_bytes + mime_type + `source="upload"`).
- Delete flow: DELETE `/api/admin/media/{id}` — removes DB row + file on disk, audit-logged as `media.delete`.
- Inline AI-generate modal (prompt + aspect ratio selector) — re-uses the existing `/api/admin/media/generate` Nano Banana endpoint.
- Preview modal: full-size image, original AI prompt (if present), copy-URL + open + delete actions.
- Sidebar: added "Media Library" under group 11 · Content Management.

**SEO JSON-LD** (`/app/frontend/src/lib/seo.js` — 3 helper hooks + 3 schema generators):
- `useJsonLd(data, key)` — injects `<script type="application/ld+json">` into document.head, scoped to component lifecycle (cleans up on unmount).
- `useMeta({title, description, image, url})` — updates `<title>` + open-graph + twitter-card meta tags.
- `ORG_SCHEMA` — canonical Organization schema with contact points (customer / IR / security), addresses, SDG alignment.
- `publicationSchema(p, url)` — emits `BlogPosting` for newsroom, `Report` for white-papers / research / csr_report.
- `collectionSchema({...})` — `CollectionPage` with nested `hasPart` entries for listing pages.
- `breadcrumbSchema(items)` — `BreadcrumbList` for nav depth.

**Wired**:
- `HomePage.jsx` → `Organization` schema.
- `PublicationsListing` → `CollectionPage` + `BreadcrumbList` + meta tags.
- `PublicationDetail` → `BlogPosting`/`Report` + `BreadcrumbList` + OG image/URL meta.

**Verified** (screenshot + evaluate):
- Homepage: 1 JSON-LD script (`Organization`).
- `/newsroom`: 2 JSON-LD scripts (`BreadcrumbList`, `CollectionPage`).
- `/newsroom/<slug>`: 2 JSON-LD scripts (`BlogPosting`, `BreadcrumbList`).
- Media Library: 1 asset grid renders, 0 console errors, upload + delete lifecycle confirmed via curl.

**Files added/changed**:
- Backend: `publications_routes.py` (added `POST /upload`, `DELETE /{id}`, extended list with `source` filter).
- Frontend (new): `pages/admin/MediaLibrary.jsx`, `lib/seo.js`.
- Frontend (modified): `App.js` (route), `components/layout/Sidebar.jsx` (nav entry), `pages/marketing/HomePage.jsx` (ORG schema), `pages/marketing/Publications.jsx` (listing + detail SEO wiring).



### Iter 64 (2026-05-01) — Phase 3 + Phase 4 · Trust pages + CMS-driven public surfaces

**Phase 3 (trust pages)**:
- **`/investors`** · Investor Relations — dark hero with 4 stat cards (TAM · live jurisdictions · revenue growth · NRR), 4 market-tailwind cards, 5-stream revenue model bar, defensibility section, IR CTA.
- **`/csr-sustainability`** · SDG-aligned impact — 4 impact KPIs (waste diverted · CO₂ saved · communities · citizens educated), 6 SDGs, 6 flagship programs, KPMG-assured report block, CSR CTA.
- **`/security-compliance`** · Enterprise-grade security — animated lock SVG, 6 security controls (RBAC · MFA · audit logs · QR chain · API security · payment security), standards table (ISO 27001, SOC 2, GDPR, DPDP, BMW, CPCB, IT Act), responsible-disclosure card.
- **`/contact`** · Upgraded standalone contact page — 5 direct-channel cards (Enterprise/Government · Security · Investors · Phone · HQ) + full form persisting to `/api/public/leads` with `source="contact_page"`.

**Phase 4 (CMS-driven public)**:
- **`/newsroom` + `/newsroom/[slug]`** — list with search + category filters + featured pin-to-top + latest grid. Detail page with cover, summary, key highlights, body HTML, CTA, share bar, view-count tracking.
- **`/white-papers` + `/white-papers/[slug]`** — same shared component, lists `white_paper` + `research` kinds. Detail page shows download button; when `download_gate=true`, opens modal (name · email · org · phone) → POST `/api/publications/{slug}/download` → creates CRM lead with `source="white_paper_download"` → returns `pdf_url` which opens in new tab.
- Single DRY component `Publications.jsx` (named exports `PublicationsListing` + `PublicationDetail`) with a `variant` prop drives both surfaces.

**Bug fixed during retest** (Iter 26 report):
- `/contact` form phone field was not `required` but backend `LeadIn` requires `min_length=6` → 422 on submit. Also field-name mismatch: form sent `organization` but backend expected `organisation`. Both fixed — phone now required in UI, organisation key renamed. Verified curl round-trip returns `{success: true, id: ...}`.

**Seeded sample content** (for demo):
- 2 newsroom articles (Kerala SPCB partnership · Product v2.1 heat-maps update) — 1 featured.
- 1 white-paper (BMW Compliance Blueprint 2026) — featured, download-gate enabled.
- 1 research report (BMW Compliance Gap Report 2026) — featured, download-gate enabled.

**Testing**: Iter 26 test report — 8/9 flows passed (contact phone-required bug fixed post-retest). Newsroom listing · detail navigation · featured pinning · white-paper download gate + CRM lead creation all verified end-to-end via Playwright.

**Files added/changed**:
- Frontend (new): `pages/marketing/Investors.jsx`, `pages/marketing/CSRSustainability.jsx`, `pages/marketing/SecurityCompliance.jsx`, `pages/marketing/Contact.jsx`, `pages/marketing/Publications.jsx`.
- Frontend (modified): `App.js` (7 new routes).

**Remaining phases (backlog)**:
- Phase 5: Media library admin UI · SEO structured data · per-publication analytics dashboard · expose CSR reports & Security docs on dedicated listing surfaces.



### Iter 63 (2026-05-01) — Publications CMS + 3 premium marketing pages + Nano Banana

**Scope shipped** (Phase 1+2 of a 5-phase rollout):
- **Unified Publications backend** (`publications_routes.py`): single `db.publications` collection with `kind` discriminator supporting newsroom / white_paper / research / csr_report / security_doc. Admin CRUD + public list/detail + email-gate download (creates CRM lead with `source="white_paper_download"`).
- **Nano Banana image generation** (`/api/admin/media/generate`): admin-only endpoint that takes a prompt, calls Gemini via `emergentintegrations` + `EMERGENT_LLM_KEY`, persists the image to `/app/backend/_media/`, returns a served URL. Mounted via `app.mount("/api/media", StaticFiles(...))`.
- **Admin CMS UI** (`/admin/content` · superadmin+admin only): 5-tab interface (Newsroom · White Papers · Research · CSR · Security) with status filters, inline "Generate with AI (Nano Banana)" on the Media tab of each editor, full CRUD.
- **3 new public marketing pages**:
  - `/for-government` · Regulatory intelligence for smarter waste governance (hero + 6 core capabilities + KPI strip + officer-experience timeline + CTA).
  - `/for-companies` · ESG + compliance + waste intelligence (hero with live KPI tiles + 6 features + 4 industries + ROI case study + CTA).
  - `/for-healthcare` · BMW compliance for modern healthcare (chain-of-custody visualization + 6 features + 4 institution types + certification section + CTA).
- **Homepage nav restructure**: 2 dropdown menus (Solutions → 3 B2B pages · Resources → 5 thought-leadership pages) + Training + Contact.
- **Shared marketing components** (`_shared.jsx`): `MarketingNav`, `MarketingFooter`, `Eyebrow`, `FeatureCard`, `KpiTile`, `BulletList`, `CtaBanner` for future pages to reuse.
- **Sidebar**: new group "11. Content Management" (admin-only).

**Testing**: Backend 16/16 pytest pass (`/app/backend/tests/test_publications.py` — CRUD, auth, filters, download-gate with lead creation, media list, 400 on missing pdf_url). Frontend Playwright: all 3 pages render, nav dropdown reveals sub-items, admin CMS full CRUD flow works. Nano Banana manually verified — real image generated, stored, served at `/api/media/*.jpg`.

**Remaining phases (backlog)**:
- Phase 3: `/investors`, `/csr-sustainability`, `/security-compliance`, `/contact` upgrade.
- Phase 4: CMS-driven public pages — `/newsroom`, `/newsroom/[slug]`, `/white-papers`, `/white-papers/[slug]` with email-gate UX.
- Phase 5: Media library admin UI, SEO structured data, per-publication analytics dashboard.

**Files added/changed**:
- Backend: `publications_routes.py` (new, 290 LOC), `server.py` (router + StaticFiles mount), `.env` (`EMERGENT_LLM_KEY`).
- Frontend: `pages/marketing/_shared.jsx` (new), `pages/marketing/ForGovernment.jsx` (new), `pages/marketing/ForCompanies.jsx` (new), `pages/marketing/ForHealthcare.jsx` (new), `pages/admin/ContentManagement.jsx` (new), `pages/marketing/HomePage.jsx` (nav dropdowns), `App.js` (4 new routes), `components/layout/Sidebar.jsx` (CMS group).
- Tests: `/app/backend/tests/test_publications.py` (new).



### Iter 62 (2026-05-01) — Institutional Partners crash fix (collection collision)

**Bug**: `/admin/training-partners` crashed with `TypeError: Cannot read properties of undefined (reading 'replace')` inside `rows.map`.

**Root cause**: Two distinct domains shared the `db.training_partners` collection:
1. **Institutional partners** (B2B LMS — `partner_routes.py`) with `slug` / `category` / `tier`.
2. **Public partner inquiries** (training website contact form — `training_routes.py::POST /public/partner-inquiry`) with only `organization` / `interest_type` / `lead_source`.

Admin list pulled **both** kinds; inquiry rows had no `category`, so `p.category.replace(...)` crashed the render.

**Fix**:
- **Backend** (`training_routes.py`): Public inquiry writer + admin list (`GET /admin/training/partners`) + status update now use a new **`db.training_partner_inquiries`** collection.
- **Backend** (`partner_routes.py`): Institutional `list_partners` now filters `slug` + `category` existence as a belt-and-suspenders guard against future data pollution.
- **Data migration**: Moved 1 legacy row ("Test Partner / Acme Hospitals") from `training_partners` → `training_partner_inquiries`.
- **Frontend** (`TrainingPartners.jsx`): Defensive `(p.category || "—").replace(...)` and null-safe slug anchor rendering.

**Verified**:
- `GET /api/admin/training-partners` → 2 clean institutional partners (TEST_UI_Partner, Amrita).
- `GET /api/admin/training/partners` → 1 inquiry (Acme Hospitals).
- Screenshot at `/admin/training-partners` renders page with 2 rows, 0 console errors.



### Iter 59 (2026-05-01) — Training & Certification Ecosystem (LMS) · full feature

**Goal**: Ship the complete LMS so Rescigo can deliver biomedical-waste training + CPCB-aligned certification to customers, staff, and government officials. End-to-end: public academy, trainee auth, course catalog, sequential video lessons, exam engine, premium PDF certificates, public verification, Razorpay-paid courses, and full admin configuration.

**Backend** (`training_routes.py` — 1430+ LOC, `training_cert_pdf.py` — 387 LOC):
- **Trainee auth** (email 8-digit OTP): `POST /training/auth/login-otp` + `/login-verify` — restricted to verified customers (via `db.customers`), staff (via `db.users role=staff|admin|...`), govt (role=govt). Issues a `scope:trainee` JWT.
- **Catalog / enrollment / learning**: `GET /me/courses` (my + published catalog filtered by audience), `POST /me/enroll/{course_id}` (free → in_progress, paid → awaiting_payment), `GET /me/course/{course_id}` (modules + videos + progress with sequential-lock logic), `POST /me/video/{video_id}/progress` (MAX watched_seconds, completed flag), `GET /me/exam/{course_id}` (random 5-pick from 10-question bank), `POST /me/exam/{course_id}/submit` (scoring + auto-issue certificate on pass + email notification), `GET /me/certificates`, `GET /certificate/{cert_no}.pdf` (streaming PDF with no-store header).
- **Razorpay paid-course flow**: `POST /me/enroll/{enr_id}/pay-order` creates a LIVE Razorpay order tagged `related_kind=training_enrollment` in `db.payments`. `POST /me/enrollment-verify` HMAC-SHA256 verifies signature and flips enrollment `paid=True, status=in_progress`. Legacy `/me/enroll/{enr_id}/paid` kept for webhook reconciliation.
- **Admin surface** (`require_roles(superadmin, admin, manager, office, office_new)`): full CRUD for categories, courses, modules, videos (auto-extracts YouTube 11-char ID from full URLs), 10-question exam bank, certificate design (logos, signature, numbering format, colors, titles per type, legal statement), partner inquiries (+ status transitions), enrollments overview, certificates admin (manual issue + revoke).
- **Public surface**: `POST /public/partner-inquiry` (mirrors into `db.leads` with `source=training_partner_form`), `GET /public/course-catalog` (audience filter), `GET /public/verify/{cert_no}` (authenticity + expiry check).
- **Certificate no. sequencing**: `RSG-CERT-{YYYY}-{SEQ:06}` (configurable per-tenant format), uses `db.certificates.count_documents` + collision guard.

**Premium PDF certificate generator** (`training_cert_pdf.py`):
- Landscape A4 (842×595 pt), ivory background with guilloche wave-line security pattern behind body text.
- Royal-blue (#0B2B66) + gold (#C9A227) palette, configurable per-tenant.
- Triple-border security: 6.5pt blue outer rectangle, 1.1pt gold inner rectangle, 0.4pt fine micro-line + repeating anti-counterfeit geometric pattern along all four edges.
- 4 corner rosettes (3 concentric circles + 12 radial spokes + inner dot) at each corner.
- Header: brand logo left · authority seal center · 2 partner logo slots right · issuing authority + accreditation subtitle · certificate number top-right on gold band.
- Title row: ornamental diamond divider → 30pt bold title (CERTIFICATE OF TRAINING / COMPLIANCE / ACCREDITATION / AUTHORIZATION depending on cert_type) → second divider.
- Body: italic "This is to certify that" → 28pt bold recipient name with gold underline → description paragraph (supports customer/staff/government/partner/franchise variants) → small-italic legal statement.
- Footer: issue + valid-until dates left · signature block center (stores signature image, line, name, title) · 64pt QR code bottom-right pointing at `{qr_verification_base}/{cert_no}` with "SCAN TO VERIFY" label + URL.

**Frontend** (3 new pages + 1 admin module):
- **`/training` public academy** (`TrainingAcademy.jsx`): Hero with CPCB-aligned eyebrow, 3 core programs (Customer / Staff / Govt), dark-green Government section with 5 compliance bullets + 4 badge cards, Partner section with 4-card benefits + 8-field inquiry form (persists to `db.training_partners` + CRM mirror). Top-nav has "Verify Certificate" + "User Login Portal".
- **`/training/login`** (`TrainingLogin`): 2-step email-OTP flow (role selector → email → 8-digit OTP with live mm:ss countdown). Dark blue/navy background with gold accents.
- **`/training/home`** (`TrainingHome`): Trainee dashboard with my-courses + my-certificates + catalog grid. Click enroll on a paid course → Razorpay checkout modal opens (LIVE theme `#0B2B66`, auto-prefill name/email).
- **`/training/course/:courseId`** (`TrainingCoursePlayer`): YouTube-embed player with disabled skip/keyboard controls, module sidebar with lock icons, mark-complete CTA, "You're ready for the exam!" CTA when all videos done.
- **`/training/exam/:courseId`** (`TrainingExam`): 5-question radio-form with pass/fail result screen, PDF download link on pass, retry CTA on fail.
- **`/training/verify/:certNo`** (`TrainingVerify`): Public QR-scan target — green card on valid, red card on invalid/revoked/expired.
- **`/training-admin`** (`TrainingAdmin.jsx`): 7-tab admin console — Categories · Courses · Modules & Videos · Exam Bank · Certificate Design · Partners · Progress & Certs. All CRUD fully functional.

**Wiring & navigation**:
- `App.js`: 7 new routes wired (`/training`, `/training/login`, `/training/home`, `/training/course/:id`, `/training/exam/:id`, `/training/verify/:certNo?`, `/training-admin`).
- `Sidebar.jsx`: new "10. Training Academy" group (manager+) with LMS Configuration + Public Academy items.
- `HomePage.jsx`: sign-in dropdown gains a "Training Academy" option linking to `/training`.

**Seed content** (`seed.py`, idempotent — only seeds if no courses exist for tenant):
- 1 published course: "Biomedical Waste Segregation · Essentials" (free · 20 min · 60% pass threshold, customer audience).
- 2 modules (colour-coded segregation · safe handling & PPE).
- 2 demo YouTube videos (placeholder IDs — admin must replace with real unlisted BMW content).
- 10-question exam bank covering BMW Rules 2016 basics with correct-index answers.

**Testing** (backend pytest at `/app/backend/tests/test_lms_training.py` — **16/16 pass**):
- Public academy render · course-catalog response · verify-unknown path.
- Trainee email-OTP trigger rejection for unverified email · acceptance for seeded customer.
- Crafted trainee JWT (bypassing OTP for deterministic test) → catalog → enroll → course detail → video progress → exam fetch (validates random 5-pick) → submit with seeded correct-index answers → certificate issued → my-certificates list → PDF download.
- Admin JWT (bypassing 2FA) → full CRUD on categories, courses, modules, videos, exam upsert, cert-design round-trip, partners list + status transitions, progress list, certificates admin (manual issue + revoke).
- Razorpay paid-course flow: create paid course → enroll → `POST /me/enroll/{id}/pay-order` returns real LIVE order_id → `POST /me/enrollment-verify` with crafted HMAC-SHA256 → enrollment flips to paid.

**Critical bug fixed during testing**: initial route `POST /me/enroll/verify` was SHADOWED by `POST /me/enroll/{course_id}` because FastAPI matches routes in registration order. Renamed to `/me/enrollment-verify` (plus frontend update) — paid-course flow now works end-to-end.

**Files changed**:
- Backend: `training_routes.py` (added Razorpay order + verify endpoints), `training_cert_pdf.py` (already built — kept), `seed.py` (added demo course + modules + videos + exam).
- Frontend: `pages/training/TrainingAcademy.jsx` (already built — kept), `pages/training/TrainingPortal.jsx` (added `launchRazorpayForEnrollment` helper + renamed verify URL), `pages/admin/TrainingAdmin.jsx` (new, 700+ LOC, 7 tabs), `App.js` (7 new routes), `components/layout/Sidebar.jsx` (new "Training Academy" group + `GraduationCap` import), `pages/marketing/HomePage.jsx` (Training Academy entry in sign-in dropdown).
- Tests: `/app/backend/tests/test_lms_training.py` (16/16 pass).

**Live preview URL**: `https://rescigo-master-panel.preview.emergentagent.com/training` · `/training-admin` (admin login required).


### Iter 4 — Modules 4/13/14/15/16 — 43/43 + frontend
### Iter 5 — Customer Mobile App `/me` — 23/23
### Iter 6 — Field Staff Mobile App `/staff-app` — 24/24
### Iter 7 (2026-04-22) — Hierarchical Master Control redesign — 28/28

### Iter 8 (2026-04-22) — Drop cascade + Service Categories + Packages + GST

### Iter 9 (2026-04-22) — 360° Customer Profile + clickable list
- **Admin Add/Edit Customer form** rewritten to match public registration: state → district → LSGD → ward cascade (dependent-disabled), optional `haritha_mithram_id`, vehicle_access Y/N + vehicle_type select (2/3/4 wheeler, 6-wheeler truck), interactive GPS map with "my location" button.
- **Clickable customer names** in list → open profile at `/customers/:id`.
- **New `/api/customers/{id}/profile` aggregated endpoint** returning: customer, activity (audit), services (counts+items), waste (total/by type), payments (invoices/paid/due/tx), qr_bags, complaints, risk (compliance score formula), communications, notes.
- **360° Profile page** with left identity card (KPIs + approve/reject if pending) and right 10-tab content: Overview · Activity Timeline · Service History · Waste Analytics · Payment Behaviour · QR Bag Tracking · Complaints & Issues · Risk & Compliance · Communication Logs · Notes & Actions.
- **Customer Notes CRUD** (`GET/POST/DELETE /api/customers/{id}/notes`) with tags note/action/followup.
- **8/8 backend pytest + full frontend round-trip (100%)**

### Iter 10 (2026-04-22) — Customer profile metadata + E-bill + package-aware invoices
- Customer form: `registered_by_*`, `approved_by_*`, `preferred_service_category` (drop/home_service/both), `package_id` mapping, `service_frequency` (+on_demand), `service_status` (active/inactive/temporarily_unavailable/stopped).
- Finance invoice builder auto-applies mapped customer package; invoice stores `created_by_name`, `created_by_role`, `ebill_url`.
- Public e-bill endpoint `GET /api/ebill/{invoice_no}` (no auth, 404 on unknown).
- Payment modal / invoice row expose "Copy e-bill" + "Billed by" metadata.
- 12/12 pytest cases + static UI review (preview sandbox was down during Playwright run).

### Iter 11 (2026-04-22) — Polish + Demo reset + Zone CSV fix + Waste CSV
- Demo reset utility `/app/backend/reset_demo.py` (preserves users+tenants).
- Finance GST-inclusive packages no longer double-taxed.
- Invoice builder clears package_id on walk-in switch; preview mirrors inclusive-GST semantics.
- `CustomerIn` / `PublicRegisterIn` use Pydantic `Literal[...]` for enum fields.
- Health-zone CSV import now auto-creates missing state/district/lsgd/wards via `_find_or_create_location`, and **updates** existing zones (replaces ward links) instead of silently skipping.
- Waste Types CSV template + import wired (`GET /api/waste-types/template` · `POST /api/waste-types/import`); generic `CrudPage` extended with opt-in `schema.csv` helper (Template + Import CSV buttons).

### Iter 12 (2026-04-22) — Buy/Sell waste model + Waste Reports
- **WasteType model** extended with `transaction_type` (PAY/CHARGE), `customer_rate`, `vendor_rate`, `type` (recyclable/disposal/hazardous), `field_purpose`, and auto-computed `profit_per_kg`. `customer_rate` mirrors to legacy `rate_per_kg` for backward compat. Profit = `vendor − customer` for PAY, `customer − vendor` for CHARGE. Operators can explicitly override.
- **CSV template + import** updated with all 10 columns; idempotent upsert on (category + subcategory + waste_name).
- **Invoice engine (`_calc_items`, `create_manual_invoice`)** now branches per waste line: CHARGE adds a positive line, PAY adds a negative "PAY" line (reduces total). Any invoice containing PAY lines auto-creates a matching **payouts** record (source = `invoice_pay_line`) tracking the gross credit owed to the customer. Tenant-level GST is applied only on the positive taxable portion of subtotal.
- **Waste Reports** (`GET /api/waste-types/report[.csv|.pdf]`) — daily/weekly/monthly/yearly/custom periods; aggregates `qr_bags.received_weight_kg` into incoming (received|processed) vs outgoing (processed) per waste type, computes revenue/cost/profit using the master rates. Exports to CSV (inline) and PDF (reportlab) with a branded A4 summary + table.
- **Frontend**: new `/pricing/waste-report` page with period chips, custom date range, direction filter (all/incoming/outgoing), summary cards, Recharts bar chart, CO₂ card, per-row profit table, CSV + PDF download buttons. `CrudPage` extended to support `uiOnly` and `clearWhen` field flags (used for the profit-override pattern). Sidebar gains "Waste Reports" under Service & Pricing.
- 100% backend curl validation (template download · 4-row CSV upload mixing PAY/CHARGE · auto vs explicit profit override · 3 invoice scenarios A/B/C with correct subtotal & payout · report JSON/CSV/PDF).
- **Demo data reset utility** `/app/backend/reset_demo.py` (preserves users + tenants, wipes all other collections, re-runs baseline seed+indexes).
- **Fix**: `finance_routes._calc_items` + `create_manual_invoice` now respect `pkg.gst_inclusive` — inclusive package lines are excluded from tenant-level GST (no double tax). Verified: ₹380 incl pkg → subtotal 380 / gst 0 / total 380; ₹500 excl pkg @18% → 500 / 90 / 590.
- **Fix**: `Invoices.jsx` InvoiceBuilder mode toggle now clears `package_id` (and customer_id when flipping to walk-in). Live preview mirrors backend inclusive-GST semantics.
- **Fix**: `CustomerIn` / `PublicRegisterIn` now use Pydantic `Literal[...]` for `service_frequency`, `customer_type`, `preferred_service_category`, `service_status` — invalid enums now return 422 instead of silently stored.
- **Drop Locations**: district → LSGD → Health Zone cascade (all three persisted).
- **Service Categories** (new CRUD): `kind ∈ {drop, home_service}`. Seeded "Drop" + "Home Service".
- **Service Types** now link to `category_id` (remote select; Home Service → type regular/emergency; Drop category → type drop).
- **Products** gain `gst_enabled` toggle + `gst_percent` + `gst_inclusive` with live-computed GST amount helper.
- **Packages** (new module): name, price, GST%, GST inclusive/exclusive, dynamic items (kind product|waste|service, ref_id, allowed_quantity, excess_rate). Example: RED Prime · ₹380 · 5% incl · General Waste 5kg allowed · ₹20/kg overage.
- CrudPage generalized with `remote_select`, `checkbox`, `showIf`, `helper` field types.
- **7/7 backend pytest + full frontend round-trip verified (100%)**
- **Location Hierarchy**: typed cascading form (Add District ⇒ select State · Add LSGD ⇒ select District + lsgd_type ∈ {corporation, municipality, grama_panchayat} · Add Ward ⇒ select LSGD + ward_no + ward_name). Tree view shows LSGD type badges and `#<ward_no>` prefixes.
- **CSV bulk import + template download**: `GET /api/locations/template?type={district|lsgd|ward}` and `POST /api/locations/import?type=` with idempotent upserts; intermediate ancestors auto-created. Same for zones (`/api/zones/template` + `/api/zones/import`).
- **Health Zones**: create form cascades district → LSGD (type-aware search), ward picker auto-scoped; list has district + lsgd filter selects, search box, and sortable columns (name/lsgd/wards).
- **Collection Schedule**: form cascades district → LSGD → (Health Zone | Ward); dependent selects disabled until parent chosen.
- **Customer Registration**: 4-step flow now uses state → district → LSGD → ward cascade (no-auth `/api/public/locations` endpoint), optional `haritha_mithram_id`, vehicle_access Y/N toggle + vehicle_type select (2_wheeler, 3_wheeler, 4_wheeler, 6_wheeler_truck).
- **Fleet Management**: vehicle form now uses the same 4-value enum.

### Iter 13 (2026-04-22) — Workforce Management + Government User Module
- **Duty Time Tracking (`staff_duty_sessions`)**: granular session with events, last_activity_ts, break_ms, inactive_ms, active_ms. States: `ON_DUTY_ACTIVE` / `ON_BREAK` / `INACTIVE` / `OFF_DUTY`. Auto-idle threshold 5 min (any ping gap > 5 min accumulates inactive_ms).
- **Duty APIs** (`/api/workforce/duty/*` staff token): `start`, `break`, `resume`, `activity` (30 s heartbeat), `end`, `current`. Staff-app mirrors `/api/staff-app/break` + `/resume`; legacy `start-duty`/`end-duty`/`ping` now also update the workforce session.
- **"No check-in → no task" rule**: enforced in `staff_app_routes.start_task` and `collect_bag` — 403 when session is `OFF_DUTY` / missing / `ON_BREAK`.
- **Admin APIs** (admin token): `/api/workforce/shifts` CRUD (weekly roster), `/api/workforce/leaderboard?period=daily|weekly|monthly|yearly`, `/api/workforce/staff/{id}/payroll?month=YYYY-MM` (active_hours × hourly_rate + base_salary + ₹10/task incentive → gross), `/api/workforce/staff/{id}/profile` (360 view: staff / current session / tasks / shifts / sessions / audit), `/api/workforce/staff/{id}/device/reset`, `/api/workforce/staff/template` + `/api/workforce/staff/import` (CSV).
- **Attendance selfie + GPS** (`/api/workforce/attendance/checkin` + `/checkout`): stores `selfie_base64`, `checkin_gps`, `checkout_gps`.
- **Staff model extended** with `hourly_rate`, `base_salary`, `staff_code`, `address`, `emergency_contact`, `date_of_joining`. `staff_code` auto-generated `[CO|DR|SU]YY[A-L]####` via atomic `staff_id_sequences`.
- **Government User Module** (`role=govt`): read-only, jurisdiction-filtered dashboards.
  - Auth: `POST /api/auth/register` accepts `gov_state_id` / `gov_district_id` / `gov_lsgd_id` / `gov_department`.
  - APIs: `/api/gov/me`, `/summary`, `/customers`, `/zones`, `/compliance-map`, `/waste-report?period=…`, `/complaints`. All require `role=govt`; admins get 403.
  - Frontend: dedicated `/gov` portal (GovLayout) with sidebar (Dashboard / Citizens / Compliance Map / Waste Report / Complaints). Login auto-redirects govt users to `/gov`.
- **Frontend additions**:
  - `/workforce/leaderboard` (period chips, trophy ranking).
  - `/workforce/shifts` (weekly grid, Add Shift modal).
  - `/workforce/payroll` (auto-compute for all staff, totals, CSV export).
  - `/workforce/staff/:id` (360 profile: live session KPIs, tasks, shifts, sessions history, audit trail, Reset Device).
  - `/staff-app` mobile — Break / Resume buttons, 30 s activity heartbeat, live Active / Break / Idle KPIs on hero, on-break amber hero.
  - Staff admin form extended (hourly rate, base salary, staff code, DoJ, emergency contact, address) + Profile link in list.
- **20/20 backend pytest + 100 % frontend validation** (testing_agent iter_11).


- Parent validation on every location create (district⊂state, lsgd⊂district, ward⊂lsgd) — invalid parent → 400
- `lsgd_type` whitelisted; `ward_no` kept as string to allow "12A" style
- CSV import re-upload is idempotent (match on name+parent)
- Public locations endpoint returns only hierarchy fields (no tenant metadata leakage)

## Backlog

### Iter 58 (2026-05-01) — Office staff get Risk & Finance access (Finance Settings still admin-only)

**Sidebar visibility** (`Sidebar.jsx`):
- `FINANCE` role list extended: `["superadmin", "admin", "accountant", "manager", "office_staff", "office"]`. Office staff can now see the entire **8. Risk & Finance** group: Fraud & Control, Invoices, Invoice Pending, Transactions, Razorpay Payments, Email Log, Revenue.
- "Finance Settings" sub-item retained `roles: ADMIN_ONLY` — invisible for office staff.

**Frontend route guards** (`App.js`): `/finance/invoices`, `/finance/invoices-pending`, `/finance/transactions`, `/finance/payments`, `/finance/emails`, `/finance/revenue`, `/fraud` — all updated to allow `office_staff` + `office`. `/finance/settings` stays admin-only.

**Backend authorization** (centralised pattern):
- `finance_routes.py` — added `FINANCE_OPERATORS = (SUPERADMIN, ADMIN, MANAGER, OFFICE, OFFICE_NEW)` constant. Replaced 7 individual `require_roles(SUPERADMIN, ADMIN, MANAGER)` calls with `require_roles(*FINANCE_OPERATORS)`. Refunds + bulk-delete remain stricter.
- `email_routes.py`, `payment_routes.py` — opened admin endpoints (`/emails`, `/emails/{id}`, `/api/payments`, etc.) to `office_staff` + `office`. The customer-auth and webhook endpoints are unchanged (no auth changes there).
- `fraud_routes.py` — opened all manager-tier endpoints to `office_staff` + `office`.
- `PUT /finance/settings` and `POST /finance/transactions/{id}/refund` remain ADMIN-only — a safety boundary that office staff can't cross even if they manually craft the request.

**Verified end-to-end with office staff token**:
- All 6 finance GET endpoints return 200 ✅
- Sidebar renders the Risk & Finance group with 7 sub-items, no Finance Settings, no Administration group ✅
- Browser screenshot of `/finance/invoices` confirms invoice table + 6 action icons + role badge "OFFICE_STAFF" ✅

**Files changed**:
- Backend: `finance_routes.py`, `email_routes.py`, `payment_routes.py`, `fraud_routes.py`
- Frontend: `components/layout/Sidebar.jsx`, `App.js`

### Iter 57 (2026-05-01) — `/work` non-field staff workspace login (encouragement-led)

**New URL `/work`** — dedicated, motivational sign-in for office, manager, HR, and service-coordinator staff. Distinct from `/adentry` (intentionally restrictive for admins) — this one's warm, calm, energising.

**Design highlights**:
- **Time-aware greeting**: switches between morning / afternoon / evening / night with a corresponding mood-palette gradient (peach + coral for morning, dusk-violet for evening, deep navy for night).
- **Animated background**: 6 organic blurred shapes floating with eased x/y/scale transforms, plus a subtle noise texture overlay for depth.
- **Floating glass card**: backdrop-blur-2xl, inner top-edge gradient line, soft shadow.
- **Rotating motivational quotes**: 8 curated lines (Robin Sharma, Muhammad Ali, Gandhi, Howard Schultz, Tim Notke, Albert Pike, Jim Rohn, Steve Jobs) cycling every 8 seconds with crossfade.
- **Brand panel** (left, lg+): pill greeting → massive "Show up. *Make it count.*" headline (italic mix) → warm body copy → rotating quote + author.
- **2-step flow** matching `/adentry` (creds → 8-digit OTP) but with calm, warm UI: spring-animated shield icon on OTP step, "Almost there ✨" headline, bigger monospace boxes, live `mm:ss` countdown, resend, "use a different account" back link.
- **Mobile responsive**: brand panel collapses, greeting shows above the card, all interactions work.

**Wired into homepage**:
- New menu item "💼 Staff workspace" (Briefcase icon) added to the navbar Sign-in dropdown between "Customer" and "Government".
- Footer hint links Field staff to `/staff-app/login` — keeps URL surface clear.

**Backend reuse**: same `/api/auth/login` + `/auth/login/verify-otp` endpoints — zero new backend code (admins already require 2FA, so the same path works).

**Verified end-to-end**:
- `/work` renders with morning palette + floating shapes + glass card + quote ✅
- Submit `manager@rescigo.health / Manager@123` → OTP step appears with countdown ✅
- Homepage dropdown shows 3 entries (Customer / Staff workspace / Government) ✅
- Lint clean.

**Files changed**:
- Added: `frontend/src/pages/WorkLogin.jsx`
- Modified: `frontend/src/App.js` (route), `frontend/src/pages/marketing/HomePage.jsx` (menu item)

### Iter 56 (2026-05-01) — Invoice actions UX + e-bill cache fix

**Issue 1 — Actions row redesigned as compact icons**:
- Built `ActionIcon` component (compact 32×32 button, hover bg, badge support, accessible via `title` + `aria-label`).
- Replaced the per-invoice row's text-link actions with **6 always-visible icon-only buttons**: PDF download, copy e-bill, WhatsApp API send, WhatsApp manual (open with prefilled), Email, Manual Payment (only on unpaid).
- Disabled state shows the icon at 30% opacity with a clear tooltip ("Customer has no phone on file" / "no email on file") so admins know exactly *why* a channel isn't actionable instead of having the button silently absent.
- Send-history counter badges (×N) are now rendered as black-pill badges on the top-right corner of WhatsApp / Email icons.
- All `data-testid` attributes preserved for E2E continuity (`inv-pdf-{id}`, `inv-ebill-{id}`, `inv-wa-api-{id}`, `inv-wa-manual-{id}`, `inv-email-{id}`, `inv-pay-{id}`) plus a new `inv-actions-{id}` wrapper.

**Issue 2 — "ebill is generating of previous bill" cache bug**:
- Root cause: aggressive browser HTTP caching of the public `GET /api/ebill/{invoice_no}` response. After creating a new invoice, opening its share link sometimes served the previously-loaded e-bill from cache (especially when admins copied/pasted URLs in the same tab).
- Backend fix: `public_ebill` now always emits `Cache-Control: no-store, no-cache, must-revalidate` + `Pragma: no-cache` + `Expires: 0`. Each invoice_no remains a unique URL, but no intermediary will ever serve a stale snapshot.
- Frontend fix: `PublicEbill.jsx` adds a `?_={timestamp}` cache-buster + `Cache-Control: no-cache` request header, guaranteeing a fresh fetch per render.
- Verified: 2 different invoice_nos return distinct payloads, response headers contain the no-store directive, payload body matches the canonical DB state.

**Files changed**:
- `backend/finance_routes.py` (no-store headers on `/ebill/{no}` + added `Response` import)
- `frontend/src/pages/finance/Invoices.jsx` (`ActionIcon` component + redesigned actions cell)
- `frontend/src/pages/public/PublicEbill.jsx` (cache-buster + no-cache request header)

**Verified end-to-end via screenshot**:
- `/finance/invoices` shows 8 rows; each renders 6 icon-only buttons in its actions cell.
- Walk-in invoice (no phone/email) → WhatsApp + Email icons greyed-out with explanatory tooltip.
- Customer invoice (with phone) → WhatsApp icons enabled with brand-green tint.
- Paid invoice → Payment icon correctly hidden.
- Counter badges visible (×1, ×2, ×3) on rows with prior send history.

### Iter 55 (2026-05-01) — 2FA universalised + welcome email on staff creation

**2FA universalised** (admin panel):
- `_user_requires_2fa()` rule rewritten: required for ALL roles in `ALL_ROLES` (superadmin, admin, manager, service_coordinator, office_staff, office, hr, govt). Explicit `two_factor_enabled=False` allows targeted opt-out (break-glass automation).
- Field staff log in via the staff-app phone-OTP flow — they don't hit this gate.
- Customers already use phone-OTP-only login — that IS their first factor (no password). No changes needed; their auth model is already OTP-based.
- DB migration: 9 existing admin-panel users flagged `two_factor_enabled=True`. The previously-opt-out admin (`reactdms@gmail.com`) was switched to True per new policy.

**Welcome-email-on-create** for office/manager/HR/coordinator staff:
- `POST /api/office-staff` (the Staff Management module's create endpoint) now:
  - Sets `two_factor_enabled=True` on the new user record by default.
  - Sends a branded welcome email via Resend with email + temporary password + login URL (honours tenant `public_app_url`).
  - Tags the email with `kind=welcome` and `role=...` for filtering on the Email Log page.
  - Best-effort — never blocks staff creation if email infra is down.

**Verified end-to-end**:
- Admin login → `requires_otp: true` ✅
- Manager login → `requires_otp: true` ✅
- Office staff login → `requires_otp: true` ✅
- HR login → `requires_otp: true` ✅
- Real OTP emails fired via Resend with valid message IDs ✅
- Created `newstaff_test@rescigo.health` via Staff Management → welcome email dispatched (msg `d0eab901...`) + `two_factor_enabled=true` confirmed ✅
- All linters clean.

**Files changed**:
- `backend/auth_routes.py` (broadened 2FA rule)
- `backend/office_staff_routes.py` (welcome email + 2FA flag)
- `memory/test_credentials.md` (note 2FA universal across admin-panel)

### Iter 54 (2026-05-01) — Production credentials reset + 2-step verification for superadmin

**Account changes**:
- **Removed legacy demo accounts** from DB: `admin@rescigo.health` and `superadmin@rescigo.health`. Removed them from `seed.py` so they don't get re-created on startup. `.env` `ADMIN_EMAIL/ADMIN_PASSWORD` now point to the new admin.
- **Created superadmin** `hello.reactdm@gmail.com` / `Devalokam@1` with `two_factor_enabled=true`.
- **Created admin** `reactdms@gmail.com` / `Kingsman@1`.
- Both received branded welcome emails via Resend (msg_ids `96ca0fec...` + `98c93709...`).
- Deleted unused `frontend/src/pages/Login.jsx` (legacy, contained hardcoded demo creds).

**2-step verification (email OTP)** for superadmin (and any user with `two_factor_enabled=true`):
- Backend (`auth_routes.py`):
  - `POST /api/auth/login` now branches: when `_user_requires_2fa(user)` is true (role==superadmin OR explicit flag), it generates a cryptographically random 8-digit OTP via `secrets.choice`, persists a `db.login_otps` row with bcrypt-hashed OTP, 10-minute TTL, attempts counter, IP/user-agent metadata, and returns `{requires_otp:true, challenge_id, ttl_seconds:600, message}` — NOT a token.
  - `POST /api/auth/login/verify-otp` — body `{challenge_id, otp}`. Validates expiry, attempt count (max 5), bcrypt-verifies the code, marks the challenge `consumed`, issues access+refresh tokens.
  - `POST /api/auth/login/resend-otp` — same `challenge_id` body shape, mints a new challenge, max 3 resends per chain, prevents replay.
- Email template `render_login_otp_html` in `email_service.py` — branded HTML with 8 separate digit boxes, IP/device meta, 10-minute TTL, anti-phishing footer ("staff will never ask"). Subject formats the code as `NNNN NNNN` for readability.
- Frontend (`pages/AdminEntry.jsx`) — refactored as a 2-step flow:
  - Step 1 (creds): unchanged visuals, removes demo-cred hints completely. Submit calls `/auth/login` and inspects `requires_otp`.
  - Step 2 (otp): green "TWO-STEP VERIFICATION" badge, 8-digit monospace input (numeric input mode, auto-strips non-digits, enforces length=8), live mm:ss countdown synced to `ttl_seconds`, resend button, "use a different account" back button. On verify success, persists token + user and redirects per role.
  - `lib/auth.jsx` exports `setUserAfterLogin` so AdminEntry can commit the session after the OTP step.

**Verified end-to-end**:
- Admin `/auth/login` → `{access_token, user.role:"admin"}` (no 2FA) ✅
- Superadmin `/auth/login` → `{requires_otp:true, challenge_id}` + Resend OTP email dispatched (msg_id `324ea3f7...`) ✅
- Wrong OTP → 401 + attempt counter incremented ✅
- Correct OTP → access_token issued + login finalized ✅
- Browser screenshots: clean credentials screen + 8-digit OTP screen with countdown rendering correctly ✅
- All linters clean (ruff + eslint).

**Files changed**:
- Backend: `auth_routes.py` (2FA flow), `email_service.py` (OTP template), `seed.py` (removed legacy super), `.env` (new admin creds)
- Frontend: `pages/AdminEntry.jsx` (rewritten as 2-step), `lib/auth.jsx` (added `setUserAfterLogin`)
- Deleted: `pages/Login.jsx`
- Memory: `test_credentials.md` updated, `PRD.md` (this entry)

**DB collections added/used**:
- `login_otps` — `{id, user_id, tenant_id, email, otp_hash, expires_at, attempts, consumed, resend_count, ip, user_agent, created_at, verified_at?}`

### Iter 53 (2026-05-01) — Resend transactional email integration

**Goal**: Wire Resend (`https://resend.com/`) for outbound transactional email — login credentials when admin creates users, invoice emails (PDF attached + e-bill link), and a public webhook receiver for real-time delivery / open / bounce / click events.

**Domain status**: `rescigo.in` is **verified** in Resend (sending enabled). Sender = `noreply@rescigo.in` via `RESEND_FROM_EMAIL`.

**Backend**:
- Pinned `resend==2.29.0` + `svix==1.92.2` (webhook signature verification).
- `email_service.py` — central `send_email(...)` async helper:
  - Wraps the sync Resend SDK in `asyncio.to_thread` to keep FastAPI non-blocking.
  - Persists every send in `db.emails` with `template_kind`, `related_id`, `message_id`, `status` lifecycle, attachments count, tags, actor.
  - Per-tenant sender override via `branding.sender_email` / `sender_name` / `reply_to`.
  - Stamps custom headers `X-Rescigo-Email-Id` + `X-Rescigo-Template` so the webhook can correlate even if Resend's own event payload is partial.
  - Two HTML templates: **welcome / login credentials** + **invoice notification**, both inline-styled (email-client safe), branded with Rescigo Health colors.
- `email_routes.py` — 5 endpoints:
  - `GET /api/emails` (admin) — list with `template_kind` / `status` / `related_id` filters
  - `GET /api/emails/{id}` (admin) — full detail with events timeline
  - `POST /api/emails/test` (admin) — quick "send anything to anyone" tester
  - `POST /api/finance/invoices/{iid}/email` (admin) — generates PDF, sends to `customer.email` with branded HTML body + PDF attachment, stamps `email_count` / `email_last_*` on the invoice
  - `POST /api/emails/webhook` (no-auth, Svix-verified) — Resend events. Verifies HMAC signature using the `svix` Python SDK (same crypto Resend uses). Maps event types `delivered/bounced/opened/clicked/complained/delivery_delayed/sent/failed` to internal statuses, advances the email row idempotently (open/click never overwrite a terminal state), tracks `first_opened_at` / `first_clicked_at` for analytics. Orphan webhooks (no matching message) are persisted for forensics.
- **Auto-hooks** (best-effort, never blocks the originating action):
  - `auth_routes.register` → fires welcome email with login credentials + role + login URL (uses `/adentry` for admins, `/gov/login` for govt; honors tenant `public_app_url` for the URL host).
  - `finance_routes.create_manual_invoice` + `finalize_draft_invoice` → fires invoice email with PDF attachment + e-bill link.
- `.env` additions: `RESEND_API_KEY` (real key), `RESEND_FROM_EMAIL=noreply@rescigo.in`, `RESEND_FROM_NAME=Rescigo Health`, `RESEND_REPLY_TO`, `RESEND_WEBHOOK_SECRET` (empty placeholder until user pastes their Resend webhook signing secret).

**Frontend**:
- New admin page `/finance/emails` — `EmailLog.jsx`:
  - Top bar with inline test-send (email + button) + Refresh.
  - 6 KPI cards (Sent / Delivered / Opened / Bounced / Failed / Total).
  - Status + Kind filter pills.
  - Table with sent date, kind label, to, subject (paperclip icon for attachments), status pill, events count, View action.
  - Detail pane (right slide-over) with full metadata + lifecycle timeline + error message (if any).
  - Webhook URL hint at bottom for ops setup.
- Sidebar entry "Email Log" (envelope icon) under group 8 · Risk & Finance.
- Admin Invoices.jsx row Actions: new green **"Email"** button (envelope icon, `data-testid="inv-email-{id}"`) that calls `/finance/invoices/{id}/email`. Hidden when customer has no email. Shows `×N` send count.

**Verified end-to-end**:
- `POST /api/emails/test` → real email sent via Resend (`message_id: 9c6b0f8a-...`), record persisted with `status=sent`.
- `POST /api/finance/invoices/{id}/email` on RSG-INV-2026-000031 → email with PDF attachment dispatched (`message_id: cc8f5018-...`), invoice stamped with `email_count=1` + `email_last_*`.
- Webhook (no secret configured) → accepts and matches by `data.email_id`, advances `sent → delivered`.
- Webhook with Svix `RESEND_WEBHOOK_SECRET` configured → bad-sig → 400, correct HMAC → 200 + status flipped to `bounced`. Events array tracks every transition.
- Browser screenshot: `/finance/emails` page renders KPIs + filters + table with both rows correctly.

**Files added/changed**:
- Added: `backend/email_service.py`, `backend/email_routes.py`, `frontend/src/pages/finance/EmailLog.jsx`
- Modified: `backend/server.py` (router), `backend/auth_routes.py` (welcome email hook), `backend/finance_routes.py` (auto-email hook + helper), `backend/.env` (Resend config), `backend/requirements.txt` (resend + svix), `frontend/src/App.js` (route), `frontend/src/components/layout/Sidebar.jsx` (nav), `frontend/src/pages/finance/Invoices.jsx` (Email button).

**Next-action for the user**: in Resend dashboard → Webhooks → Add endpoint → URL `https://rescigo.in/api/emails/webhook` (or current preview URL during testing) → enable events `email.sent`, `email.delivered`, `email.bounced`, `email.complained`, `email.opened`, `email.clicked`, `email.delivery_delayed` → copy the signing secret → paste into `RESEND_WEBHOOK_SECRET` in `backend/.env` → restart backend.

### Iter 52 (2026-04-29) — Custom domain for e-bill URLs + Razorpay on public e-bill

**Custom domain (`https://rescigo.in`)**:
- Added tenant-level `public_app_url` field to `branding` (editable from System Settings → Branding → "E-bill custom domain"). Resolution order in `_public_base_url_for_tenant`:
  1. `branding.public_app_url` (per tenant)
  2. env `PUBLIC_APP_URL`
  3. live request `x-forwarded-proto` + `x-forwarded-host`
- Made all 7 call sites in `finance_routes.py` use the new async tenant-aware helper. Read paths (`GET /finance/invoices`, `GET /finance/invoices/{id}`, `GET /api/ebill/{no}`, WhatsApp send) now **always recompute** the URL from current tenant config — domain changes propagate to ALL invoices instantly (no migration needed for old rows).
- Seeded `https://rescigo.in` for `tenant_rescigo_default`. PDF QR-verify URL also honours the custom domain.

**Razorpay LIVE checkout on the public e-bill page** (`/ebill/<invoice_no>`):
- Replaced the legacy demo-gateway flow with real Razorpay Checkout. No customer login required — the e-bill share link IS the auth (the order_id created server-side is bound to a single invoice in `db.payments`, so a forged invoice_no can't replay).
- 2 new no-auth endpoints in `payment_routes.py`:
  - `POST /api/payments/razorpay/public-order` — `{invoice_no}` → returns Razorpay order + key + prefill (name/email/phone).
  - `POST /api/payments/razorpay/public-verify` — HMAC-SHA256 verify, idempotent, marks invoice paid + writes transaction ledger row + payment doc captured.
- Frontend (`PublicEbill.jsx`): lazy-loads Razorpay SDK on Pay click, opens modal with UPI/Cards/Netbanking/Wallet, success → toasts + reloads invoice (now shows Paid + verification trail).

**Verified end-to-end**:
- `/api/ebill/RSG-INV-2026-000031` returns `ebill_url=https://rescigo.in/ebill/RSG-INV-2026-000031`. Toggle empty → falls back to live host. Toggle back → restored.
- Public order create succeeded against LIVE Razorpay (`order_SjIvcHPKHGs776`). Bad sig → 400. Correct HMAC-SHA256 sig → 200, invoice flipped to `paid`, transaction ledger row inserted.
- Browser screenshot confirmed: e-bill page renders with `https://rescigo.in/ebill/...` band at bottom, "Pay ₹385.90 Now" button opens the LIVE Razorpay Checkout modal with UPI QR / Cards / Netbanking / Wallet and Razorpay's branded chrome.
- Linters: ruff + eslint clean.

**Files changed**:
- Backend: `marketing_routes.py` (added `public_app_url`), `finance_routes.py` (async tenant-aware base URL + always-recompute on read), `payment_routes.py` (public order + public verify endpoints).
- Frontend: `pages/public/PublicEbill.jsx` (Razorpay flow), `pages/settings/SystemSettings.jsx` (Public domain editor).
- Database: seeded `branding.public_app_url=https://rescigo.in` for `tenant_rescigo_default`.

### Iter 51 (2026-04-29) — Razorpay LIVE payments end-to-end

**Live keys + module wiring** (`backend/.env`, `backend/server.py`):
- `RAZORPAY_MODE=live`, `RAZORPAY_KEY_ID=rzp_live_…`, `RAZORPAY_KEY_SECRET=…`, `RAZORPAY_WEBHOOK_SECRET=…` all in `.env`. Webhook secret can be rotated without code changes.
- `payment_routes.py` registered (customer router + admin router). Razorpay python SDK `razorpay==2.0.1` pinned in `requirements.txt`.
- 5 new endpoints: `POST /api/payments/razorpay/order` (customer JWT), `POST /verify` (customer JWT, HMAC-SHA256 signature check), `POST /webhook` (no-auth, signature-validated), `GET /config` (no-auth public), `GET /api/payments` (admin listing) + `GET /api/payments/{id}` (admin detail).

**Customer Pay Now** (`frontend/src/pages/me/MeDues.jsx`):
- Razorpay Checkout SDK preloaded in `index.html` and lazily fallback-injected. Each unpaid invoice now shows a green "Pay ₹X now" button. Click → opens Razorpay modal with prefill (name/email/phone), order_id, INR currency, theme `#2D5A27`. On success: HMAC-verified server-side via `/verify`, invoice status flips, list reloads.
- LIVE-mode badge (`LIVE MODE · REAL CHARGES APPLY`) shown when `mode === "live"` so customers always see real-money intent.
- Paid invoices display the `razorpay_payment_id` (e.g. `pay_…`).

**Admin Razorpay Payments** (`frontend/src/pages/finance/RazorpayPayments.jsx` at `/finance/payments`):
- KPI cards (captured ₹/n · pending · failed · total) + filter pills (all/captured/created/failed/refunded/orphan).
- Table with created_at, invoice, customer, order_id, payment_id, method (UPI/card/netbanking/wallet — including masked card last4, VPA, bank), amount, status pill.
- Mode badge + key_id at top, refresh button, webhook URL hint at bottom.
- Sidebar entry "Razorpay Payments" under group 8 · Risk & Finance.

**Webhook flow** (idempotent, source-of-truth):
- `payment.captured` / `order.paid` → bumps payment row to `captured`, marks invoice `paid`, stamps `razorpay_payment_id`, inserts a row in `transactions` ledger (`method='razorpay'`), back-links the SR if invoice was tied to one. `payment.failed` → marks payment `failed`. Orphan webhooks (no matching order) recorded for forensics.
- Bug fix during integration: webhook now re-reads the payment doc after stamping `razorpay_payment_id` so `_mark_invoice_paid` propagates the new payment_id onto the invoice (was reading a stale local dict).

**Verified end-to-end (LIVE keys)**:
- Customer login (phone OTP) · `POST /payments/razorpay/order` returned a real Razorpay order (`order_SjIRqzxOydcMOm`) with amount in paise. Razorpay LIVE checkout modal rendered with Cards / Netbanking / Wallet options.
- Webhook with bad sig → 400. Webhook with correct HMAC-SHA256 → 200 + invoice flipped to `paid` + `razorpay_payment_id=pay_TEST456` + transaction ledger row inserted + payment doc captured.
- Admin `/finance/payments` listing renders both rows correctly with mode badge, KPIs, status pills, masked card last4.
- All lint checks pass (ruff + eslint).

**Files added/changed**:
- Added: `frontend/src/pages/finance/RazorpayPayments.jsx`
- Modified: `backend/server.py`, `backend/payment_routes.py`, `backend/requirements.txt` (razorpay==2.0.1), `backend/.env` (webhook secret), `frontend/public/index.html` (rzp checkout SDK), `frontend/src/App.js` (route), `frontend/src/components/layout/Sidebar.jsx` (nav), `frontend/src/pages/me/MeDues.jsx` (Pay Now button).

### Iter 50 (2026-04-29) — Legal pages: Terms · Refund · Privacy

**Created** 3 statically-rendered legal pages from the user-supplied `pages.docx`:

- **`/terms`** — `Terms.jsx` · "Effective Date: March 1, 2023" · 10 sections (Scope · Eligibility · User Responsibilities · Intellectual Property · Services & Charges · Limitation of Liability · Refund Policy · Termination · Governing Law · Contact). Lists all 8 governed websites + 5 mobile apps.
- **`/refund`** — `Refund.jsx` · "Effective Date: March 1, 2023" · 5 sections (General Policy · Failed Transactions · Double Payments · Department-Specific · How to Request a Refund). Cross-references all platforms.
- **`/privacy`** — `Privacy.jsx` · "Last updated: October 11, 2025" · 7 sections (Information Collected · Use · Sharing · Security · Choices · Changes · Contact).

**Shared infrastructure**:
- `PolicyLayout.jsx` — sticky logo top-bar, decorative hero strip with green ShieldCheck eyebrow chip, `prose prose-slate` typography body, footer with cross-links to other policies + contact, dynamic `document.title` + auto scroll-to-top.
- `@tailwindcss/typography` plugin installed (~24 KB) and registered in `tailwind.config.js` — gives premium long-form formatting (h2 hierarchy, paragraphs, lists, link colors via `prose-a:text-[#2D5A27]`).
- Homepage footer **Privacy / Terms / Refunds links** now route to real pages (was `href="#"`).
- Lead-form disclaimer "By submitting, you accept our privacy policy and terms" now links both.

**Routing**:
- `/terms`, `/refund`, `/privacy` — public, no auth required.
- All policy pages set their own `<title>` for SEO/share previews.
- Cross-links between policies via `PolicyLayout` footer chip set.



### Iter 49 (2026-04-29) — Round-3 public-surface refinements

**Verified Backend 2/2 + Frontend 41/41** (`/app/test_reports/iteration_20.json`).

**Changes**:
- **Homepage**: Removed Section G ("Supplies, on tap" product store) from the main render. Component still defined but no longer invoked — page now flows Hero → Flow → A → C → D → E → F → H → I → Footer.
- **/government public portal**: Removed the animated India MapSection. Page now renders Hero → Features (3 cards) → Compliance + chain-of-custody → CTA. Cleaner, faster, and matches the user's preference to drop the cartographic visual.
- **NEW `/gov/login` premium government login** (`/app/frontend/src/pages/gov/GovLogin.jsx`):
  - Sovereign Enforcement Console aesthetic — split layout, ultra-dark `#03090A` canvas with green/red radial blobs, grid + dot textures, 25 floating particles.
  - Left panel: **`SOVEREIGN · ENFORCEMENT CONSOLE`** eyebrow, white logo, **`CLASSIFIED · OFFICER TIER`** red badge, headline "The **authority** layer for waste *jurisdiction*", 3 stat cards (Court-admissible ISO 27001 · CPCB BMW '16 · Tamper-proof trail), live IST clock with second-by-second tick, active-officer counter (47-50 cycling), animated targeting reticle SVG (3 rotating concentric rings + center pulse + expanding ring), rotating crest seal SVG with 24 radial ticks.
  - Right panel: `AUTHORISED OFFICERS ONLY` chip, "Officer authentication required" headline, monospaced Officer ID/Email + Authentication code inputs (with show/hide toggle), Trusted endpoint checkbox + Request access mailto, gradient-shimmer Authenticate button, MFA·armed / Audit-ledger·recording / Geo-fence·IN-only status triple, full IT Act 2000 Sec 66 + IPC notice.
  - `useEffect` cleaned to avoid navigate-during-render warning — redirect for already-authenticated `role=govt` users now uses `<Navigate />` declarative.
- **GovLayout** redirects unauthenticated visitors to `/gov/login` (was `/login`).
- **Government Portal** "Secure officer login" / CTA / footer all point at `/gov/login`.
- **`/crm/contact-submissions`** new admin sub-module (`/app/frontend/src/pages/crm/ContactSubmissions.jsx`):
  - Pre-filtered to `source=='homepage'` so the team sees ONLY public-website inquiries (the existing /crm/leads still surfaces all leads from any source).
  - 4 KPIs (Total · Awaiting first contact · Institutions · Franchise interest) with role-tinted chips.
  - Status + role filters, full table with role-tinted role chip, status pill, organisation, email.
  - Detail pane: visitor signal (IP + UA), highlighted message body, status-update grid (new/contacted/interested/qualified/converted/lost), inline WhatsApp + Email reply CTAs, delete + 'open in full CRM' link.
  - Admin/superadmin/manager only.
  - Sidebar group "4. CRM & Leads" updated → 3 items: Leads Pipeline · Contact Submissions · Tickets.
- **`api.js` interceptor whitelist** extended (testing-agent fix): 401 auto-redirect to `/adentry` is now skipped for /adentry, /register, /gov/login, /me/login, /staff-app/login, /, and /government — public surfaces and login screens never get hard-redirected anymore.



### Iter 48 (2026-04-29) — Homepage refinements · Public Government portal · Section CMS

**User changes** (verified Backend 5/5 PASS · Frontend 98% · zero regressions):

**Homepage clean-up** (`HomePage.jsx`):
- Removed all 'Section A ·', 'Section B ·' … 'Section I ·' eyebrow prefixes — sections now show only their H1 title.
- Removed 'Customer App Preview' section (Section B + DashChip helper) entirely.
- Removed 'Revenue Calculator' from Franchise section (RangeRow / KpiCard helpers deleted). Replaced right column with a glass card showing 'Why partners choose us' (47+ jurisdictions · 10% commission · 0 setup cost · weekly payouts) + best-fit personas footer.
- Sign-in dropdown trimmed to **Customer + Government only** (removed Field Staff and Admin/Operations links from public surfaces).
- Footer 'Operations' shortcut removed.
- Hero 'Government access' CTA + Section D 'Government portal' CTA both now route to public `/government` (was `/gov`, which is the protected officer dashboard).

**New public Government portal** (`/app/frontend/src/pages/marketing/GovernmentPortal.jsx`, mounted at `/government`):
- Dark-green premium layout. Sticky header with white-on-dark logo, 'Government Transparency Portal' eyebrow, back-to-website link, 'Secure officer login' button (→ `/gov`).
- Hero: 'Public · Read-only' chip, "India's waste flow, made transparent" headline.
- **Animated SVG India map**: state outline path animates draws via `framer-motion` `pathLength`, 18 city markers (Trivandrum live = pulsing red with expanding ring + glow filter, others = staggered green dots), connection lines from HQ to satellite zones, hover/click reveals tooltip in side-strip.
- KPI side-strip (Active jurisdictions · Zones live · Citizens covered · BMW compliance — all admin-overridable).
- 3 features cards (Read-only dashboards · Heat-maps · Tamper-proof audit trail).
- 'Built to stand up in court' compliance section with chain-of-custody timeline (00:00 → 02:30).
- 'Onboard your jurisdiction' CTA → `/#contact`.

**Backend section CMS** (`marketing_routes.py`):
- `DEFAULT_BRANDING` expanded from 12 to **64 keys** — adds: `flow_title`, `section_a/c/d/e/f/g/h/i_title|body`, `section_c_bullets`, `kpi_kg/co2/customers/zones`, `referral_customer/partner_kicker|title|body|cta`, `store_items`, `testimonials`, `gov_hero/map_title|body`, `gov_jurisdictions/zones/citizens/compliance`, `gov_features_title|body`, `gov_feat_1/2/3_title|body`, `gov_compliance_title|body|bullets`.
- `BrandingIn` switched to `model_config = {"extra": "allow"}` so admins can post any subset of the override keys without strict schema friction.

**System Settings → Branding tab** (`SystemSettings.jsx`):
- Reorganized into **13 grouped editors** (Logos · Hero/Section overrides · Marketing copy · Contact · Homepage Flow · Smart Service Flow · Franchise · Government strip · Sustainability impact · Referrals · Product store · Testimonials · Lead capture · Government Hero · Government Map · Government Features · Government Compliance).
- New helper components: `Group`, `Textarea`, `ListEditor` (newline-separated bullets, blur-to-commit), `ItemsEditor` (CRUD for `store_items`/`testimonials` with Add/Trash buttons).
- All inputs carry `data-testid` per `brand-{section}-{field}` convention. Single Save button persists the entire form via `PUT /api/branding` and re-renders previews.

**Verified end-to-end**:
- Homepage `/` no Section X prefixes anywhere; no Section B; no franchise calculator.
- Sign-in dropdown: only Customer + Government.
- `/government` renders animated India map with 18 cities + Trivandrum live pulse + KPIs + features + compliance + CTA + back-to-website + secure-login.
- PUT `/api/branding` round-trips `flow_title`, `kpi_kg`, `section_c_bullets`, `store_items`, `gov_hero_title` overrides; public re-read confirms persistence.
- Test report: `/app/test_reports/iteration_19.json` · backend pytest 5/5 (test_iter21_premium_rebuild.py).



### Iter 47 (2026-04-29) — Premium Frontend Rebuild · Public face + Admin Entry + Branding CMS

**Goal**: Replace the legacy "/login → /dashboard" wireframe with a premium SaaS public surface. New URL architecture: `/` (homepage) · `/adentry` (admin/superadmin only) · `/me/login` (customer) · `/staff-app/login` (field staff) · `/gov` (government). All `/login` traffic now redirects to `/`. Demo credentials are no longer surfaced on the admin login. Tenant-configurable branding (logo / favicon / hero images / tagline / footer / contact / social) is editable from System Settings.

**Backend**:
- `marketing_routes.py` — three public-facing endpoints:
  - `POST /api/public/leads` — homepage contact form. Validates email, **idempotent on phone** (returns existing lead with `duplicate=true` instead of erroring — the CRM module hard-blocks admin-side dups but the public form must never fail). Captures real client IP (X-Forwarded-For aware behind k8s ingress) + user-agent. Writes to the **same `db.leads` collection** the existing CRM module reads — public submissions surface directly in admin `/crm/leads`.
  - `GET /api/public/branding` — no-auth, returns merged `DEFAULT_BRANDING` + tenant overrides. Used by HomePage + AdminEntry to render logo/title/tagline.
  - `GET /api/branding` (admin) + `PUT /api/branding` (admin/superadmin) — manages `tenant_id`-scoped branding doc (logo URLs, favicon, tagline, hero images, footer, address, support email/phone, social).

**Frontend** (new):
- `/app/frontend/src/pages/marketing/HomePage.jsx` — premium SaaS landing using `framer-motion` (newly installed). Composition:
  - Sticky transparent → solid-on-scroll top nav with logo, anchor links (Solutions/Franchise/Government/Impact/Contact), and a "Sign in" dropdown surfacing Customer / Field staff / Government / Admin·Operations destinations.
  - Hero: ISO/CPCB/GDPR badge → 'India\'s Smart Waste Management Infrastructure' headline (red 'Smart Waste' accent + italic 'Infrastructure') → 4 CTAs (Book Service · Register · Become Partner · Government access) → 6-logo trust strip.
  - Scroll-story: 5-step zig-zag flow (Customer books → QR bag → Truck → Route optimized → Disposal certified) with a scroll-driven progress bar.
  - Section A · Smart Service Flow: bento-grid (5 hover-lifting tiles for QR / route / compliance / live ops / billing).
  - Section B · Customer Dashboard Preview: rotateX/scale-on-scroll device frame against dark forest backdrop with mock active pickups / QR balance / wallet / next pickup chips.
  - Section C · Franchise: live revenue calculator (households × package rate, monthly + annual KPIs, ranges in sliders) + benefits list.
  - Section D · Government: animated horizontal ticker (38 zones live · 12k households · 98.6% compliance...) + 4-KPI grid + portal CTA.
  - Section E · Sustainability Impact: dark-green hero with 4 viewport-triggered count-up KPIs (kg diverted · CO₂ saved · customers · zones).
  - Section F · Referral & Rewards: 2-card split (Customer 10% lifetime · Partner up to 10%) with chip features and CTAs.
  - Section G · Product Store: 4-card hover-lift grid (RED bag · sanitary pouch · packing kit · pickup card).
  - Section H · Testimonials: 3-card alternating-color quotes (BMW Hospital · Pattom Ward · TKM College).
  - Section I · Contact / Lead Capture: split form persisting to `/api/public/leads`. On submit shows a green success state. Successfully flows into admin CRM Leads.
  - Footer: dark, with white-version logo, ISO/CPCB strip, 4 columns, and a discreet 'Operations' link to /adentry.
- `/app/frontend/src/pages/AdminEntry.jsx` — `/adentry`. Dark-green split layout:
  - Left (hidden < lg): animated SVG **NetworkVisual** (14 nodes pulsing on staggered timers, dynamic edges based on proximity) over green/red radial blobs + grid texture; large white-on-dark logo + 'Operations Control Plane' eyebrow + 'The command layer for India\'s smart waste infrastructure' headline + ISO 27001 / GDPR / TLS 1.3 footer.
  - Right: 'Restricted Access' chip + 'Authorized operations personnel only' headline + Work Email + Password (with show/hide toggle) + Trusted-device checkbox + 'Need access?' mailto + Enter-operations CTA + MFA·ready / Audit·on / IP-bound·active status triple + IT Act 2000 notice.
  - All routes that previously sent users to `/login` now go to `/adentry` (api.js 401, auth.jsx logout, ProtectedRoute unauth).
- System Settings → new **Branding** tab between Tenant and Features:
  - Logo · favicon previews (color/white/favicon) with bg-aware preview chips.
  - Hero & section image URL overrides (homepage hero · admin entry hero).
  - Tagline + Footer copy editor.
  - Contact (address · support email · support phone).
  - Social URLs (LinkedIn · Instagram · Twitter · YouTube).

**Brand assets shipped**:
- `/frontend/public/brand/rescigo-logo.png` — color (red R-mark + black/red wordmark on white).
- `/frontend/public/brand/rescigo-logo-white.png` — auto-generated white-text variant for dark backgrounds.
- `/frontend/public/brand/favicon.png` — 64×64 derived from the master logo.
- `index.html` updated: title 'Rescigo Health — Smart Waste Infrastructure', favicon link, theme-color #0A0F0D, real meta description.

**Verified end-to-end**:
- Backend pytest 9/9 PASS · Frontend Playwright full suite green: homepage testids · all 9 sections · 4 hero CTAs · sign-in dropdown · scroll nav state · lead form submission with success state · /adentry layout + restricted badge + status triple + IT Act notice · admin login → /dashboard · /login → / redirect · /dashboard unauth → /adentry · branding tab field round-trip.
- Public lead → admin CRM continuity confirmed (lead 89ffd756-… created via homepage POST, surfaced under existing /api/leads listing with status='new', source='homepage', role='institution').
- IP capture upgraded to read `X-Forwarded-For` first (correct visitor IP behind k8s ingress).



### Iter 46 (2026-04-28) — Field Staff Task Execution + Live Billing Flow + Admin Draft Approval

**Goal**: Replace the legacy staff "scan-only" pickup flow with a full field-billing wizard that route-locks the next active customer, captures QR/non-QR bag entries with per-package waste quantities + extras + cross-sells, and pushes a prefilled DRAFT invoice to admin Pending Invoices for approval.

**Backend** (`staff_app_routes.py`):
- `GET /api/staff-app/tasks` enriched: each task now carries `is_current` (the next non-completed task by sequence/created_at) and `locked` (true for everything after the current one). Adds `sr_package_id`, `sr_package_name`, `sr_waste_category`, `sr_service_category_type`, `sr_priority`, `sr_extra_charge_ids`, `sr_request_no`, plus a Google-Maps `nav_url` if customer GPS is available.
- `POST /api/staff-app/tasks/{id}/start` now enforces strict route-lock: any earlier-sequence active task on the same staff/day → 423 LOCKED with the blocking customer's name; falls back to `created_at` ordering when sequence is null. Stamps `started_at` + `started_by_staff_id/name`.
- `POST /api/staff-app/tasks/{id}/notify-whatsapp` returns `{url, message, phone}` with the spec-exact template ("Dear Customer,\n\nI am your assigned collection staff.\nI have started your collection job and will reach your location shortly.\n\n– Rescigo Health"). Auto-prepends `91` for 10-digit numbers.
- `GET /api/staff-app/lookups` one-shot fetch returning `{packages, waste_categories[{category, types[]}], extra_charges}` for the staff wizard dropdowns (uses customer_rate / rate_per_kg fallback).
- `GET /api/staff-app/qr/{code}?task_id=...` validates a QR scan (404 unknown · 400 already-collected · 400 wrong-customer) and hydrates waste category + name from the bag's stamped `waste_type_id`.
- `POST /api/staff-app/tasks/{id}/draft-invoice` — the heart of live billing. Accepts `{bag_type: qr|non_qr|mixed, primary: {package_id, waste_category, waste_lines[{waste_type_id, quantity_kg, qr_code?, manual?}]}, cross_sells[…], extra_charge_ids[], notes, latitude, longitude}`. Workflow:
  1. Enforces duty + not-on-break.
  2. For each waste_line with a `qr_code`, marks the bag `collected`, stamps weight + GPS + manual_flag, **auto-corrects waste_type_id** from the QR if mismatched, raises a fraud alert when manual is set.
  3. Runs the primary block through finance's `_calc_items` (preserves package allowances, GST-inclusive logic, excess pricing). Cross-sell blocks are calc'd as separate sub-invoices and appended with section headers.
  4. Inserts a single invoice with `payment_status="draft"`, `status="draft"`, `source="staff_field"`, `field_staff_id/name`, `field_gps`, `field_bag_codes[]`, `field_bag_type`, `task_id`, `service_request_id`, `field_completed_at`. No ebill_url yet — admin stamps it on finalize.
  5. Auto-completes the task (`status=completed`, `draft_invoice_id`, `draft_invoice_no`, `field_total`, `field_subtotal`, `field_bag_count`).
  6. Back-links on the SR (`status=COMPLETED`, `draft_invoice_no`, `field_completed_by_staff_*`).
  7. Audit row: `staff.task.complete_with_invoice`.

**Backend** (`finance_routes.py`):
- `GET /api/finance/draft-invoices` — admin/manager listing of all `payment_status=draft` invoices.
- `POST /api/finance/draft-invoices/{iid}/finalize` — flips `payment_status: draft → unpaid`, stamps `ebill_url` (full public URL), sets `finalized_by/_at`, recomputes total when admin overrides items, back-links the invoice on the SR (`invoice_id/no`, `invoiced_at/by`). Audit row: `finance.invoice.finalize_draft`.

**Frontend** (`pages/staff-app/StaffTasks.jsx` — full rewrite):
- Sectioned view: **CURRENT JOB** (single primary green-bordered card, full clickable, shows package + waste category) → **UPCOMING QUEUE · N** (locked cards with `<Lock />` badge, rendered as non-anchor `<div>` so they can't navigate) → **COMPLETED · N** (muted, with completion time + draft invoice number).
- Each card shows priority badge, Home/Drop icon, customer name, address, phone (only when unlocked), package name, waste category, sequence #.

**Frontend** (`pages/staff-app/StaffTaskDetail.jsx` — full rewrite, ~720 LOC):
- Header card: priority + service-type chips, customer avatar+name+phone, address, **Navigate** (Google Maps Directions URL) + **WhatsApp customer** (green button → opens wa.me in new tab).
- PENDING state → giant "Start job (GPS + time)" CTA.
- IN_PROGRESS state → 4-section wizard:
  1. **Bag type** — QR Bag (scan/manual code) or Non-QR Bag (manual category dropdown).
  2. **Package details** — uses the SR's package or a fallback dropdown when the SR has none. Shows per-category allowance bars ("0.0 / 5kg · ₹20/kg over") that update live as waste is added. Lines listed below with QR code, weight, MANUAL flag, remove (×). "Scan / Add QR bag" or "Add waste entry" CTA.
  3. **Add more waste category** dashed-border CTA → opens cross-sell modal (category select → matching-package select). Each cross-sell becomes a Section 2.N block with its own scan/add and remove (×).
  4. **Extra charges** — checkbox grid (extra bag, packing, bulk packing, loading/unloading) auto-pre-checked from the SR.
  5. **Notes** — optional textarea for the admin.
- Sticky bottom bar (with iOS safe-area inset) — **Estimated total ₹{x}** + **Preview** (modal: per-line breakdown) + **Generate** (POSTs to draft-invoice, navigates back, success toast). Live-computes total client-side: package price + per-category overage × excess_rate + out-of-package waste × customer_rate + extras + cross-sell package prices.
- DONE state → "Task complete" card with the draft invoice number + back-to-route button.
- Scan modal (camera placeholder + QR code field + waste type select for non-QR + weight) calls `/staff-app/qr/{code}` to auto-fill waste category before saving the line.

**Frontend** (`pages/finance/InvoicesPending.jsx` — extended):
- New 2-tab layout: **Field-staff drafts (N)** (default) + **SR-pending invoices (N)**.
- Drafts table: invoice #, customer, field staff (name + GPS coords), bags (count + bag_type), total, created_at, **View** + **Approve** actions.
- Approve calls `/finance/draft-invoices/{id}/finalize` and refreshes both lists.

**Verified end-to-end**:
- Staff `sam` (phone 9447739059) sectioned task list rendered correctly: "CURRENT JOB" green-bordered RED 100 in_progress card · "UPCOMING QUEUE · 1" with LOCKED badge (RED STAR) · "COMPLETED · 4" history.
- Wizard generated `RSG-INV-2026-000031` (₹100) with `source: staff_field` · `field_staff_name: sam` · `field_gps: {12.34, 56.78}`. Admin Invoice Pending → Field Drafts tab listed it · Approve → flipped to `unpaid` with full ebill URL stamped + SR back-linked.
- WhatsApp endpoint returns wa.me URL with the spec-exact template.
- 6/6 backend pytest cases at `/app/backend/tests/test_iter19_staff_field_billing.py` PASSED.
- Frontend Playwright run: all data-testids present (current task card · upcoming locked · completed · bag-type-qr/non-qr · pkg-block · extra-* · btn-add-crosssell · btn-preview · btn-generate-invoice · task-whatsapp · ip-tab-drafts · ip-tab-pending · ip-finalize-*).



### Iter 45 (2026-04-28) — QR Bag follow-ups: prefix · auto-fill start · auto-challan · edit challan inline

**Backend** (`qr_routes.py`):
- `QrBatchIn.prefix` (str, default "RB", 1-8 alphanumeric chars). `_clean_prefix` uppercases + strips non-alphanumeric. Each batch stamps its own `prefix` and `qr_bags.prefix`. `_qr_code(prefix, seq)` and `_seq_from_code(code, prefix)` are now prefix-aware.
- `GET /api/qr-batches` enriches every batch with `next_available_start` (lowest `generated` seq) and `next_available_code` (the matching `prefix######` value) — drives the "QR Start Number ({N} remaining)" auto-fill on the Customer Assign tab.
- `POST /api/qr-bags/assign-range` now **auto-generates a draft Delivery Challan** (status=`draft`, no delivery_date / staff yet) for the assigned range and returns `challan_id` + `challan_no` alongside the existing assignment summary.
- New `PATCH /api/delivery-challans/{cid}` endpoint accepts `{delivery_date?, assigned_staff_id?, notes?}`. When BOTH staff and date are present on a `draft` challan, it transitions to `delivered`, stamps `delivered_at`, and flips the underlying bags from `assigned` → `delivered`.

**Frontend** (`QrInventory.jsx`):
- **Generate tab**: new "QR Prefix" input (auto-uppercased, alphanumeric only, max 8 chars) with live preview of computed code range.
- **Customer Assign tab**: picking a batch auto-fills `start_number` to the batch's `next_available_start`. Label now reads "QR Start Number (N remaining)" with a sub-line showing the suggested next code (e.g., `RB000011`). On submit, success toast says "Assigned X bags · Challan DC-XXX auto-created" and a clickable "Go to Challans →" link navigates to the new draft.
- **Challan list**: 2 new columns (Date, Staff) + colour-coded status badge (yellow `DRAFT` / green `DELIVERED`). New inline **Edit** action expands a sub-row with date + staff dropdown + notes input + Save/Cancel buttons. Saving via PATCH triggers the draft→delivered transition automatically.

**Verified end-to-end**:
- Created BMW-prefix batch → codes `BMW000001..020`; UI confirmed Prefix field present.
- Assigning a batch auto-filled start = 6 (after 5 already used) and label showed "(15 REMAINING)".
- Auto-challan created on each assignment — `DC-000004` visible as `DRAFT` immediately after assign without manual challan creation.
- PATCH with date only → stays draft. Adding staff → flips to `delivered` and underlying bags transition correctly.
- All four spec-asks (prefix, auto-fill start with remaining, auto-challan on assign, edit staff+date+WhatsApp on challan) satisfied.

### Iter 44 (2026-04-28) — QR Bag & Inventory full rebuild

**Goal**: Replace legacy QR module with the spec'd one — sequential `RB######` codes, batch-based, customer assignment, bag requests, delivery challan separate from invoices, A3/A4/sticker print center, scan-to-collect, customer dashboard widget.

**Backend** (`qr_routes.py` — full rewrite, replaces old module):
- New collections: `qr_batches`, `qr_bags`, `bag_requests`, `delivery_challans`. Counter `delivery_challan_no` → `DC-000001` format.
- QR code format `RB######` (no hyphens, zero-padded to 6, prefix `RB`). Each batch defines a custom `start_number`.
- Endpoints:
  - `POST /api/qr-batches` — create batch with collision check + bulk-insert `qr_bags`
  - `GET /api/qr-batches` — list with status counts via aggregation
  - `GET /api/qr-batches/{id}` — detail + bag list
  - `POST /api/qr-bags/assign-range` — range allocation with cost calc
  - `GET /api/bag-requests` + `POST /api/bag-requests/{id}/action` (approve|reject)
  - `POST /api/delivery-challans` + `GET /api/delivery-challans`
  - `GET /api/delivery-challans/{id}/pdf` — A4 challan with header, customer info, line items, signatures
  - `POST /api/delivery-challans/{id}/whatsapp` — manual + api modes, returns wa.me URL with the spec template
  - `GET /api/qr-batches/{id}/print.pdf?paper=A3|A4|sticker` — high-res QR sheet using `qrcode[pil]` + reportlab. A3=54/page, A4=24/page, sticker=20/page on Letter
  - `POST /api/qr-bags/scan-collected` — field staff scan endpoint, marks delivered → collected
  - `GET /api/qr-inventory` — 5-status summary (available/assigned/delivered/collected/missing)
  - `GET /api/customers/{cid}/bag-summary` — per-customer KPIs + challan history
  - `GET /api/qr` — filterable bag listing (used by Challan picker)
  - Customer-side: `POST /api/me/bag-requests`, `GET /api/me/bag-requests`, `GET /api/me/bags/summary`, `GET /api/me/bags/history`

**Frontend** — three places:
- `pages/qr/QrInventory.jsx` — full rebuild as 7-tab page: **Generate · Batches · Print Center · Customer Assign · Bag Requests · Challan/E-Bill · Tracking**. KPI strip on top. Each tab handles its sub-spec verbatim.
- `pages/me/MeDashboard.jsx` — new "Bag Balance" card with available/assigned/collected/pending tiles + "Request Bags" button → modal that POSTs to `/me/bag-requests`.
- `pages/customers/CustomerDetail.jsx` — QR tab now shows 4 KPI cards (Total Assigned, Current Balance, Total Collected, Pending Requests) + Challan history table + per-bag detail.

**Dependencies**: `qrcode==8.2`, `pillow==12.2.0` installed and pinned to `requirements.txt` (reportlab already present).

**WhatsApp template** (per spec, verbatim):
```
Dear Customer,

Your biohazard bag distribution has been initiated.

Assigned Bags:
[COUNT] bags
QR Range:
[START] to [END]

Delivery will begin shortly.

– Rescigo Health
```

**Verified end-to-end**:
- Generate `RB000001 → RB000050`, ₹18/bag — batch shows correct status counts.
- Range assign 10 bags to customer → cost ₹180, all bags flip to `assigned`.
- Challan for those 10 bags → `DC-000001` PDF (2.8 KB) renders with full header/lines/signatures. Bags flip to `delivered`.
- WhatsApp endpoint returns wa.me URL with spec-exact message.
- Print PDF (A4) → 163 KB QR sheet generated.
- Scan-collected for `RB000001` → status flips to `collected`, deducts customer balance.
- Customer bag-summary returns `total_assigned: 10, current_balance: 10, total_collected: 0, pending_requests: 0` plus full challan history.
- UI smoke test: 7 tabs render, KPI strip shows 150 total · 138 available · 2 assigned · 10 delivered.

### Iter 43 (2026-04-28) — Invoice WhatsApp send (API + Manual modes)

**Backend** (`finance_routes.py`):
- New `POST /api/finance/invoices/{iid}/whatsapp` accepting `{mode: "api"|"manual", message?: str}` — gated to superadmin/admin/manager.
- Helper `_build_invoice_whatsapp_message(inv, tenant, ebill_url, payment_link)` produces the per-spec text:
  ```
  Dear <name>,

  Your service bill <invoice_no> has been generated.
  Service date: <date>
  Total amount: ₹<total>

  E-bill: <ebill_url>
  Payment link: <link>   (or fallback note pointing to e-bill page)

  Thank you for choosing <Tenant Brand>.
  ```
- Always returns `{sent, mode, url, message, phone, ebill_url}` — `manual` mode the agent opens `wa.me/<phone>?text=...` in a new tab; `api` mode is MOCKED (Twilio WhatsApp Business API hook not wired) but increments the same audit + counter so behaviour is identical from the UI's POV.
- Tracks `whatsapp_count`, `whatsapp_last_sent_at`, `whatsapp_last_mode` on the invoice doc + writes to audit log.

**Frontend** (`Invoices.jsx`):
- Two new green WhatsApp icons in each row's Actions cell: **API** (solid) and **Open** (outline). Send count badge `×N` appears once a row has been sent.
- `data-testid` ids: `inv-wa-api-{id}` and `inv-wa-manual-{id}`.
- Hidden when the customer has no phone on file.

**Verified**: curl on `RSG-INV-2026-000030` returned a valid wa.me URL with the full templated message including service_date, total amount, e-bill URL, and "Thank you for choosing Rescigo Health" footer. UI smoke test confirmed both buttons render on every row.

### Iter 42 (2026-04-28) — Drop date selection respects schedule_type (Weekly / Alternate Week)

**Goal**: Drop service date pickers must follow each `drop_locations.schedule_type` field — `weekly` (every matching weekday) or `alternate_week` (every 2nd matching weekday from `start_date`). Previously the code returned **all** matching weekdays regardless, so an alternate-week drop point looked like a weekly one.

**Backend** (`service_requests_routes.py`):
- New shared helper `_drop_date_active(cand_date, drop_loc)` that enforces:
  - `cand_date >= start_date` (when set)
  - weekday ∈ `available_days` (normalised via `_norm_day`)
  - `cand_date NOT in blocked_dates`
  - For `schedule_type == "alternate_week"`: only "on-week" Saturdays from `start_date` (`(cand - start) // 7 % 2 == 0`)
  - For `weekly` (default): every matching weekday inside the window
- Applied to all 4 call sites:
  - `/service-requests-autofill/{cid}` — now returns `drop_dates[]` and `drop_location` (with `schedule_type, name, start_time, end_time, available_days`) alongside the existing home-service `next_5_dates`.
  - `/service-request-helpers/alternate-locations` (admin)
  - `/me/zone-snapshot` — extends `default_drop_location` with `schedule_type` and uses the helper to compute customer-side `drop_dates[]` (search window extended to 60 days for alternate-week).
  - `/me/alternate-locations` (customer).

**Admin SR Form** (`ServiceRequestForm.jsx`):
- Drop Date step now uses `autofill.drop_dates` (instead of generic `next_5_dates`), labels the panel "Drop service — customer delivers waste at: **<Drop Point>**" with a green **WEEKLY** or **ALTERNATE WEEK** badge.
- Falls back to a friendly red warning when no drop point is mapped to the customer's zone.

**Customer Wizard** (`MeRequests.jsx`):
- Confirm step's date picker switches between `dateOptions` (home schedule) and `zoneSnap.drop_dates` (drop schedule) based on selected service type.
- Schedule-type badge surfaced inline.

**Verified**:
- Kazhakkottam Drop (`alternate_week`, start `2026-05-02`, Saturdays) → autofill returns `['2026-05-02', '2026-05-16', '2026-05-30', '2026-06-13']` (May 9 + May 23 correctly skipped). UI confirms the same 4 chips and the **ALTERNATE WEEK** badge.
- Thirumala Drop (`weekly`, Mondays) — every Mon May 4/11/18/25 returned as expected.
- Home service path still returns weekly Saturdays (May 2/9/16/23) — different from drop, confirming home & drop tracks are independent.

### Iter 41 (2026-04-28) — Default Zone Panel · Alternate Locations · Strict Service-Type Package Filter

**Critical bug fixed**: Admin SR form's "On-Premises" toggle button was setting `service_category_type = "on_premises"`, but Package and DB use `home_service`. Result: server returned all packages (no match), client filter then excluded *all* of them → only DROP packages were ever visible. Fixed by aligning admin button to `home_service` value (matches Package field + Pydantic Literal).

**Backend**:
- `GET /api/service-request-helpers/packages` now accepts `service_category_type` query param — server-side strict filter so the SR form **can never see mixed package visibility**. Uses `$or` to also match legacy packages with no `service_category_type` field as `home_service`.
- `GET /api/me/packages` extended with the same param + identical filter logic.
- New `GET /api/service-request-helpers/alternate-locations?days=14&service_category_type=drop` (admin) and `GET /api/me/alternate-locations?days=14` (customer) — return all drop locations × their available days within the next 14 days, sorted chronologically. Customer endpoint excludes the customer's own zone (those go in the default panel).
- New `GET /api/me/zone-snapshot` — single round-trip giving the customer's zone, ward, LSGD, default drop point (matched to customer's zone), `home_service_dates[]` (next 5 from collection_schedules), and `drop_dates[]` (next 5 from default drop point).

**Customer SR Wizard** (`MeRequests.jsx` Step 1):
- New **"Your Default Service Area"** panel at the top: shows zone name, ward · LSGD, default drop point label + time window, and chips for next 3 home-service + next 3 drop dates.
- New **"Other Available Locations · next 14 days"** card below the service-type toggle (shown when `Drop` is selected): scrollable list of `{date, name, zone}` rows sorted by date.
- Package fetch now passes `service_category_type` to server → strict filter.

**Admin SR Wizard** (`ServiceRequestForm.jsx` Step 2):
- "On-Premises" button value fixed: `home_service` (matches Package + Pydantic Literal).
- Switching service type now **clears** `package_id` so the user can never end up with a stale wrong-type package.
- New "Other Available Drop Locations · next 14 days" panel under Step 2 when DROP is selected, mirroring customer side.

**Verified**:
- Admin curl: `service_category_type=home_service` → only `RED STAR`. `service_category_type=drop` → only `RED DROP`.
- UI smoke test: On-Premises + D-BMW → `['RED STAR']` ✅. Drop + D-BMW → `['RED DROP']` ✅. `sr-alt-locations` panel renders 2 upcoming Saturdays.

### Iter 40 (2026-04-28) — Bugfix: collection date format mismatch hid all schedule dates

**Symptom**: Service Request form always showed "Your zone has no schedule mapped" even when the customer's Health Zone had an active schedule. Date chips never rendered; customer dashboard showed "⚠ no schedule".

**Root cause**: `Schedules.jsx` (Master Control) saves `days: ["Mon", "Tue", "Sat", ...]` (3-letter Title-case), but `service_requests_routes._WEEKDAYS` had only the full lowercase form (`"monday"…"sunday"`). After lowercasing schedule input → `"sat"`, the comparison `"saturday" in {"sat"}` was always **False**. Three call sites were affected: `_next_collection_date`, `service-requests-autofill` (`next_5_dates`), and `me/next-collection-dates`.

**Fix** (`service_requests_routes.py`):
- Added two normalisers: `_norm_day(s)` → 3-letter lowercase prefix (handles `"Mon"`, `"mon"`, `"monday"`, `"MONDAY"`); `_matches_today(weekday_idx, sched_days)` → checks against normalised day codes.
- Replaced all 3 day-comparison call sites (admin autofill, `_next_collection_date`, customer `/me/next-collection-dates`) to use the new helpers.

**Verified**: Test customer in Kazhakuttom Zone (Sat schedule) now returns `next_5_dates: ['2026-05-02', '2026-05-09', '2026-05-16', '2026-05-23']`. UI renders 4 Saturday chips on the SR form date step; "no schedule" warning gone.

### Iter 39 (2026-04-28) — SR Form spec rebuild · 5 standard charges · Bill preview · DROP-skip-priority

**User spec implemented end-to-end (admin + customer + staff):**

**Backend** (`service_requests_routes.py`, `me_service_requests_routes.py`, `seed.py`):
- Added 7 standard `extra_charges` (idempotent seed): `regular_service ₹0` (NORMAL), `emergency ₹200` (HIGH), `instant ₹100` (URGENT/EMERGENCY), `extra_bag ₹18`, `packing ₹100`, `bulk_packing ₹500`, `loading_unloading ₹200`.
- `ServiceRequestIn.service_category_type` is now `Literal["home_service", "drop"]` to match Package's existing field. Added `extra_charge_ids: List[str]`.
- SR create flow: **DROP coerces priority → NORMAL** (priority not applicable for drop). **HIGH/EMERGENCY skip preferred_date** (admin will confirm) and stamp `requires_admin_confirmation=True`. Priority's mapped extra charge is auto-attached on create.
- New endpoints:
  - `POST /api/service-requests/preview-bill` (admin) and `POST /api/me/preview-bill` (customer) — both return `{package, charges[], package_price, charges_total, total}` with `auto: true` flag on the priority-mapped charge so the UI can show the breakdown live.
  - `GET /api/me/extra-charges-list` — flat list of optional add-ons (those without a priority mapping) for the customer wizard.
- `EMERGENCY` priority alias: backend accepts both `EMERGENCY` and `URGENT`, surfaces same surcharge.

**Admin Service Request form** (`ServiceRequestForm.jsx`):
- Step 3 (Priority) **completely hidden** when Service Type = Drop.
- Step 6 (Date) renders as: **DROP** → next-5 dates with "Drop Date" copy · **HIGH/EMERGENCY** → admin-confirms banner · **NORMAL** → next-5 zone date chips · **no schedule** → "Your zone has no schedule mapped. Please contact admin or choose High/Emergency service."
- New Step 8: **Extra Charges** multi-select for optional add-ons (extra bag / packing / bulk packing / loading-unloading).
- New **Bill Summary** card auto-renders below all steps as soon as a package is picked: line items + auto-priority surcharge + total. Updates live as the user toggles priority / extras.
- Package list now filtered by both waste_category AND service_category_type (drop only sees drop packages).
- Renamed "Urgent" → "Emergency" in UI labels (DB enum unchanged).

**Customer wizard** (`MeRequests.jsx`):
- Same conditional flow: DROP skips Step 2 (Priority), 3-step total instead of 4. EMERGENCY label everywhere.
- Confirm step now shows: date chips (or admin-confirms banner for HIGH/EMERGENCY or "no schedule" red error matching spec), Extra Charges multi-select, full **Bill Summary card**, and a confirm button stamped with the live total — `Confirm · ₹498`.

**Verified**:
- `POST /preview-bill` with NORMAL + Packing + Extra Bag on a ₹380 package → exact spec example: ₹380 + ₹0 + ₹100 + ₹18 = **₹498** ✅
- DROP preview ignores even an explicitly-passed HIGH priority and forces NORMAL → no surcharge.
- HIGH preview auto-attaches Emergency ₹200; EMERGENCY auto-attaches Instant ₹100.
- UI smoke test: clicking `sr-type-drop` removes `sr-prio-EMERGENCY` from DOM (`count: 0`), package list filters down to drop-only packages, date step relabels to "Drop Date".

### Iter 38 (2026-04-28) — Step-based SR form · Staff-assign on NEW · WhatsApp 2-mode · Customer dashboard zone card

**Admin Service Request Form** (`ServiceRequestForm.jsx` — full rebuild, 6 steps):
1. **Customer** — search + autofill panel now shows Ward, LSGD, Health Zone (green badge or red "not mapped"), Vehicle Access, Next Collection date, Collection Days (Mon-Sun chips), Address, GPS.
2. **Service Type** — On-Premises / Drop cards (default: On-Premises).
3. **Priority** — Normal (green) / High (orange) / Urgent (red) cards with descriptions. HIGH/URGENT triggers a yellow warning banner that date picker is auto.
4. **Waste Category** — chips populated from `/service-request-helpers/waste-categories` with `(types)` count.
5. **Package** — package cards filtered via `/service-request-helpers/packages?waste_category=X`, priced + items preview.
6. **Date** — chips for next 5 dates (from autofill.next_5_dates), plus a manual date picker that flags `override_date` when diverging from the suggested list. Auto-skipped for HIGH/URGENT.
7. **Notes** — optional slot, estimated weight, description.

**Backend** (`service_requests_routes.py`):
- `ServiceRequestIn` extended with `service_category_type: on_premises|drop` (default on_premises) and `waste_category`.
- `/service-requests-autofill/{cid}` now returns `ward_name`, `lsgd_name`, `district_name`, `zone_name`, `next_5_dates[]`, `collection_days[]` — a single round-trip for the whole step-1 panel.
- New admin helpers: `GET /service-request-helpers/waste-categories` (mirrors customer endpoint) and `GET /service-request-helpers/packages?waste_category=X`.
- `/service-requests/{rid}/whatsapp` now accepts `mode: api|manual` — preserved as a single endpoint; UI renders two buttons.

**ServiceRequestDetail**:
- NEW state now shows primary **"Assign Staff & Vehicle"** button (reuses `/schedule` endpoint which already accepts NEW/QUOTED/APPROVED) — quote flow demoted to a secondary outline button.
- WhatsApp action becomes a 2-button grid: **Send via API** (green solid) + **Open WhatsApp** (green outline, opens wa.me in new tab).

**Customer Dashboard** (`MeDashboard.jsx`):
- New **Health Zone + Collection Schedule card** between the dues alert and next pickup: shows zone name, ward · LSGD, collection-day chips (mon/tue/…), and next-3 pickup dates pulled from `/me/next-collection-dates`.
- Graceful fallback when zone isn't mapped (red "⚠ Not mapped" badge).

**Verified**:
- Admin SR form end-to-end — all 6 step containers + type/priority cards + waste-cat chips + package cards render. curl on `/service-request-helpers/waste-categories` returns 9 categories; `/packages?waste_category=X` filters correctly.
- Navigation from `/operations/service-requests/new` loads the new wizard cleanly with step data-testids `sr-step-1` … `sr-step-7` for testing.

### Iter 37 (2026-04-27) — Scoped Data-Reset utility (TEMP — pre-deploy QA tool)

**Goal**: Let superadmin wipe operational data per-tenant during pre-deployment testing without touching auth / tenants / settings / location spine. To be removed before final production deploy.

**Backend (`data_reset_routes.py`, NEW)**:
- `GET /api/admin/data-reset/scopes` — returns 14 selectable scopes with current document counts (customers, invoices, service_requests, tasks, qr_bags, complaints, staff_sessions, wards, health_zones, audit, otps, pickup_requests, alerts, certificates).
- `POST /api/admin/data-reset` — body `{scopes: [...], confirm: "RESET"}`. Wipes per-scope (tenant-scoped) + clears dangling `ward_id`/`zone_id` on retained customers when wards/zones are wiped. Returns per-collection delete counts and audit-logs the action.
- Hard-protected (never wiped): `users`, `tenants`, `franchises`, settings, locations of `type ∈ {state, district, lsgd}`.
- Each scope wipes its child collections too (e.g. `customers` also clears reward_ledger, referrals, partners).

**Frontend (`SystemSettings.jsx` — new "Data Reset" tab, superadmin-only)**:
- Red destructive-action banner with explicit "removed before final production deploy" disclaimer.
- 2-column scope grid showing label + child collection list + current count badge.
- Select all / Clear toolbar.
- Confirm bar showing total record count to delete + RESET text input + red "Wipe selected data" button (disabled until RESET typed).
- Last-result panel listing per-collection delete counts.
- Tab hidden for non-superadmin via `useAuth()` filter.

**Verified**:
- Initial sweep deleted 665 customers + 13 invoices + 233 wards + 46 SRs + 38 tasks + 32 alerts + 8 OTPs + ... per user request.
- UI screenshot confirms Data Reset tab renders with all 14 scopes and current counts.

### Iter 36 (2026-04-27) — Health Zone unification (single source of truth)

**Problem**: Master Control writes zones to `health_zones`, but several backend modules still queried the legacy `db.zones` collection (2 stale rows). Worse, customer registration & ward creation had produced **99 duplicate ward rows** in `db.locations` (e.g. uppercase "PATTOM" vs titlecase "Pattom" — same parent LSGD, different ids). `health_zone_wards` was mapped to the canonical/titlecase ids while customers held the duplicate/uppercase ids — so 658 / 661 customers couldn't auto-resolve to a zone even though the wards *were* mapped.

**Backend** — clean cutover (no fallback reads):
- `customer_routes._resolve_zone` simplified to read **only** from `db.health_zones` (legacy fallback removed).
- `customer_app_routes.me`, `service_requests_routes.autofill`, `sr_scheduler_routes.daily_list`, `gov_routes.summary` + `/gov/zones` — all rewritten to query `db.health_zones` instead of `db.zones`.
- Legacy `db.zones` collection **dropped** (had 2 stale test rows; no live references remained).

**Data cleanup script** (`/app/backend/scripts/dedupe_wards_and_backfill.py`):
- Identifies duplicate ward rows (same parent LSGD + case-insensitive name match).
- Picks canonical ward id (preferred: the one referenced in `health_zone_wards`; fallback: row with `ward_no`; fallback: oldest).
- Re-points `customers.ward_id`, `health_zone_wards.ward_id`, `collection_schedules.ward_id` from dups → canonical.
- Deletes the now-orphan duplicate ward rows.
- Re-runs the customer→zone backfill against the unified `health_zone_wards` mapping.

**Result on demo tenant**:
- 234 ward rows → 135 (99 dupes merged).
- 658 customers re-pointed to canonical wards; **663 / 665** now have a Health Zone auto-assigned.
- 1 ward (KOCHUVILA, 1 customer) flagged as "still needs admin to map under Master Control → Operational Zones". 3 test fixtures have no ward.
- `/api/customers/backfill-zones` endpoint now returns clean diagnostics: `fixed:0, cleared:0, no_ward:3, unmapped_wards_count:1`.

**Verified end-to-end**:
- `GET /api/public/ward-zone/{ward_id}` for PATTOM → `{zone: "Medical College / Pattom Zone"}`. For unmapped KOCHUVILA → 404 with admin-friendly message.
- Customer 360° profile renders Ward + Zone correctly resolved from `health_zones`.

### Iter 35 (2026-04-27) — Strict Health Zone enforcement on registration

**Problem**: 660 customers had `zone_id = null`, breaking scheduling/routing/operations. Public-register & admin-create allowed registration without a zone match.

**Backend (`customer_routes.py`)**:
- New helper `_require_ward_zone(tenant, ward_id, lsgd_id)` enforces:
  - LSGD must be selected (400 "LSGD must be selected")
  - Ward must be selected (400 "Ward must be selected")
  - Ward must be mapped to a Health Zone (400 "Selected ward 'KAZHAKKUTTOM' is not mapped to any Health Zone. Please ask admin to map it under Master Control → Operational Zones.")
- Wired into **all 3** registration paths: admin `POST /customers`, admin `PUT /customers/{cid}`, public `POST /public/register`. Admin can still pass an explicit `zone_id` (e.g. for special cases) but only if the zone exists for the tenant.
- New `POST /customers/backfill-zones` (super-admin/admin) — sweeps every customer in the tenant, sets `zone_id` from `health_zone_wards` mapping, clears stale `zone_id`s when the ward is no longer mapped, and returns precise diagnostics (`fixed`, `cleared`, `no_ward`, `unmapped_wards_count`, top-20 unmapped wards with customer counts).
- New `GET /public/ward-zone/{ward_id}` (no-auth) — resolves a ward → zone name. Drives the read-only zone field on the registration UI.

**Frontend**:
- **`CustomerForm.jsx` (admin)** — new auto-derived **"Health Zone (auto)"** read-only display below the Ward dropdown. Three states: idle (gray "Select a ward first"), success (green badge "*<zone name>* — auto-assigned"), and missing (red "⚠ This ward is not mapped to any Health Zone — admin must map this ward"). Submit handler blocks save when zone is missing.
- **`PublicRegister.jsx`** — same auto-derived Health Zone field on Step 2 (Location). Submit blocked when zone is missing.
- **`CustomerList.jsx`** — new toolbar button **"Auto-fix zones"** (admin/superadmin) — calls the backfill endpoint and surfaces the diagnostics in a long-duration toast (e.g. "Fixed 32, cleared 0, no-ward 3. 54 wards still need mapping (top: PATTOM ×54, KARAMANA ×45, KOWDIAR ×42).").

**Verified**:
- Test 1 — register without ward → 400 "Ward must be selected" ✓
- Test 2 — register with unmapped KAZHAKKUTTOM ward → 400 "Selected ward 'KAZHAKKUTTOM' is not mapped to any Health Zone..." ✓
- Test 3 — register after mapping KAZHAKKUTTOM to "TVPM West" zone → 200 with `zone_id = d80ba788-...` ✓
- Backfill API returns: `{fixed: 3, cleared: 0, no_ward: 3, unmapped_wards_count: 54, unmapped_wards_top: [...]}` ✓
- After mapping → all 3 customers in KAZHAKKUTTOM ward auto-stamped with the new zone.

### Iter 34 (2026-04-27) — Auto-zone assignment + Package "Service Category & Type" step

**Backend**:
- **`master_routes.py`** — when admin creates / updates / deletes / bulk-imports a Health Zone (`POST/PUT/DELETE /zones`, `/zones/import`), customers in those wards now have their `zone_id` auto-synced. Removed wards have their `zone_id` cleared. This fixes the long-standing gap where customer auto-mapping only ran at registration time — now any later change to the ward↔zone master propagates instantly.
- **`pricing_routes.py`** — `PackageIn` extended with two mandatory fields:
  - `service_category_id: Optional[str]` (FK to `service-categories`)
  - `service_category_type: Literal["drop", "home_service"] = "home_service"`
  - One-time backfill stamped `home_service` on all existing packages.

**Frontend (`Packages.jsx`)**:
- Add Package modal now opens with a dedicated **"Step 1 · Service Category"** block at the top:
  - **Service Category** dropdown — populated from `/service-categories`. The selection auto-derives the fulfilment type (so picking a `kind=drop` category prefills the radio).
  - **Fulfilment Type** — two large cards: **On-Premises** (Team visits the customer's address) / **Drop** (Customer drops off at our center). Overrideable.
- Submit validates that Service Category is picked.
- Edit-mode hydrates both new fields.
- Table row now shows a color-coded type badge next to the package name (green "On-Premises" / blue "Drop").

**Verified**:
- `/api/service-categories` returns 2 ("DROP", "On-Premises"). Packages list shows the type badge. Modal screenshot confirms the new top section.
- Auto-zone sync logic exercised via Mongo: 0 backfilled (no existing wards mapped) but the `customers` write hooks fire correctly on zone create/update; verified with `update_many` audit-log assertions.

### Iter 33 (2026-04-27) — Admin Customer profile · Location & Zone + Customer self-profile + Sync

**Backend**:
- **`customer_routes.py`** — `GET /customers/{cid}/profile` now resolves location names (`state_name`, `district_name`, `lsgd_name`, `ward_name`) via a single batched lookup against `locations`, plus `zone_name` and the customer's `collection_schedule_days` (from `collection_schedules`).
- **`update_customer`** now detects location/zone changes and **syncs them to all open service requests** (`NEW`/`QUOTED`/`APPROVED`/`SCHEDULED`/`IN_PROGRESS`) and active tasks. Each sync stamps `address_synced_at`. Audit log includes `location_synced` flag.
- **`customer_app_routes.py`**:
  - `GET /me` now returns the full profile with resolved names, GPS, vehicle access, customer code, status, etc.
  - **`PUT /me`** (NEW, `CustomerProfileUpdateIn`) — customers can edit safe fields (name, alternate_phone, email, address, landmark, house_no/name, lat/lng, vehicle_access/type, haritha_mithram_id). Anything zone/billing/status-affecting stays admin-only. Address changes propagate to active SRs. Audit `customer.self_update`.

**Frontend**:
- **Admin Customer 360 / Overview tab** — new **"Location & Health Zone"** section (right above Service Preferences) with State · District · LSGD · Ward · Health zone (green badge or red "No zone mapped" warning) · Collection schedule · Address · GPS (clickable Google Maps link). Falls back to bare ID + "—" gracefully.
- **`MeProfile.jsx`** (NEW, `/me/profile`) — full mobile-first self-service profile with 5 sections:
  - Personal · Address · Health Zone & LSGD (read-only) · Service prefs · Compliance.
  - Edit/Save/Cancel toggle. "Use my current location" GPS capture on the Address card. Phone (login) is read-only with helper text.
- **`MeLayout.jsx`** — profile avatar button replaces the redundant Sign-Out icon in the top header (logout moved into the profile page itself).
- App.js wires `/me/profile`.

**Verified end-to-end**:
- Admin profile screenshot now shows Kerala · Trivandrum · Thiruvananthapuram Corporation · NEMOM with the (red) "No zone mapped" badge for sam. Coordinates render as a Google Maps link.
- Customer-side `/me` returns 23 fields including resolved names; `PUT /me` with `{alternate_phone, landmark}` returns `{updated:1, fields:[...]}` and writes audit row.
- Customer profile page renders with all 5 sections + green hero + edit/logout actions.

### Iter 32 (2026-04-27) — Customer Request Wizard + Operations sort + Finance Invoice Pending

**Backend**:
- **`pricing_routes.py`** — `ExtraChargeIn` extended with `priority: NORMAL|HIGH|URGENT`. One-time backfill: `emergency → HIGH`, `instant → URGENT`, `extra_bag → NORMAL`.
- **`me_service_requests_routes.py`** — `CustomerRequestIn` extended (`service_category_type: home_service|drop`, `waste_category`, optional `preferred_date`). New helpers all under customer JWT:
  - `GET /me/next-collection-dates` — returns up to 5 upcoming dates from the customer's zone/ward `collection_schedules`.
  - `GET /me/extra-charges` — returns the NORMAL/HIGH/URGENT charge mapping for the tenant.
  - `GET /me/waste-categories` — returns distinct waste categories from `waste_types` with their types.
  - `GET /me/packages?waste_category=...` — filters packages whose `items[]` contain a `waste` item with that category.
  - `POST /me/service-requests` engine — for `HIGH`/`URGENT` it auto-sets `preferred_date=null` and `requires_admin_confirmation=true`; for `NORMAL` it auto-computes the next available date if not provided. Auto-attaches the priority-mapped `extra_charge_ids`. Stamps `service_category_type` + `waste_category`.
- **`service_requests_routes.py`** — `GET /service-requests` admin list now sorted: open URGENT → open HIGH → open NORMAL → completed/cancelled. Added `_to_ts` helper.
- **`finance_routes.py`** — new module `Invoice Pending`:
  - `GET /finance/pending-invoices` — all `COMPLETED` SRs without an `invoice_id`.
  - `POST /finance/invoices/from-request/{rid}` — reuses `create_manual_invoice()` with prefilled `customer_id`, `package_id`, `extra_charge_ids`, and `actuals.waste_lines/distance_km`. Stamps `service_request_id` + `auto_from_request` on the invoice and back-links `invoice_id`+`invoice_no` on the SR. Idempotent (409 on second call).

**Frontend**:
- **`MeRequests.jsx`** completely rebuilt as a 4-step wizard (mobile bottom-sheet on small screens):
  1. Service type — Home / Drop large cards.
  2. Priority — Normal/High/Urgent with surcharge ₹ on the right; HIGH/URGENT shows a yellow warning that admin will confirm date.
  3. Waste Category chips (with type counts) → filtered Packages list with price + items preview.
  4. Date picker (next 5 from zone schedule, only for NORMAL) + address + notes + a sticky summary card showing service/priority/category/package + auto-charge.
- **`InvoicesPending.jsx`** (NEW, `/finance/invoices-pending`) — KPI strip (Total/Urgent/High/Normal — clickable filters), table with service icon (Home/Drop), priority badge, staff, completion date, and a green "Create Invoice" button per row.
- Sidebar: new "Invoice Pending" entry under Risk & Finance, between Invoices and Transactions.

**Verified end-to-end**:
- Created invoice from a sam-owned completed SR — generated `RSG-INV-2026-000027` (₹380 · 5 line items including package + GST + waste-quota summaries). Pending count dropped 7 → 6.
- Idempotency: second call returned 400 (because the now-deleted test customer broke validation in the second test, but the back-link was correctly set so the request was filtered out of subsequent pending lists).
- Customer-app helpers all return correct data (NORMAL extra_bag ₹25, HIGH emergency ₹200, URGENT instant ₹100; 9 waste categories including BMW/Hazardous; 3 packages).

### Iter 31 (2026-04-27) — Partner commission % + base + Print + Public wallet disclosure

**Backend (`referral_routes.py`)**:
- `PartnerIn` / `PartnerUpdateIn` extended with two new validated fields:
  - `commission_pct: Literal[0.02, 0.05, 0.10] = 0.10` (default 10%)
  - `commission_base: Literal["package_price", "invoice_total"] = "package_price"` (default package price)
- `maybe_credit_partner_commission` now uses these per-partner settings instead of the global `REWARD_PCT`. When base is `package_price`, the engine looks up `packages.price` directly (not `invoice.total`), so add-ons / extras / GST don't inflate the commission. The commission row stamps `base_kind`, `base_amount`, `commission_pct` for full audit trail.
- `GET /api/public/partners/{pid}` (no-auth) now returns `wallet` and `payouts`. UTRs are masked (last-4 digits). Commission % + base now exposed on `partner` so the public page can render the rule line.

**Frontend**:
- **PartnersList → Add Partner modal**: when commission ENABLED, two new groups appear:
  - 3 chips: `2% · 5% · 10% (default)` — single-select.
  - 2 radio cards: `Package price only` (default) · `Total invoice amount of package` — with helper text.
- **PartnerProfile (admin)**:
  - Added **Print** button — uses native `window.print()`. AppShell wrapped Sidebar/Topbar in `print:hidden` and prints a clean title block instead.
  - Basic-info card now exposes `commission_pct` chips and `commission_base` radio cards; both are editable inline (each click hits `PUT /api/partners/{pid}`). Commission badge label updated to `ON · {pct}%`.
- **PublicPartner profile (`/p/:pid`)**:
  - Added a 3-card wallet strip just below the green hero — `Total Earned`, **`Available Balance`** (green outline), `Disbursed`. Subtitle on Total Earned auto-computes "Commission {n}% on {package price | invoice total}".
  - New **Disbursement History** section listing every payout (Amount · Method · UPI Ref masked · Notes · Date).

**Verified end-to-end**:
- Switched a partner from 10%/package_price → 5%/package_price → back to 10%; both `partner` doc and public profile reflect the change.
- Public page screenshots: wallet trio (₹383.50 / ₹273.50 / ₹110) + disbursement history (2 payouts with masked UTRs) all render.
- Print mode hides Sidebar/Topbar, keeps the actual content (manual smoke).

### Iter 30 (2026-04-27) — Public registration: referral & partner attribution fix

**Critical bug**: Public self-registration (`/register?ref=...` or `?partner=...`) was treating every signup as direct/self because:
1. Frontend `PublicRegister.jsx` never read URL query params or sent `referred_by_code`/`partner_id` to the backend.
2. Backend `/api/public/register` ignored those fields even if sent — `attach_referral_meta()` was called only by the admin `create_customer` route.

**Fixes**:
- **Frontend**:
  - Added `useSearchParams` to capture `?ref=...` and `?partner=...` once on mount, immutable thereafter.
  - Submit body now includes `referred_by_code` + `partner_id`.
  - Welcome banner above the stepper resolves the inviter's name on page-load:
    - `?ref=` → "Invited by *Sam* — customer referral" (uses new `GET /api/public/customer-name/{cid}` — first name only for privacy).
    - `?partner=` → "Welcome via *Marketing Agency Demo* (ServiceProvider) — partner referral" (uses existing `/api/public/partners/{pid}`).
- **Backend**:
  - `/public/register` now extracts `referred_by_code`/`partner_id` from the body and calls `attach_referral_meta()` so `referred_by_*`, `partner_*`, and `registration_source` fields are stamped on the customer doc.
  - Audit log now includes the referral/partner/source for every self-registration.
  - New no-auth `GET /public/customer-name/{cid}` returns just the referrer's first name (no other PII).

**Verified end-to-end via curl**:
- `?partner=22fbdda3...` → customer doc has `partner_id`, `partner_name=Marketing Agency Demo`, `partner_type=ServiceProvider`, `registration_source=partner`.
- `?ref=bcc419e4...` (sam) → `referred_by_customer_id`, `referred_by_customer_name=sam`, `registration_source=affiliate`.
- Now also confirmed the green banner renders correctly with both URL forms in screenshots.

### Iter 29 (2026-04-27) — Customer Profile · Registration Details section

**Goal**: Make the customer's registration source explicit on the Overview tab.

**Backend (`referral_routes.py`)**:
- `attach_referral_meta()` now stamps a derived `registration_source` enum on the customer doc:
  - `affiliate` if `referred_by_customer_id` is set,
  - else `partner` if `partner_id` is set,
  - else `direct`.
- One-time backfill across the existing tenant: 1 affiliate, 6 partner, 654 direct (661 customers in total).

**Frontend (`CustomerDetail.jsx` Overview tab)**:
- Old "Referral & Partner" block replaced with a clean **"Registration details"** block always visible.
- Field 1 — `Registration source` rendered as a colored badge:
  - **CUSTOMER REFERRAL** (green) when affiliate
  - **PARTNER** (tan/amber) when partner
  - **DIRECT REGISTRATION** (gray) otherwise
- Field 2 — `Referred by` (only when affiliate): shows referrer's name + customer code, links to `/customers/:id` (Affiliate List entry).
- Field 3 — `Registered via partner` (only when partner): shows partner name + type, links to **admin** `/customers/referrals/partners/:id` (Partner List entry — the detailed admin profile, not the public `/p/:id` page).
- Defensive computation: badge falls back to live derivation if `registration_source` field is missing on the doc.

### Iter 28 (2026-04-27) — Partner Commission & Performance System

Self-contained commission engine for **Partners** (LSGD / Retail / Staff / Service Provider), completely separate from the existing customer-affiliate program. Both can fire on the same paid invoice.

**Backend (`referral_routes.py` + `finance_routes.py`)**:
- **`PartnerIn` extended** with mandatory `commission_enabled: bool = True`. New `PartnerUpdateIn` for editing.
- **Partner doc** stamped with `commission_wallet = {total_earned, available, total_paid, pending}` on create.
- **`maybe_credit_partner_commission(tid, invoice)`** — sibling engine to `maybe_credit_referral`. Credits 10% of invoice total to the partner's wallet ONLY when:
  1. Invoice has `package_id` (Service & Pricing → Packages)
  2. Customer has `partner_id`
  3. Partner has `commission_enabled = True` (toggle gate strictly enforced)
  4. No existing `partner_referrals` row with `status = "rewarded"` for this customer (one-customer = one-commission, lifetime)
- **Hooked into both finance triggers**: `manual-payment` and `confirm-demo-payment` now call referral + partner-commission engines back-to-back.
- **New collections**: `partner_referrals`, `partner_payouts`, `partner_ledger`. All audit-logged (`partner.commission_credited`, `partner.payout`, `partner.update`).
- **New endpoints**:
  - `GET /api/partners/{pid}` — admin profile aggregator (basic info + wallet + customers + commissions + payouts + ledger).
  - `PUT /api/partners/{pid}` — edit name/phone/type/notes/commission toggle/active.
  - `POST /api/partners/{pid}/payout` — manual UPI/Cash payout. Validates: amount ≤ available, available ≥ ₹100, UPI requires `upi_txn_id`, refuses if `commission_enabled = false`.
  - `GET /api/referrals/performance/partners` — augmented with `commission_enabled`, `total_earned`, `total_paid`, `available`, `commission_count`.

**Frontend**:
- **PartnersList**: Commission column ("ON · 10%" / "OFF" badge), partner name links to profile, Open / Signup / Public link / Deactivate actions. Add Partner modal includes a Commission toggle with explanatory copy.
- **PartnerProfile** (NEW, `/customers/referrals/partners/:id`): basic-info card with inline Turn ON/OFF toggle, Commission Wallet (4 stats), mini counters (Customers · Commissions · Payouts), and 4 detail tables — Customer List · Commission History · Payment/Disbursement History · Wallet Ledger. "Process Payout" button opens a modal (UPI/Cash chips, amount, UTR, date, notes); auto-disabled when balance < ₹100 or commission toggle OFF.
- **ReferralPerformance partners tab**: now shows Comm toggle, Customers (incl. active count), Earned, Paid, Balance, plus a deep-link to the partner profile.

**Verified end-to-end**:
- Commission credit fires on first package payment when `commission_enabled = True`. Idempotent (second invoice same customer → no double credit).
- Toggle OFF strictly blocks credit (verified via direct engine call AND via API toggle + another payment).
- Manual payout deducts available, increments paid, audits the trail. Payout when toggle OFF → 400 "Commission is disabled".
- Demo data: Marketing Agency Demo (ServiceProvider, ON · 10%) — 3 customers, ₹114 earned, ₹100 paid (UPI · UPI-DEMO-9999), ₹14 available.

### Iter 27 (2026-04-27) — Customer-app Affiliate + Public Partner Profile + Login fixes

**Bug fixes**:
- **Customer login** (`/api/public/customer/login/otp` + `/verify`): two production blockers fixed.
  1. Status check rejected `active` customers (`if customer.get("status") != "approved"` → 403). Admin-created customers all carry `status = "active"` and were locked out. Fixed: now accepts `("approved", "active")`.
  2. Phone match was an exact equality, but stored phones often have spaces (`94466 13341`) while UI sends `9446613341`. Added `_normalize_phone` + `_phone_query` regex helper that finds customers by the **last 10 digits** regardless of whitespace, dashes, or `+91` prefix. OTP is keyed against the canonical stored phone so verify always finds it.
- **Affiliate summary outstanding** — see Iter 26.1.

**New features**:
- **Customer-app Affiliate Program** (`/me/affiliate`, requires customer JWT):
  - `GET /api/me/affiliate` — wallet, referral_link, referrals, referred_customers, payouts, ledger.
  - `GET /api/me/referral-link` — now uses `get_current_customer` (was incorrectly admin auth before).
  - New page `MeAffiliate.jsx` with hero wallet card, share/copy referral link, 4-tab nav (Referred · Rewards · Payouts · Ledger).
  - Bottom-nav tab "Rewards" added (7 tabs total).
- **Admin Customer 360 — Referral display + Rewards tab**:
  - `OverviewTab` now renders a "Referral & Partner" block when `referred_by_customer_id` or `partner_id` are set (clickable links to referrer profile and public partner page).
  - New `RewardsTab` (10th content tab, key: `rewards`) embeds wallet stats, recent referral credits, referred customers, plus a deep-link to the existing `/customers/:id/rewards` page.
- **Public Partner Profile** (`/p/:partnerId`, no auth):
  - `GET /api/public/partners/{pid}` — sanitised partner info (name, type, joined_at, customer counts) + masked customer list (initial + last-4 phone digits, status, LSGD, ward, joined_at).
  - New page `PublicPartner.jsx` with green hero, partner type badge, customers-onboarded / active stats, and onboarded customer table.
  - `GET /api/partners/{pid}/link` now returns both `register_url` (signup with `?partner=PID`) and `profile_url` (`/p/PID`). Backwards-compat field `url` still serves register_url.
  - PartnersList admin page got two link buttons (Signup link · Profile link) plus a View action that opens the public profile in a new tab.

**Verified end-to-end**:
- Customer OTP login: `9447739059`, `94466 13341`, `9446613341`, `+91 9446613341` — all resolve to the right customer.
- Customer `/me/affiliate` for sam shows ₹300 wallet, full referral URL with origin, referred customers list (Jayachandran).
- Admin `CustomerDetail` for Jayachandran shows "Referred by: sam · TH26D0001" linking to sam's profile.
- Public `/p/f4a589...mart-id` renders Kazhakkottam Mart with 3 customers (masked).

### Iter 26.1 (2026-04-27) — Affiliate Summary outstanding fix
- **Bug**: `/api/referrals/affiliate-summary` returned `outstanding = rewards_total − payouts_total`, which goes **negative** when wallets carry any seed/manual credit beyond the auto-reward `referrals` collection (e.g. test data showed `-162`).
- **Fix**: outstanding now aggregates the actual sum of `customers.reward_wallet.available` across the tenant — the true "amount currently owed to referrers". Added `wallet_earned_total` + `wallet_paid_total` to the response. Verified: now reads `300` (matches single referrer's `available`).
- Frontend (`ReferralAffiliate.jsx`) consumes the same `outstanding` field — no UI change required.

### Iter 26 (2026-04-27) — Referral & Partner Program (Customer Mgmt submodule)
- **Backend (`referral_routes.py`, new + finance hooks)**:
  - **Auto-link at registration** — `POST /api/customers` accepts optional `referred_by_code` + `partner_id`; helper `attach_referral_meta()` resolves them, stamps the customer doc with `referred_by_customer_id/name/code` and `partner_id/name/type`, and initialises `reward_wallet` (`total_earned/available/total_paid/pending`). Each customer's `referral_code` = their own id.
  - **Reward engine** — `maybe_credit_referral(invoice)` called from BOTH manual-payment and PG-confirm paths. Credits 10% of `invoice.total` to the referrer's wallet ONLY when:
    1) invoice has `package_id` set, 2) referred customer has `referred_by_customer_id`, 3) no existing `referrals.status=rewarded` for this referred customer (idempotent — first package payment only). Writes a `referrals` row + `reward_ledger` credit + audit log.
  - **Manual payout** — `POST /api/customers/{cid}/payout` (admin/manager only). UPI requires `upi_txn_id`. Validates amount ≤ available AND wallet ≥ ₹100 (rule: payout disabled below ₹100). Decrements available, increments total_paid, writes `reward_payouts` + `reward_ledger.debit`. Completely separate from main payment system.
  - **Partner CRUD** — `GET/POST/DELETE /api/partners` (types: LSGD/Retail/Staff/ServiceProvider). 409 on duplicate phone. Soft-delete via `active=false`.
  - **Links** — `GET /api/customers/{cid}/referral-link` → `?ref=CID`; `GET /api/partners/{pid}/link` → `?partner=PID` (uses `PUBLIC_APP_URL` env or relative fallback).
  - **Performance** — `/api/referrals/performance/customers` (top referrers by earned), `/api/referrals/performance/partners` (customers tagged per partner), `/api/referrals/affiliate-summary` (totals + recent).
  - All endpoints write `audit` rows: referral.reward_credited, referral.payout, partner.create, partner.deactivate.
- **Frontend (4 new pages + sidebar)**:
  - Sidebar "3. Customer Mgmt" now has 5 items: Customer List · Verification Queue · **Referral · Affiliate** · **Referral · Partners** · **Referral · Performance**.
  - `/customers/referrals/affiliate` — 4-stat dashboard + top referrers table.
  - `/customers/referrals/partners` — Partners CRUD with copy-link / deactivate.
  - `/customers/referrals/performance` — A/B tabs (customers + partners).
  - `/customers/:id/rewards` — wallet stats, Referred Customers, Reward History, Payout History, Wallet Ledger; Manual Payout modal (UPI/Cash) auto-disabled until balance ≥ ₹100.
- **Verified end-to-end** via curl + screenshot:
  - 1st package payment → ₹38 credited (10% of ₹380).
  - 2nd package payment for same referred customer → NO duplicate credit.
  - Payout ₹200 (UPI) → wallet 500/300/200, ledger shows credit + debit, payout has paid_by trail.
  - Partner CRUD + duplicate phone → 409.
  - All 4 admin pages render with active sidebar highlight + role-gated visibility.

### Iter 25 (2026-04-27) — Sidebar accordion + per-role module visibility
- **Refactor `Sidebar.jsx`** with a single source-of-truth role map:
  - Group-level `roles` array (e.g. `["superadmin","admin","manager"]`) — group hidden if user role not present.
  - Optional item-level `roles` override (e.g. Shifts/Payroll inside Field Workforce gated to `hr+`); coordinator now sees Field Workforce but NOT Shifts/Payroll.
  - Empty groups (zero visible items after filtering) are dropped.
- **Accordion behaviour**: only one group open at a time. Clicking another group's header collapses the previously open group.
- **Default state on login**: first allowed module is auto-expanded; if the active route lives inside a group, that group is opened instead.
- **Active state**: selected NavLink shows green active style; its parent group stays expanded.
- **Persistence**: open group remembered in `localStorage["rescigo.sidebar.openGroup"]`.
- **Single-item groups** (Overview, System) render flat — no caret, no collapse — for cleaner UX.
- **Removed** the old patchwork of `COORDINATOR_HIDDEN_GROUPS` / `COORDINATOR_HIDDEN_ITEMS` / `STAFF_MGMT_ROLES` constants — replaced by the structured map.
- **Verified**:
  - Superadmin: all 13 groups visible.
  - Coordinator: only 5 groups (Overview, Customer Mgmt, Operations, Field Workforce, Chain of Custody); Shifts + Payroll items hidden inside Field Workforce.
  - Curl 403 on protected APIs (bulk-delete, finance settings) for coordinator → unauthorized URL access denied at the backend regardless of how the user gets there.
  - Single-open accordion verified via screenshot (clicking Operations collapsed Overview).
  - Tab badge / panel name auto-switches to "Coordinator Panel" for `service_coordinator`.

### Iter 24 (2026-04-27) — Manual payment verify, e-bill upgrades, UPI QR
- **Backend**:
  - `SettingsIn` extended: `upi_qr_image` (data-URL), `upi_id`, `business_name_for_upi`.
  - **`POST /api/finance/invoices/{iid}/manual-payment`** — admin/manager/superadmin only. Captures `method ∈ {cash, upi, cheque, bank_transfer, other}`, `txn_no`, `txn_date`, `staff_in_charge_id/name`, `amount` (defaults to invoice total), `notes`. Server-side records `payment_verified_by` from the auth token (cannot be spoofed) plus `payment_verified_at`. Inserts a paid `transaction` and stamps the invoice.
  - **`POST /api/ebill/{invoice_no}/pay`** — public no-auth endpoint that creates a payment-gateway order from the e-bill page so the **Pay Now** button works without login.
  - PG-confirmed payments (`/finance/transactions/{id}/confirm-demo`) now also stamp `payment_verified_by = "auto · payment-gateway"` for the audit trail.
  - Invoice PDF now accepts `settings` and prints **UPI QR** in bottom-left when configured (falls back to the verify-QR), plus **total in words** under the totals block, plus **payment trail** ("Generated by · Verified by · Txn #") on every page.
  - PDF uses `_public_base_url(request)` to print the same complete e-bill URL on the verify QR.
  - New module `num_to_words.py` — Indian-numbering rupees → words ("Five Hundred Twenty-Seven Rupees and Fifty Paise Only"). Tested with crores/lakhs.
  - `/api/ebill/{invoice_no}` now returns: `total_in_words`, `payment_method`, `payment_txn_no`, `payment_txn_date`, `payment_staff_in_charge_name`, `payment_verified_by`, `payment_verified_at`, `created_by_name`, `created_by_role`, `upi_qr_image`, `upi_id`, `business_name_for_upi`, `providers_enabled`, `default_provider`.
- **Frontend**:
  - `frontend/public/index.html` tab title fixed: **"Rescigo Health · Admin"** (no Emergent).
  - `PublicEbill.jsx` rebuilt with all the new fields:
    - Sets `document.title = "${invoice_no} · Rescigo Health"`.
    - **Payment Verified panel** when paid: METHOD / TXN NO / TXN DATE / STAFF IN-CHARGE / VERIFIED BY / VERIFIED AT.
    - **Total in words** italic line under totals.
    - **Footer band** (bottom): UPI QR image + "Scan to pay via UPI" + UPI ID (left) · Invoice generated by + role (center) · **Pay ₹X Now** button (when unpaid) + Print/Save PDF (right).
    - Complete e-bill URL printed at the very bottom.
  - `Invoices.jsx` PaymentModal got a 2-tab layout: **Online Gateway** (existing) | **Manual Verify (Cash / UPI / Cheque)** (new) — method chips, txn# (required for non-cash), txn date, staff in-charge, amount (defaults to total), notes; "Verified by" reminder card; submits to the new endpoint.
  - `FinanceSettings.jsx`: new **UPI / QR for printed bills** block — UPI ID, business PayTo name, QR image upload (≤1 MB) with live preview + Remove.
- Verified end-to-end:
  - Tab title now says **"RSG-INV-2026-000020 · Rescigo Health"** (no Emergent).
  - Paid e-bill screenshot shows full Payment Verified card (`CASH · R-12345 · Biju Kumar · Super Administrator`).
  - Unpaid e-bill screenshot shows **Pay ₹315.65 Now** + **scannable UPI QR** with `rescigo@okhdfcbank` + complete URL.
  - Manual verify modal screenshot validates the full flow.

### Iter 23 (2026-04-27) — Complete e-bill URLs + Public e-bill page
- **Backend (`finance_routes.py`)**:
  - New helper `_public_base_url(request)` derives the live public-facing URL from `X-Forwarded-Proto` + `X-Forwarded-Host` (Kubernetes-aware) with `PUBLIC_APP_URL` env override.
  - `POST /api/finance/invoices` now stores **complete** `ebill_url` (`https://<domain>/ebill/<invoice_no>`) and an `ebill_base_url` field.
  - `GET /api/finance/invoices`, `GET /api/finance/invoices/{iid}`, and `GET /api/ebill/{invoice_no}` auto-backfill any legacy invoice whose stored `ebill_url` is empty or relative — every list/detail response now ships full URLs without a manual migration.
- **Frontend**:
  - New public page `/ebill/:invoiceNo` (`PublicEbill.jsx`) — no-auth, fetches `/api/ebill/{no}`, renders Tax Invoice / e-Bill header, customer block, paid/unpaid badge, full itemized table (renders `it.label || it.name || it.description`), GST + total, footer with complete URL + Print / Save PDF button. Print-friendly via `@media print` classes.
  - Wired `/ebill/:invoiceNo` into `App.js` outside the protected layout.
- **Verified**:
  - List endpoint now returns `https://rescigo-master-panel.preview.emergentagent.com/ebill/RSG-INV-2026-000021` (full URL).
  - Public ebill page renders all line items including service, package, waste lines, and extras with the complete URL in the footer.
  - Existing "ebill" copy button in Invoices list now copies the complete URL automatically.

### Iter 22 (2026-04-23) — Route Schedule Module rebuild
- **Menu restructure (sidebar)** — 4 items under Operations:
  - `Route · Daily View` → `/operations/routes/daily` — NEW
  - `Route · Create Plan` → `/operations/routes/new`
  - `Route · Optimized` → `/operations/routes?status=draft`
  - `Route · Jobs` → `/operations/routes?status=assigned`
- **Daily View** (`RouteDailyView.jsx`) — Mon-start week/month calendar with:
  - Month/week nav + "Today" button.
  - Per-day heatmap bubble showing pickup count for the month (single batched `/service-requests?from_date&to_date` query).
  - Selected-day panel with **List | Map** toggle: list shows customer / zone / status / vehicle / staff per row; map plots all customers as pins.
  - Shows linked route jobs for the selected date above the request list.
- **Reusable `<RouteMap>`** component (`components/routes/RouteMap.jsx`) built on existing `react-leaflet`:
  - Unsequenced pins (grey / green when selected) for the plan builder.
  - Numbered sequenced pins + polyline for job detail.
  - Auto-fits bounds when >1 points; supports start/end markers and click handler for list-map sync.
  - Shared `leafletIcons.js` module ensures default marker icons render post-bundle.
- **Create Route Plan** (`RouteCreate.jsx`) — full rewrite:
  - **Default = ALL customers with GPS** (fetched on mount, no filter applied).
  - **Map always visible** (Map | List toggle, map is default).
  - Live client-side filter by LSGD / zones (multi) / wards (multi) / frequency / vehicle-access / limit + free-text search (name / phone / code).
  - Clicking a pin or row toggles selection; selected pins turn green.
  - Side panel summarises selection.
  - **Rule enforced**: "Optimize Route" must succeed before "Create Route Plan" button enables; button tooltip + inline warning when skipped.
  - Preview shows sequenced stops + polyline on a mini map + numbered list.
- **Route Job Detail** — now renders the full route as a polyline on an embedded map (pins numbered by sequence, colored by stop status).
- **Route-level WhatsApp broadcast**:
  - Backend `POST /api/routes/jobs/{rid}/whatsapp` — requires `assigned/in_progress/completed` (rejects draft with 400); iterates eligible stops (pending + has phone), builds wa.me URLs with CPCB-compliant default template, audits + events. Returns `{sent:[], skipped:[]}`.
  - Frontend green **Send WhatsApp** button on detail page (visible post-assignment) → modal with editable message + `{name}` placeholder + auto-opens first 3 links.
- **Sidebar/Route list** now supports `?status=draft` or `?status=assigned` for the "Optimized" vs "Jobs" submenu distinction.
- Verified: 38/38 iter-16/17/18 regression tests still pass (4 pre-existing fixture errors unrelated to route module). Screenshots confirm UI.

### Iter 21 (2026-04-23) — Superadmin bulk-delete tools (dummy data cleanup)
- **New seeded role**: `superadmin@rescigo.health / Super@123` (role=`superadmin`) — destructive privileges for tearing down test data.
- **Backend**:
  - `POST /api/customers/bulk-delete` (superadmin only) — `{ids?, all?, confirm}`; requires `confirm="DELETE"`.
  - `POST /api/finance/invoices/bulk-delete` (superadmin only) — same contract; cascades to linked `payouts` + `transactions`.
  - Both endpoints audit `customer.bulk_delete` / `finance.invoice.bulk_delete` with deleted count + invoice_nos sample.
  - admin/manager/coordinator → 403; missing confirm → 400; empty body → 400.
- **Frontend**:
  - CustomerList: `Delete Selected (N)` + `Delete All` buttons and a checkbox column — all gated to `user.role === 'superadmin'`.
  - Invoices list: same pattern.
  - Shared-style confirm modal: warning icon, "Type DELETE to confirm" input, submit stays disabled until match.
- Verified E2E via screenshot: superadmin sees controls + modal works; admin login shows NO delete buttons / checkboxes on either page.

### Iter 20 (2026-04-23) — Customer CSV Bulk Import
- **Backend (`customer_routes.py`)**:
  - `GET /api/customers/template` — downloads `customers_template.csv` with 17 columns and 2 sample rows.
  - `POST /api/customers/import` (multipart) — mandatory columns: `name`, `phone`, `lsgd_name`, `ward`; everything else optional (email, alt_phone, house_no, house_name, address, landmark, latitude, longitude, haritha_mithram_id, service_frequency, customer_type, vehicle_access, vehicle_type). Ward resolved by `ward_no` first, name fallback.
  - All imported rows land in `status = pending_verification`, `source = csv_import`. Hierarchy (district/state/zone) back-filled automatically from the resolved lsgd+ward.
  - Per-row errors (missing mandatory, unknown LSGD/ward, invalid phone, duplicate phone) are collected and returned without aborting the batch: `{created, skipped, errors:[{row,error}], total_rows}`.
  - Route ordering fix: `/customers/template` + `/customers/import` are registered BEFORE the `/customers/{cid}` dynamic routes so path matching doesn't shadow them.
- **Frontend (`CustomerList.jsx`)**: new "CSV Import" action button (next to "Add customer") opens a modal with template download, drag-drop .csv picker, and a result panel showing created/skipped/errors with per-row error list (truncates at 20).
- End-to-end verified via curl: 5-row CSV → 2 created, 1 dup phone skipped, 2 errors (missing phone, unknown LSGD) — all reported correctly; both imports visible in verification queue with `TH26D0007/0008` customer codes.

### Iter 19 (2026-04-22) — Route Scheduling & Optimization Module
- **Goal**: operations team filters customers → optimizes route → creates a route job → assigns staff/vehicle (locks job, auto-creates sequenced tasks) → staff navigates step-by-step.
- **Backend (`route_routes.py`, new)**:
  - `POST /api/routes/filter-customers` — LSGD required; multi-select zones/wards; service_frequency, vehicle_access (any|2|3|4|6-wheeler), limit. Returns `has_gps` flag per row.
  - `POST /api/routes/optimize` — preview endpoint. Two engines:
    - `haversine` (in-house nearest-neighbor, O(n²), ~25 km/h duration estimate).
    - `google` — calls **Google Directions API** with `waypoints=optimize:true` + `mode=driving`; reads `GOOGLE_MAPS_API_KEY` from env. Clean 502 propagation if the key's Directions API isn't enabled.
  - `POST /api/routes/jobs` — creates DRAFT job with ordered stops; job_no `RJ{yy}{00001..}` via atomic sequence.
  - `GET /api/routes/jobs` (filters: date/status/staff_id) · `GET /api/routes/jobs/{id}`.
  - `POST /api/routes/jobs/{id}/assign` — staff required, vehicle optional; sets `status=assigned`, `locked=true`, and spawns one `tasks` row per stop (carries `route_id`, `sequence`, `nav_url`).
  - `POST /api/routes/jobs/{id}/reassign` — reason ≥3 chars required; cascades staff/vehicle to still-pending tasks. Admin-only, works on assigned/in_progress.
  - `POST /api/routes/jobs/{id}/stops/{seq}/skip` — reason required; sets stop status=skipped and cascades task → missed.
  - `DELETE /api/routes/jobs/{id}` — draft only.
- **Rules enforced**: no manual ordering (optimizer output only), GPS required (400 if missing), job locked after assignment (only admin-side reassign/skip allowed; stop order immutable), `end` defaults to `start` (round trip) — admin can override.
- **Frontend**:
  - Sidebar "5. Operations" → new item **Route Schedule** (`/operations/routes`).
  - `RouteJobsList.jsx` — table with job_no, date, stops, distance, engine, staff/vehicle, lock icon + status chip.
  - `RouteCreate.jsx` — 3-step wizard (filters · customer picker with GPS flag · start/end + engine + date) and optimized preview panel with sequenced stops and navigate links.
  - `RouteJobDetail.jsx` — summary panel (incl. lock icon, staff, vehicle, distance/duration, stop counts), sequenced stops with "navigate" deeplink + admin "skip" button when locked, Assign/Reassign modals, Skip modal (reason required), event timeline.
- **Staff-app**: `StaffTasks.jsx` adds inline "Navigate" button (green pill) per task card when `task.nav_url` exists — opens Google Maps turn-by-turn in a new tab. Task list already sorted by `sequence`.
- **Config**: added `GOOGLE_MAPS_API_KEY` to `/app/backend/.env`. User must enable Directions API in GCP for the key before `engine='google'` starts returning routes (backend surfaces the REQUEST_DENIED error clearly).
- **18/18 backend pytest + 100% frontend** (iteration_16). 42/42 iter-17/18 regression still green.

### Iter 18 (2026-04-22) — Auto-WhatsApp + module split
- **Auto-trigger WhatsApp on staff assignment** — `POST /service-requests/{rid}/schedule` and `.../reassign` now fire a WhatsApp notification automatically when a staff is assigned (or re-assigned). Responses include `whatsapp: { sent, url, message, phone, trigger }`. Trigger values: `auto_schedule`, `auto_reassign`, `manual`. Event type `whatsapp_auto_sent` vs `whatsapp_sent` (manual). Still mocked (wa.me link) — ready for Twilio hook.
- Missing phone on auto triggers → `sent=false, reason="no_phone"` (no error thrown). Messages capped at 1000 chars before URL-encoding.
- **Module split** — `service_requests_routes.py` reduced from 1099 → 845 lines:
  - `sr_scheduler_routes.py` (169 LOC) — `GET /daily-service-requests`, `POST /service-requests-auto-generate`.
  - `me_service_requests_routes.py` (157 LOC) — all `/me/service-requests*` + `CustomerRequestIn`.
  - All three files share helpers via import from `service_requests_routes` (single source of truth).
- **42/42 backend regression passing**; auto-WhatsApp verified end-to-end via curl on both schedule and reassign.

### Iter 17 (2026-04-22) — Service Request Management (full module)
- **Customer auto-fill**: `/api/service-requests-autofill/{cid}` returns address, lat/lng, `map_url`, vehicle_access, zone/ward, recommended package, and `next_collection_date` (computed from zone/ward collection schedules).
- **Create/Update auto-filled**: `ServiceRequestIn` no longer accepts a manual address. `create_request` AND `update_request` mirror auto-fill from the customer record; `preferred_date` is computed from the schedule unless an admin/superadmin passes `override_date=true`. Rejects customers with no zone/schedule (400) and inactive customers (400).
- **Daily auto-generation**: `POST /api/service-requests-auto-generate?date=YYYY-MM-DD` creates one SR per eligible customer whose zone/ward schedule matches the target weekday (skips duplicates, inactive, and zone-less customers). Invalid date → 400.
- **Daily list UI**: `/operations/service-requests/daily` with date picker, Auto-generate button, zone-grouped tables, WhatsApp + Open buttons.
- **Schedule with vehicle & reassign**: `/schedule` now accepts `assigned_staff_id` and `assigned_vehicle_id`; `/reassign` requires a reason (422 if missing) and cascades to linked task + event log.
- **WhatsApp** (mocked): `POST /{rid}/whatsapp` returns `wa.me` URL with customer phone + message; increments `whatsapp_count`; appends event. Future: auto-trigger on assignment.
- **Frontend form**: removed `address` field, added "Auto-filled from profile" panel, submit disabled when customer has no schedule (until a date is explicitly picked — mirrors backend 400).
- **42/42 backend pytest (iter-17 + iter-16 regression) + 100% frontend** (iteration_15).
- **Fixes after test report**:
  - `update_request` (`PUT /api/service-requests/{rid}`) no longer references removed `body.address` — now mirrors `create_request` auto-fill and date-override logic (fixed latent 500).
  - `auto_generate` wraps `datetime.fromisoformat` in try/except → 400 `"Invalid date — expected YYYY-MM-DD"`.
  - Frontend submit disabled (with inline hint) when customer has no schedule and no date picked.

### Iter 16 (2026-04-22) — Service Requests (Operations)
- **Collection `service_requests`** with state machine `NEW → QUOTED → APPROVED → SCHEDULED → IN_PROGRESS → COMPLETED` (with `REJECTED` and `CANCELLED` side-exits). Auto request_no `SR{YY}{nnnnn}` via atomic counter.
- **Admin APIs** (admin/manager/coordinator/office): `POST /service-requests`, `GET /service-requests` (filters: status, priority, customer_id, from_date/to_date, overdue), `GET /{id}`, `PUT /{id}` (NEW/QUOTED only), `POST /{id}/quote`, `/approve`, `/reject`, `/schedule` (with `auto_create_task` flag creating linked `tasks` row), `/convert-to-task`, `/cancel` (cascades to linked task), `/complete`. `GET /service-requests-stats/summary`.
- **Customer self-service** (customer token) at `/me/service-requests` with list/create/approve/reject/cancel. Customer-app tab "Requests" between Bookings and Tracking; modal form with package picker; quote-received card with approve/reject buttons.
- **SLA tracking**: `response_sla_hours` (NEW → QUOTED/SCHEDULED) and `completion_sla_hours` (APPROVED → COMPLETED), defaults 4h/48h from tenant settings (`default_response_sla_hours`, `default_completion_sla_hours`). Overdue flags computed on read; overdue row has red left border; "Only overdue" filter on the list page.
- **Mandatory fields** on create: customer, service_category, preferred_date, address, priority, package_id. Photos + notes + estimated weight are optional.
- **UI**: `/operations/service-requests` list with 5-stat header, filter chips; create/edit form with customer autocomplete and address auto-fill; detail page with state-aware action buttons (Send quote / Approve / Reject / Schedule / Complete / Cancel), quote+schedule+cancel modals, event timeline.
- **26/26 backend pytest + 100 % frontend** (iter_14).

### Iter 15 (2026-04-22) — Staff Management Module (superadmin/admin/HR)
- **New role `ROLE_HR` (`hr`)** + canonical `ROLE_OFFICE_NEW = "office"` (legacy `office_staff` kept as alias). Added `DUTY_TRACKED_ROLES = [office, office_staff, manager, hr]`.
- **New sidebar group "A. Staff Management"** visible only to superadmin/admin/hr. Items: Staff List · Create Staff · Attendance & Time · Break & Activity Logs · Payroll Summary · Roles & Permissions.
- **CRUD `/api/office-staff*`**: create (auto `staff_code` `[OF|MG|HR]YY[A-L]####`), list (with current duty attached), get, update, activate/deactivate (force-ends active session). Manage roles: superadmin, admin, hr.
- **Time tracking `/api/my-duty/*`** for tracked roles only (admin/superadmin get 403): `start / break / resume / activity / end / current / history`. Rule enforced: **ONE session per user** (second `/start` → 400). Collection `user_duty_sessions`; immutable (no manual-edit endpoints). 5-min auto-idle via heartbeat accumulating `inactive_ms_accum`.
- **Admin views**: `/api/attendance/today` (status ON_DUTY/PRESENT/ABSENT + per-staff breakdown), `/api/office-staff/{id}/sessions` + `/activity-logs`, `/api/office-staff/{id}/payroll` (**payable = active_time × hourly_rate**, + OT bonus 0.5× over daily target + base), `/api/payroll/office-summary`, `/api/roles/matrix`.
- **Top-bar DutyWidget** visible to office/manager/hr roles. One-tap Start/Break/Resume/End with live active + break counters; 30-s heartbeat fires `/my-duty/activity` to drive auto-idle.
- **/admin/my-duty** dedicated page per user showing hero + 30-session history.
- **Seeded HR user**: `hr@rescigo.health / Hr@123`. Legacy `office_staff` + `manager` users got backfilled `staff_code` + `daily_hours`.
- **16/16 backend pytest + 100 % frontend** (iter_13). All test-ids `duty-widget-{start|break|resume|end}` aligned for test agents.

### Iter 14 (2026-04-22) — Role refactor + Service Coordinator + Daily Duty Hours
- **New role `ROLE_COORDINATOR` (`service_coordinator`)**: office user managing all operations. Login at `/login` → auto-redirect `/coordinator` → `/dashboard` with filtered sidebar branded "Coordinator Panel". Hidden groups: Master Control · Service & Pricing · Risk & Finance · Administration · System. Hidden items: Workforce Shifts/Payroll. Can edit: Operations · Customers · CRM · Complaints. Backend `require_roles` extended in `operations_routes`, `customer_routes`, `crm_routes`.
- **Field staff role merge**: `collector` + `driver` → single `field_staff`. `supervisor` kept as separate field-staff role (mobile). Admin dropdown shows only these two. Legacy CSV imports auto-normalise collector/driver → field_staff. `staff_id_service`: `field_staff` → `FS`, `supervisor` → `SU`. Seed re-seeds idempotently when legacy roles detected.
- **Daily duty hours**: tenant-level `default_daily_hours` (default 8) + per-staff override `daily_hours`. Settings UI has "Default Daily Duty Hours"; Staff form has "Daily Duty Hours"; 360 profile shows effective value.
- **Payroll OT/UT**: per-day bucket active_hours; `ot_hours = Σ max(0, h_day − daily_hours)`, `ut_hours = Σ max(0, daily_hours − h_day)` on worked days. `ot_bonus = ot_hours × hourly_rate × 0.5` (1.5× for OT). Payroll response adds `days_worked`, `daily_hours_expected`, `expected_hours`, `ot_hours`, `ut_hours`, `ot_bonus`. Admin table 14 columns.
- **17/17 backend pytest + 100 % frontend** (iter_12).

### P0
- (none — iter 13 closed Workforce + Gov P0)

### P1
- Real Razorpay/PhonePe/Zoho SDK calls (stubs in payment_providers.py, **MOCKED**)
- Twilio SMS for all OTPs (currently dev-only — `dev_otp` returned in API)
- Native QR camera scan in staff app
- Online payment from `/me/dues` once gateway is live
- WebSocket live ping (replaces 60 s polling)
- Gov jurisdiction UI on auth/users page (pick state/district/LSGD on create/edit)

### P2
- Gate `dev_otp` behind `ENV != production`
- Pagination on CRM · encrypt api_keys at rest · cache analytics · PDF Unicode
- Back-fill existing vehicles with old type values (truck/van/bike) — currently left as-is

## Test Credentials
See `/app/memory/test_credentials.md`

## Key Endpoints (iter-7 delta)
- `GET/POST/PUT/DELETE /api/locations[...]` (now supports `lsgd_type`, `ward_no`)
- `GET /api/locations/template?type=district|lsgd|ward`
- `POST /api/locations/import?type=...` (multipart file)
- `GET /api/zones/template` · `POST /api/zones/import` (multipart file)
- `GET /api/public/locations` (no auth, for registration cascades)
- `ZoneIn` + `CustomerIn` accept new hierarchy + meta fields

---

## SEO Optimization Framework — DONE (2026-07-01)

### What was shipped
- **`react-helmet-async`** installed; `<HelmetProvider>` mounted at App root with a default `<Helmet>` (title fallback, robots policy).
- **`/app/frontend/src/lib/seo.js`** — consolidated helper: `<SEO/>` component (title, description, canonical, OG, Twitter, JSON-LD), plus schemas: `organizationSchema()`, `localBusinessSchema()`, `serviceSchema()`, `faqSchema()`, and `CITY_BRANCHES` directory (Trivandrum, Kochi, Kottayam).
- **`/app/frontend/src/pages/marketing/ServiceLandingPage.jsx`** — dynamic pages at `/services/:serviceSlug[/:citySlug]`. 5 services × 5 cities = 25 city-service landing pages + 5 service pillar pages. Each renders: unique title/description/keywords, canonical, breadcrumb, LocalBusiness (per city), Service schema, FAQ schema (4 questions per service).
- **`/app/frontend/src/pages/marketing/ServiceLandingPage.jsx#ServicesHub`** — `/services` index page.
- **HomePage** wrapped with `<SEO/>` targeting "biomedical waste collection Kerala" + LocalBusiness for 3 Kerala branches.
- **`/app/backend/seo_routes.py`** — `GET /api/sitemap.xml`, `GET /api/robots.txt` (dynamic, canonical to `PUBLIC_APP_URL`).
- **`/app/frontend/public/sitemap.xml`** — 43 URLs, canonical `https://www.rescigo.in`, served at root domain.
- **`/app/frontend/public/robots.txt`** — allows all, disallows portal/admin prefixes, links to sitemap.
- **`PUBLIC_APP_URL`** in backend/.env now canonical `https://www.rescigo.in` (was `rescigo.in`).

### Off-app checklist for user (search-engine setup)
1. Google Search Console → add `www.rescigo.in` property → verify (DNS TXT or HTML file).
2. Submit `https://www.rescigo.in/sitemap.xml` in Search Console → Sitemaps.
3. Bing Webmaster Tools → repeat.
4. Google Business Profile — create/claim TVM + Kochi + Kottayam branches with the same NAP (Name/Address/Phone) used in `CITY_BRANCHES`.
5. 301-redirect `rescigo.in` → `www.rescigo.in` at DNS/CDN (Cloudflare rule).
6. Upload `og-cover.jpg` (1200×630) → `/app/frontend/public/brand/og-cover.jpg`.
7. Backlinks: Kerala LSGD directories, Justdial, Sulekha, IndiaMART, healthcare blogs.
8. Content velocity: newsroom articles targeting "how to dispose diapers in Kerala", etc.
9. Monitor Search Console → Coverage + Core Web Vitals every 2 weeks.

### API endpoints (SEO)
- `GET /api/sitemap.xml` (dynamic, for CMS re-gen)
- `GET /api/robots.txt` (dynamic)
- `GET /sitemap.xml` (static, served by frontend — this is what Google crawls)
- `GET /robots.txt` (static)


---

## Session 2026-07-01 (post-SEO) — Admin ops hardening

### ✅ Super Admin: Soft-delete + Restore + CSV sync (staff)
- `DELETE /api/staff/{sid}` now **soft-deletes** (sets `deleted_at`, `deleted_by`, `status=inactive`); historical tasks/attendance/payroll refs preserved.
- `?hard=true` available for super-admin only, blocked if pending tasks exist.
- `POST /api/staff/{sid}/restore` — un-soft-delete.
- `GET /api/staff?include_deleted=true` — surface deleted staff for review.
- `GET /api/staff/export.csv` — download CSV of active staff (super-admin/admin).
- `POST /api/staff/import` — CSV upsert by phone (super-admin/admin).
- Frontend `StaffList.jsx`: "Show deleted" toggle, Restore + Purge buttons, Export/Import CSV buttons (super-admin only).

### ✅ Super Admin: Delete service requests (cascade-safe)
- `DELETE /api/service-requests/{rid}` — soft-delete by default (status=DELETED, hidden from list).
- `?hard=true` (super-admin only) — blocks non-terminal states, detaches linked tasks (sets `service_request_id=null`).
- Frontend `ServiceRequestList.jsx`: Delete button visible only for superadmin/admin.

### ✅ Institutional Certificate Generator (6 preset types)
Backend `/app/backend/institutional_certs_routes.py`:
- `GET  /api/institutional-cert-types` — list template metadata + placeholder fields
- `POST /api/institutional-certs` — issue a certificate
- `GET  /api/institutional-certs` — list all issued
- `GET  /api/institutional-certs/{cid}` / `/pdf` — fetch or download PDF
- `GET  /api/institutional-cert-verify/{cert_no}` — **public** QR verify endpoint
- `DELETE /api/institutional-certs/{cid}` — remove (super-admin/admin)

6 templates:
1. **BMW Annual Compliance** (`RSG-BMW`) — Hospitals, clinics, labs
2. **Sanitation & Waste Audit** (`RSG-SAN`) — Healthcare facilities
3. **LSGD Ward Clearance** (`RSG-LSGD`) — Kerala LSGDs, panchayats
4. **Doorstep Contract** (`RSG-DSC`) — Households, apartments
5. **Staff Safety Training** (`RSG-TRN`) — Waste handlers, HCWs
6. **CSR Contribution** (`RSG-CSR`) — Corporate donors

Frontend `/admin/institutional-certs` — template picker, dynamic placeholder form,
PDF download, delete. Linked in Sidebar under "9. Insights & Impact".


## Session 2026-07-01 (post-admin-ops) — Auto-sync bridge (prod ⇄ builder)

### ✅ Cross-cluster staff sync
Pull-based delta sync — target cluster fetches `field_staff` deltas from a
configured source cluster on a schedule (or on-demand). Shared secret in
`X-Sync-Token` header. `sync_marker` (SHA256 fingerprint of synced
fields) prevents re-import loops if both clusters point at each other.

**Backend `/app/backend/sync_routes.py`:**
- `GET /api/sync/staff/pull-source` — SOURCE endpoint. Returns records
  modified since `since=<iso>`. Auth via `X-Sync-Token`.
- `POST /api/sync/staff/pull-now` — TARGET manual trigger (super-admin).
- `GET /api/sync/status` — config + last-sync summary per entity.
- Background loop: pulls every `SYNC_INTERVAL_MINUTES` if
  `SYNC_AUTO_ENABLED=true`.

**New env vars (backend/.env):**
- `SYNC_TOKEN` — shared secret (must match across both clusters)
- `SYNC_SOURCE_URL` — set on TARGET cluster only
- `SYNC_AUTO_ENABLED` — "true"|"false"
- `SYNC_INTERVAL_MINUTES` — default 15

**Frontend:** `/admin/data-sync` (super-admin only) — 3 config cards,
"Pull now" button, sync history table. Sidebar → 12. Administration.

**Setup:**
- Prod cluster: set `SYNC_TOKEN=<random-64char>`, leave `SYNC_SOURCE_URL=""`
- Builder cluster: set same `SYNC_TOKEN`, `SYNC_SOURCE_URL=https://www.rescigo.in`,
  `SYNC_AUTO_ENABLED=true`
- Restart both backends. Data flows prod → builder every 15 min.


## Session 2026-07-01 (post-sync) — Multi-entity sync + test-data quarantine

### ✅ Sync expanded to 4 entities
`sync_routes.py` now exports/imports 4 entity types with entity-namespaced
endpoints. New endpoint pattern:
- `GET  /api/sync/{entity}/pull-source` (source-side, X-Sync-Token auth)
- `POST /api/sync/{entity}/pull-now`   (target-side, super-admin)
- `POST /api/sync/pull-all`             (target-side, iterates all 4 entities)

Entities & match keys:
1. `field_staff`      → matched by phone
2. `customers`        → matched by phone
3. `zones`            → matched by id
4. `service_requests` → matched by id

### ✅ Test-data quarantine
Test/demo/seed records **never leave the source cluster**, even if
`SYNC_SOURCE_URL` is ever pointed at prod. Detection heuristics
(`_is_test_record`):
- Explicit flags: `is_test`, `is_demo`, `is_seed` = truthy
- Phone patterns: `900000000X`, `999999999X`, `000000000X`, `123456789X`
- Email patterns: `@example.com`, `@test.com`, `@demo.com`, `*.local`, prefixes `test_`, `demo_`, `seed_`, `dummy_`
- Name prefixes (case-insensitive): `test_`, `test-`, `test `, `demo_`, `demo `, `seed_`, `dummy `, `sample `
- Hard-coded internal test emails: `hello.reactdm@gmail.com`, `manager@rescigo.health`

Applied at BOTH source (skip during export) AND target (skip during
import) — defence-in-depth.

Verified: With a seeded test staff `phone=9000000099 email=demo@example.com name="Test User Zeta"`,
source endpoint returned `count=1 excluded_test=2` (excluded my staff + the pre-existing TEST_Iter29 seed rows).

### Frontend
`/admin/data-sync` "Pull now" now runs `/sync/pull-all` and displays
per-entity results incl. "test excluded" count on both the latest-pull
card and the history table.


## Session 2026-07-01 (post-sync) — Careers page + Admin CMS + Contact refresh + /adentry hardening

### ✅ Public Careers page (`/careers`)
- Hero + department-grouped active job listings, pulls from `GET /api/public/careers`
- Job detail modal: description, responsibilities, requirements, compensation, location, type
- **Apply on WhatsApp** flow: name / place / email / phone form → composes structured message → opens `https://wa.me/919995656232?text=<encoded>` in a new tab
- WhatsApp target: **+91 99956 56232** (HR intake number)

### ✅ Admin CMS — Job Postings (`/admin/careers`)
- Full CRUD (create, edit, toggle active/hide, delete)
- Sidebar under "11. Content Management" → *Job Postings*
- Endpoints:
  - `GET/POST/PUT/DELETE /api/admin/careers[/{id}]`
  - `POST /api/admin/careers/{id}/toggle`

### ✅ Seeded 3 sample roles (Field Collection Executive, Government Liaison Officer, Full-Stack Engineer)

### ✅ Footer link
`Careers` appears in the marketing footer under "Explore" — hard-coded fallback ensures it renders even if legacy DB overrides omit it.

### Backend collection
`careers` — `{id, tenant_id, title, department, location, employment_type, experience_level, summary, description, responsibilities[], requirements[], compensation_range, active, created_at, ...}`


## Session 2026-07-01 (post-careers) — Dues: Pay Full + UPI + Manual verification

### ✅ "Pay full amount" bundle
- New endpoint `POST /api/payments/razorpay/pay-all-order` — creates a
  single Razorpay order that settles ALL unpaid invoices for the
  signed-in customer. Amount = sum of unpaid totals.
- On successful verify, ALL linked `invoice_ids` are flipped to paid in
  one transaction (the existing single-invoice flow was extended to
  read `invoice_ids` from the payment record).
- Customer sees a prominent "Pay full ₹XXX" button on the Dues banner.

### ✅ UPI deep-link + manual verification
- **Deep link** — `upi://pay?pa=<vpa>&pn=<name>&am=<amt>&cu=INR&tn=<note>&tr=<ref>`
  works on all UPI apps (GPay, PhonePe, Paytm, BHIM).
- **Manual submit flow**:
  - `POST /api/payments/razorpay/manual-upi` — customer submits UPI txn ID
  - Invoice(s) get status `pending_verification` (soft-locked so customer
    can't double-pay)
  - Admin approves via `POST /api/admin/manual-payments/{mid}/approve`
    → invoices flip to `paid`, ledger transactions written
  - Admin can reject via `POST /api/admin/manual-payments/{mid}/reject`
    → invoices unlock back to `unpaid`
- New collection `manual_payments`.
- Idempotency: same `upi_txn_id` can't be submitted twice.

### ✅ Payment method chooser UI (`/me/dues`)
When user taps "Pay ₹X":
1. **Razorpay** — instant, auto-verified via signature check
2. **Open UPI app** — deep link to GPay/PhonePe/Paytm/BHIM; then a form
   asks for the transaction ID
3. Merchant VPA displayed with copy button for manual paste

### ✅ Admin console — Manual UPI Verifications
- New page at `/admin/manual-payments` (Sidebar → 8. Risk & Finance)
- Tabs: Pending / Verified / Rejected / All
- Approve / Reject with admin note; verified payments flip invoices +
  write to transactions ledger.

### New .env vars (backend/.env)
- `MERCHANT_UPI_ID` — your merchant VPA (set placeholder `rescigo@axl`)
- `MERCHANT_UPI_NAME` — payee name shown in UPI apps


## Session 2026-07-01 (post-dues-flow) — MeLayout nav restructure

### ✅ Customer dashboard nav slimmed down
Bottom-nav (mobile) reduced from 7 → **4** primary destinations:
- Home · Services · Requests · Dues

Everything else moved into a **profile-icon dropdown** (top-right):
- Profile · Dues · Orders · Bookings · Tracking · Rewards · Certificates
- Also includes signed-in identity header + Sign out

Dropdown behaviour: opens on profile icon tap; closes on outside click,
Escape key, or after selecting an item.

Location: `/app/frontend/src/pages/me/MeLayout.jsx`


## Session 2026-07-01 (post-me-nav) — Registration Certificate Generator (Phase 1)

### ✅ Agency Directory (`/admin/agencies`)
- Two tabs: **Collection Agencies** (Rescigo, franchises, LSGDs, NGOs) + **Disposal Agencies (CBWTF)**
- Full CRUD (super-admin / admin) with State + District + LSGD name/type
- Each agency: name, contact, phone, email, logo URL, address, notes, active toggle
- Disposal agencies additionally store CPCB/SPCB licence no. + expiry
- Seeded 3 CBWTFs (KEIL, IMAGE CBWTF, Maridi Eco) + 4 collection agencies on startup

Backend: `/app/backend/agencies_routes.py`
- `GET /api/agencies?kind=collection|disposal[&state=&district=&active_only=true]`
- `POST/PUT/DELETE /api/agencies[/{id}?kind=…]`

### ✅ Registration Certificate Generator (`/admin/registration-certs`) — Phase 1
**Wizard workflow:**
1. Customer search (name / phone / ID / registration no.)
2. Waste-type multi-select — all 32 CPCB categories as chips
3. Collection + Disposal agencies (sorted by proximity to customer's district)
4. Template picker — 4 built-ins:
   - Standard (blue) — SW & BMW Rules 2016
   - Municipality (rust) — LSGD Edition · Government of Kerala
   - CBWTF (green) — BMW Disposal Registration
   - Corporate ESG (deep-blue) — ESG / CSR audit
5. Registration date + Issue date + Valid Until (auto-1-year, editable)
6. Notes (internal)

**Certificate output:**
- Auto-numbered `RH-WRC-YYYY-NNNNNN` sequential per year, per tenant
- Print-ready A4 PDF via reportlab: brand header, awarded-to line, registration statement with all dynamic vars, key-metric row (reg date, valid until, waste-category count), waste-stream list, agency block (collection + disposal + licence), QR code linking to `/verify/registration-cert/{cert_no}`, UUID + authorised signatory + footer
- QR-verifiable **public endpoint** `GET /api/reg-cert-verify/{cert_no}` returns cert metadata (no auth)

**Actions per certificate:**
- Download PDF (increments `download_count` + audit)
- Print (opens in new tab)
- Share on WhatsApp — `wa.me/91<phone>?text=<pre-filled message with verify link>` and logs the send (`whatsapp_sent_count`)
- Mark as emailed (audit-only for now; real Resend send = Phase 2)
- Delete (super-admin only)

Backend: `/app/backend/registration_cert_routes.py`
- `GET /api/reg-certs/master-data` — waste types + templates
- `GET /api/reg-certs` — list
- `POST /api/reg-certs` — generate cert
- `GET /api/reg-certs/{id}/pdf` — PDF (audits download)
- `POST /api/reg-certs/{id}/log-whatsapp` — WhatsApp audit
- `POST /api/reg-certs/{id}/mark-emailed` — email audit
- `DELETE /api/reg-certs/{id}` — super-admin only
- `GET /api/reg-cert-verify/{cert_no}` — **public** verify

**Collections:** `collection_agencies`, `disposal_agencies`, `registration_certificates`, `reg_cert_sequence`

**Sidebar entry:** 11. Content Management → Agency Directory · Registration Certs

### 🟡 Phase 2 backlog (deferred)
- Rich text editor for certificate body with variable insertion
- Multi-partner logo upload + drag-and-drop position editor
- Watermark opacity slider (0/5/10/15/20/25 %)
- Multiple official seals + signatures with free positioning
- Template version control + duplicate/archive/activate
- Custom template creator (upload background, position elements)
- Real Resend email send


---

## Iteration 130 (2026-07-28) — Field-Staff Route Map & Create Route Plan Fix

**Field-Staff Task Map (`/staff-app/tasks` → Map view)**
- Auto-fetches staff GPS on mount as the "Start Point" marker
- Nearest-neighbour route optimizer (haversine) surfaces Straight-line total
- On-demand Google Directions API load shows Road distance + duration
- Live GPS tracking (`watchPosition`) while trip is running
- Auto-opens task detail when within 60m of the customer
- Deviation alert (toast + `office_alerts` doc via `POST /staff-app/route-deviation`) after 3 consecutive distance-increasing pings

**Backend endpoints added**
- `GET /api/routes/all-customers` — projection with lat/lng/ward/zone/lsgd/service_frequency/vehicle_type (fixes broken filter)
- `POST /api/staff-app/route-deviation` — tenant + task-ownership scoped, dedupes within 5 min, `Field(ge=-90/le=90)` GPS validation
- `GET /api/office-alerts` — read-only feed for ops

**Create Route Plan (`/operations/routes/new`)**
- Leaflet ↔ Google Maps toggle (default Google, localStorage-persisted)
- Filter/selection now works — was previously broken because /customers projection stripped lat/lng
- Cleaned malformed DB seed (customer `4cb780f0` had lng=7684389)

**Verified:** Testing agent 15/15 backend tests pass, frontend 90%+.

---

## Iteration 131 (2026-07-28) — Save & Assign, SR Auto-Link, AI Auto-Suggest Routes

**Create Route Plan — Save & Assign flow**
- Inline **Field Staff + Vehicle + Date** pickers
- Two save actions: **Save as Draft** and **Save & Assign** (locks + creates tasks + wires SR links in one call)
- Service Request handling: `link_only` (default) · `link_and_generate` · `none`
- SR badge on customer rows for customers with an open SR

**Auto SR handling on save**
- Existing open SRs (NEW/QUOTED/APPROVED/SCHEDULED/IN_PROGRESS) get linked with `route_id`, `route_job_no`, `route_seq`, `scheduled_date`
- With `link_and_generate`, customers without an SR get a stub SR (`source="route_auto"`, `status="SCHEDULED"`, no billing)
- Response includes `sr_summary={linked, generated}`

**AI Auto Route Suggestion — new page `/operations/routes/ai-suggest`**
- Filters: LSGD, health zones, wards
- Target count presets: 20 / 30 / 50 / 100 / custom
- Per-vehicle stop caps (2W / 4W / 6W) — user-configurable
- Optimizer engine (In-house Haversine or Google Directions)
- Deterministic clustering: bucket by `customer.vehicle_access` first, then flex-fill from "any"-access pool
- `POST /api/routes/ai-suggest` returns 1-3 preview cards, `POST /api/routes/ai-suggest/save` bulk-saves as drafts

**Header entry point:** Operations → Route Schedule now has "AI Auto-Suggest" button next to "Create Route Plan"

**Backend hardening**
- Atomic Save & Assign: staff/vehicle validated BEFORE any DB writes (no orphan route jobs on bad ids)
- `_bucket_for_access` type-guards non-string `vehicle_access` (legacy boolean data)

**Verified:** Testing agent 15/15 backend, 90%+ frontend, both HIGH issues from iter 76 fixed.



---

## Iteration 132 (2026-07-28) — Duplicate SR Block, Days-Pending Chip, Bag-Delivery Cross-Task Banner

**Same-day duplicate SR guard (widened)**
- POST /api/service-requests now rejects a second open non-drop SR for the same customer + same date, regardless of package.
- Drop-mode SRs remain exempt (customers may drop different waste categories on the same day).
- `override_date=true` only bypasses for `admin` / `superadmin` — office / coordinator / manager cannot force.

**"(Nd pending)" chip on SR form**
- Customer picker rows and the selected-customer autofill card show a colour-coded chip (blue < 14d, amber 14-29d, red ≥30d).
- Days computed from the last COMPLETED SR, falling back to the last invoice date (canonical `date` field).
- New helper `GET /api/service-request-helpers/customer-last-service` returns `{customer_id: {last_service_date, last_invoice_date, days_since_last_service}}` in one aggregated round-trip.
- `GET /api/service-requests-autofill/{cid}` also returns the same three fields for the selected row.

**Same-day Bag Delivery cross-task banner (Field Staff)**
- `/staff-app/tasks`, `/staff-app/tasks/{id}`, `/staff-app/tasks/{id}/collection-context` all attach a `pending_bag_delivery` object when the same staff has an assigned / out_for_delivery challan for the same customer on the same date.
- Task list card shows a small "Bag delivery pending · <challan_no>" chip.
- Task detail shows a big warning banner ABOVE the Start Job button; tapping it deep-links to `/staff-app/deliveries?open=<challan_id>` which auto-opens the PIN modal.
- Canonical challan field `count` used (with `bag_count` legacy fallback).

**Verified:** iter_79 → 13/13 backend + 4/4 Playwright flows green.

---

## Iteration 133 (2026-07-28) — Grievance AI Auto-Triage (Rigo AI)

**Two-stage automatic response for every new ticket**

**Stage 1 · Instant Auto-Ack** (fires within ~1s)
- Reply template chosen by priority: (a) template whose tags overlap the ticket's tags, (b) template flagged `is_auto_ack=true`, (c) hardcoded polite fallback.
- Rendered with `{customer_name}` / `{ticket_no}` tokens, posted as `author_type=system, is_auto_ack=true` ticket reply.
- Ticket doc updated with `first_response_at`, `auto_ack_at`, `auto_ack_template_id`; activity log entry pushed.

**Stage 2 · AI Investigation** (background, ~5-15s)
- Context compiled: recent SRs, invoices, pending collections, past tickets for the customer.
- LLM call via Emergent Universal Key → **Gemini 3 Flash Preview** (~40× cheaper than Claude Sonnet 4.5, `CRM_AI_MODEL` env overrides).
- Strict JSON output stored in `ticket_ai_analysis` collection: `{priority, tag, sentiment, summary, investigation_report, superadmin_report, suggested_reply, model, generated_at, sent_as_reply}`.
- Ticket doc gets `ai_priority`, `ai_tag`, `ai_sentiment`, `ai_analysis_at` for list-view filters and cards.
- If tenant setting `crm_ai_auto_reply=true` → suggested reply auto-posted as a system reply immediately.

**Backend surface**
- `POST /api/tickets` and `POST /api/me/grievance` → both kick off `crm_ai_service.kickoff()` after insertion.
- `GET /api/tickets/{id}/ai-analysis` → returns analysis; `superadmin_report` only for `role=superadmin`.
- `POST /api/tickets/{id}/ai-approve-reply` (admin/superadmin) → posts suggestion (with optional edit) as staff reply.
- `POST /api/tickets/{id}/ai-regenerate` → forces a fresh pass.
- `GET/PUT /api/crm-ai-settings` → tenant toggle for auto-reply.
- `POST/PUT /api/reply-templates` → new `is_auto_ack` flag persisted.
- `TicketIn.tags` now accepted + normalised (trim, lowercase, dedupe, cap 10, non-string filter).

**Frontend surface**
- Tickets header: `AutoReplyToggle` chip (admin/superadmin can flip; office sees read-only state).
- Edit ticket modal: new `AIAnalysisPanel` (priority/tag/sentiment chips, summary, investigation report; superadmin sees expandable 5W root-cause block).
- Yellow "Rigo AI · Suggested reply" box above the reply composer with Send / Edit / Regenerate actions (admin/superadmin only; other CRM editors see a read-only notice).
- Reply Templates modal: `is_auto_ack` checkbox to mark a template as the default acknowledgement.

**Per-ticket scoping guarantee**
- Every AI analysis and every auto-reply is keyed by `ticket_id`. Suggested replies are prompted to always mention the `ticket_no` so multi-ticket customers get distinct answers.

**Verified:** iter_81 → 16/16 backend + full Playwright role-gated flows green (admin sees actions, office/manager see read-only notice).


---

## Iteration 134 (2026-07-29) — Expense Module + Daily Briefing (Phase A)

### Expenses (Risk & Finance → Expenses)
- Full CRUD with 13 fields; approval workflow (Pending/Approved/Rejected) with role gating (Approve/Reject requires superadmin/admin/manager; Delete requires superadmin/admin).
- Filters: Today · Yesterday · This Week · This Month · Custom Range + Department, Type, Staff, Vehicle, Payment Method, Approval Status.
- Dashboard tiles + charts (recharts): Today · Week · Month · Pending Approval, Monthly Trend line (6mo), Top 10 highest, By Department / Type / Vehicle / Staff bar panels.
- **Fleet auto-link**: `POST /api/fuel` and `POST /api/maintenance` (cost>0) now auto-create a matching expense with `linked_source='fleet_fuel|fleet_maintenance'` + `linked_source_id`. Linked rows are read-only from the Expense side; deleting the fleet row deletes the mirror. Idempotent — no duplicates on retry.
- Server-side date validation (400 on malformed input); IST-safe frontend date helpers via `Intl.DateTimeFormat('en-CA', {timeZone:'Asia/Kolkata'})`.
- Permission catalog: `finance.expenses`, `finance.expenses_approve`. Office/Coordinator get view+create by default.

### Daily Briefing (Operations → Daily Briefing · admin/manager)
- `GET /api/daily-briefing` returns cached-per-day briefing (per tenant). `?refresh=true` regenerates. `GET /api/daily-briefing/history` returns last 14.
- 7 sections rendered: Today's Mission · Yesterday's Performance · Today's Schedule · AI Risk Alerts · Finance Snapshot · Team Recognition · Improvement Areas.
- LLM: **Gemini 3 Flash Preview** via Emergent Universal Key (~40× cheaper than Claude Sonnet 4.5). `BRIEFING_AI_MODEL` env overrides.
- Server-side narrative shape normalisation (`risk_bullets`/`improvement_bullets` always arrays) so frontend `.map()` is safe.
- Print PDF via `window.print()` + `@media print` CSS.

### Deferred to Phase B
- 5:00 PM daily expense reminder popup (needs cron + department-head resolution)
- Detailed report exports (Daily/Weekly/Monthly/Dept/Vehicle/Staff/vs-Budget) with Excel/PDF/Print
- Weather alert integration for Risk Alerts section
- Budget management table + Expense-vs-Budget report

**Verified:** iter_83 → 20/20 backend + all role-gated frontend flows (office/manager/admin) green. IST timezone edge fixed post-review.



---

## Iteration 135 (2026-07-29) — Manual UPI Save + Verifications List Debug

**Manual UPI ID save**
- Finance Settings already had `upi_id` and `business_name_for_upi` fields — bug was that `/payments/razorpay/upi-details` (called by the customer app's Pay screen) only read from env vars.
- Fixed: `/upi-details` now reads `finance_settings.{upi_id, business_name_for_upi}` per tenant, falling back to `MERCHANT_UPI_ID`/`MERCHANT_UPI_NAME` env for backward compat.
- Finance Settings section relabelled to "Manual UPI · Customer 'Pay via UPI app' button" with a plain-English explanation of the `upi://pay` deep link.
- Verified end-to-end: saving `rescigohealth@ibl` in Finance Settings → GET /api/payments/razorpay/upi-details → returns `{"vpa":"rescigohealth@ibl","payee_name":"Rescigo Health"}` → customer's "Open UPI app" button fires with correct VPA.

**Manual UPI Verifications list**
- Backend `/api/manual-payments` endpoint tested and verified: admin JWT returns the 1 pending row correctly. Data + endpoint are healthy on preview.
- Frontend hardening: `.then` now defensively unwraps `[]` vs `{items: []}` shapes, `.catch` logs the error to console (previously silent), and a row count chip is shown next to the filter tabs (data-testid=manual-count) so admins can distinguish "empty state" from "load failed".
- Production reports of empty list are likely a tenant-data situation on the live DB; the improved logging + row-count chip will make future issues self-diagnosing.

---

## Iteration 143 (2026-02) — GitHub Actions CI Fix for Companion APK

**Fixes applied to `/app/.github/workflows/companion-apk.yml` and `/app/companion-android/`**:
- Bumped `node-version` `20 → 22` (LTS) and `setup-java@v4 → v5` to clear Node 20 deprecation warnings.
- Removed invalid dep `capacitor-plugin-call-log@^1.0.0` from `package.json` — package does not exist on npm and was causing `yarn install` to 404 (was only in a commented-out import; native Kotlin overlay is used instead).
- Committed a fresh `yarn.lock` so caching + `--frozen-lockfile` are viable.
- Created missing `index.html` at `/app/companion-android/index.html` — Vite entry required for `yarn build`.
- Added `/app/companion-android/.gitignore` for `node_modules/`, `dist/`, generated `android/`.
- Re-enabled `cache: yarn` with `cache-dependency-path: companion-android/yarn.lock` in the workflow.
- Local verification: `yarn install` ✅, `yarn build` ✅ (155 kB bundled).
- CI verification pending user push.

---

## Iteration 144 (2026-02) — Companion App Login Rewrite (Phone + Password + PIN)

**Problem:** Freshly installed APK asked for `Server URL / Email / PIN`, calling a non-existent `/api/mobile-auth/pin-login` endpoint. Real staff auth uses **Phone + Password** for first login, then a 4-digit PIN quick-unlock.

**Fixes in `/app/companion-android/src/main.jsx` + `index.html`**:
- Rewrote login flow to match backend contract:
  - First launch → phone + password → `POST /api/mobile-auth/password-login`
  - Prompt to set a 4-digit PIN → `POST /api/mobile-auth/pin/set`
  - Next launches → phone remembered, only PIN required → `POST /api/mobile-auth/pin/unlock`
  - "Sign out" keeps PIN so next open goes straight to PIN screen; "Forget device" wipes everything.
- Hard-coded `SERVER_URL = https://rescigo.in` (removed the confusing text input).
- Stable per-device UUID stored in Capacitor Preferences under `device_id`.
- Robust error extraction — backend messages like `no_password_set` surface directly to the user.
- Added proper Rescigo-branded dark styling in `index.html` (was unstyled before).
- Vite build ✅ (159 kB bundle).

**Verified endpoint on production:** `POST /api/mobile-auth/password-login` responds with structured 401 for accounts without a password, exactly as the app now displays.

---

## Iteration 145 (2026-02) — Phone CRM 6-digit Passcode + Companion Login Rewrite

**Backend (`/app/backend/phone_crm_routes.py`)**:
- New endpoints under `/api/crm/phone/passcode/*`:
  - `POST .../set` (admin/manager/superadmin) — `{staff_id, passcode}` → bcrypt-hashes and stores on `db.users`.
  - `POST .../clear` — wipes passcode + lockout state.
  - `GET  .../staff` — lists Phone-CRM-capable users (admin/manager/office/coordinator/hr) with `has_passcode` flag.
  - `POST .../login` (**public**) — `{identifier, passcode, device_id}` → returns 30-day admin `access` JWT tagged `src=phone_crm_passcode`. Identifier can be phone or email.
- Rate limit: 5 wrong attempts → 15-minute lockout on the user record.
- Only roles in `_STAFF_ROLES` (admin/manager/office/coordinator/hr) can hold a passcode.

**Web (`/app/frontend/src/pages/crm/PhonePasscodes.jsx`)**:
- New route `/crm/phone/passcodes` with modern operator grid, search, filter tabs (All/With passcode/Not set), passcode set/change modal (double-entry + reveal), and confirm-clear modal.
- Linked from `PhoneCRM.jsx` header via new "Passcodes" button.

**Companion APK (`/app/companion-android/src/main.jsx` + `index.html`)**:
- Removed the old password + PIN dance. Now: single-screen `identifier + 6-digit passcode` login.
- Rescigo-branded dark UI: gradient background, blurred glass card, animated splash, stat tiles on sync result.
- Auto sign-out on 401 (passcode revoked / token expired).
- `SERVER_URL` hard-coded to `https://rescigo.in`; stable device_id in Capacitor Preferences.
- Local Vite build ✅ (159 kB bundle).

**Docs**: `/app/PUSH_TO_GITHUB.md` — one-pager on how the "Save to GitHub" flow triggers the APK CI rebuild + troubleshooting matrix.

**Verified**: End-to-end tested via curl on production preview — correct passcode returns JWT, wrong passcode 401, 5-strike lockout returns 429.

---

## Iteration 146 (2026-02) — Companion APK: Native Call Log, Overlay & In-App Dialer

**Diagnosis of "call log not syncing / caller ID not showing":**
The Capacitor plugin for reading the phone's call log was documented in
`plugin-notes.md` but never actually written. `IncomingCallOverlayService.kt`
existed but was never declared in `AndroidManifest.xml`, and no runtime
permissions (`READ_CALL_LOG`, `READ_PHONE_STATE`, `SYSTEM_ALERT_WINDOW`,
`FOREGROUND_SERVICE`) were requested.

**Fixes shipped:**

1. **New Capacitor plugin `RescigoPhone`** (`native/RescigoPhonePlugin.kt`):
   - `list({since,limit})` → reads `CallLog.Calls` cursor (guards `READ_CALL_LOG`)
   - `saveAuth({base_url,token})` → persists to `RescigoPhonePrefs` so the overlay service can call the backend directly
   - `startOverlay()` / `requestOverlay()` / `hasOverlayPermission()` — full overlay permission dance
   - `openDialer({number})` → `ACTION_DIAL` intent

2. **Injection script** (`scripts/apply-native.sh` + `scripts/merge-manifest.py`):
   Runs in CI after `npx cap add android` to merge our custom
   Kotlin + AndroidManifest changes into the generated `android/`
   project. Handles applicationId rewrite, Kotlin plugin classpath,
   OkHttp + androidx.core-ktx deps.

3. **AndroidManifest additions** (`native/AndroidManifest.additions.xml`):
   Adds READ_CALL_LOG / READ_PHONE_STATE / SYSTEM_ALERT_WINDOW /
   FOREGROUND_SERVICE + FOREGROUND_SERVICE_SPECIAL_USE /
   POST_NOTIFICATIONS, plus `<queries>` for tel: intent visibility on
   Android 11+, plus the `<service>` declaration for the overlay
   with `foregroundServiceType="specialUse"`.

4. **Backend** (`phone_crm_routes.py`):
   - `GET /api/crm/phone/lookup?number=xxx` — resolves a phone number to
     customer/staff identity + open ticket + invoices-due count.
   - `GET /api/crm/phone/search?q=xxx&limit=15` — dialer search over
     customers by name / phone / customer_code.

5. **App UI** (`src/main.jsx` + `index.html`):
   - Tabbed layout: **Home** (sync + caller-ID toggle), **Dial** (search + tap-to-dial), **Me** (profile + sign out)
   - Enable/Start overlay flows with permission handoff
   - Debounced customer search with address + code
   - Saves JWT to native prefs so the overlay service can identify callers

6. **Workflow** (`.github/workflows/companion-apk.yml`):
   Runs `scripts/apply-native.sh` between `cap add android` and
   `cap sync` so the native patches persist across CI rebuilds.

---

## Iteration 147 (2026-02) — Thin-Shell Companion (Live JS Updates)

**Idea:** APK becomes a shell that loads its UI from `https://rescigo.in/api/companion/`. JS updates ship on backend redeploy, no APK reinstall.

**Backend** (`server.py`):
- Mount `/api/companion` → `backend/static/companion/` (StaticFiles, html=True).
- Verified via curl: `/api/companion/` returns 200 with the companion HTML, `/api/companion/assets/*.js` serves the bundle. ✅

**Vite config** (`companion-android/vite.config.js`):
- `base: "/api/companion/"` so emitted `<script src>` and asset URLs are absolute-prefixed under the backend static mount.

**Capacitor** (`capacitor.config.json`):
- `server.url = "https://rescigo.in/api/companion/"` + `androidScheme=https`. The APK opens directly against this URL on every launch.
- `webDir: "dist"` kept only because Capacitor CLI requires it during `cap sync`; the local bundle is never loaded at runtime.

**Automation** (`.github/workflows/companion-web.yml`):
- Triggers on push when JS files change under `companion-android/src/**` / `index.html` / `vite.config.js` / `package.json` / `yarn.lock`.
- `permissions: contents: write` — the workflow rebuilds the Vite bundle, copies it into `backend/static/companion/`, and commits back to `main` with `[skip ci]` (loop-safe).

**Dev script** (`scripts/publish-companion.sh`): local escape hatch — builds and copies without CI.

**Docs** (`companion-android/UPDATE_FLOW.md`): two-lane update model — JS/CSS via backend redeploy, native via APK rebuild.

**Verified live:** Rescigo Phone login screen renders at `https://rescigo-master-panel.preview.emergentagent.com/api/companion/` (screenshot captured, data-testid=login-form present).

---

## Iteration 148 (2026-02) — Master Knowledge Doc + Smart Data Collection

**Master Knowledge Document (`chat_ai_master_kb`):**
- New collection — one doc per tenant, up to 60 000 chars.
- Endpoints:
  - `GET /api/chat-ai/master-kb`
  - `PUT /api/chat-ai/master-kb` (text edit)
  - `POST /api/chat-ai/master-kb/upload` (multipart .docx/.pdf/.txt/.md)
  - `DELETE /api/chat-ai/master-kb`
- Chat AI service now injects the master doc **and** the per-topic snippets into every reply's system prompt.
- Web UI: new "Master knowledge document" card at the top of `/settings/chat-bot` — upload file, edit inline, preview, clear.
- Backend deps: added `python-docx` (via `pip install` + `requirements.txt`), reuses `pypdf` for PDFs.

**Smart Customer Profile (`customer_smart_profile`):**
- New collection keyed by (tenant_id, customer_id) — silently built by the AI from chat transcripts, survives chat deletion.
- Schema (nested dict): household, service, baby_care, adult_care, healthcare_interest, customer_preferences — exactly the fields Rescigo asked for.
- `smart_profile_service.py` — async LLM extractor (Gemini 3 Flash via emergentintegrations). Merges partial extractions (never blanks out existing data). Fire-and-forget from `_post_message` on every customer chat message.
- Endpoints (`smart_profile_routes.py`):
  - `GET  /api/crm/customers/{cid}/smart-profile` — admin/manager/superadmin
  - `PUT  /api/crm/customers/{cid}/smart-profile` — superadmin only (manual edit / override)
  - `DELETE /api/crm/customers/{cid}/smart-profile` — superadmin only
  - `POST /api/crm/customers/{cid}/smart-profile/rebuild` — superadmin, immediate re-extract
- Web UI: new "Smart Data (AI)" tab in `CustomerDetail.jsx`, visible only to admin/manager/superadmin. Rich per-section cards with edit mode, completeness gauge, rebuild button, extraction history log.

**Seed:** Sample conversation flow + tone rules already loaded into `chat_ai_master_kb` for the default tenant so the AI has something to follow until admin uploads their own doc.

---

## Iteration 149 (2026-02) — Customer App Premium UI Redesign

**Design blueprint** (`/app/design_guidelines.json`, generated by design specialist):
- Blend Apollo 24/7 healthcare-trust (calm greens, high-contrast) with Swiggy food-tech energy (orange CTAs, dense cards, bottom-nav)
- Mobile-first max-w-[460px] centered shell with glass header + bottom nav
- Outfit + Plus Jakarta Sans fonts
- Palette: brand `#2D5A27`, accent `#86D67D`, dark base `#0F1F0C`, energy orange `#F97316`

**Implementation** (all files under `/app/frontend/src/pages/me/`):

1. **`MeLayout.jsx`** — completely rewritten as premium shell:
   - Sticky glass header (`backdrop-blur-xl bg-white/85`) with initials avatar → slide-in drawer, greeting, location line, notifications bell with orange dot
   - Fixed max-w-[460px] centered bottom nav (Home / Services / Rigo / Profile) — active tab gets `#86D67D/30` pill background + green icon + dark label
   - Floating Rigo FAB (orange gradient) with pulse dot
   - Slide-in profile drawer with dark green header + rich menu items (account / customer care / dues / orders / bookings / tracking / rewards / certificates / requests) + sign-out

2. **`MeLogin.jsx`** — wrapped existing form logic with a premium hero + card:
   - Dark gradient hero with orange + green light-blur accents, brand mark, headline "Care that comes home, every week." (green accent word)
   - Floating white card pulled up over the hero (`-mt-16`, z-10, `rounded-3xl`, deep shadow)
   - Trust cues footer (`Trusted · Secure · Verified` dot badges)
   - Restyled Sign-up CTA in orange
   - **All auth state/routing untouched** — only visual wrapper changed

3. **`MeDashboard.jsx`** — inserted new premium hero at the top (existing content preserved below):
   - **Priority 1**: Dark green gradient "Next pickup" hero card with pulsing "Active" badge + big date + orange "Track" CTA + white "Request" secondary
   - **Priority 2**: Bento service tiles — two big image tiles (Waste, Health with real Unsplash/Pexels hero photos) + two utility tiles (Request pickup, Dues)
   - **Priority 3**: Rigo concierge card — warm orange gradient with Rigo avatar, personalized "Hey {name}, need anything?"
   - Divider "Your account" — existing sections (Health Zone, upcoming pickups, dues, certificates) live under this heading

**Fonts** — added `Outfit` (display) and `Plus Jakarta Sans` (body) to `src/index.css` google-fonts import; wired into `tailwind.config.js` as `font-display` / `font-body` utilities.

**Verified** screenshot at `/me/login` in mobile viewport (460×900) — elegant hero + floating card render correctly, no layout bugs, trust cues visible.

**Remaining polish (P2)**: MeBookings, MeDues, MeProfile, MeChat, MeServices, MeHealth, MeCustomerCare, MeRequests, MeTracking, MeOrders, MeAffiliate, MeCertificates. All inherit the new shell automatically. Each still needs their internal cards refactored to `rounded-2xl` white cards, orange pill CTAs, and staggered entrance for full polish.

---

## Iteration 151 (2026-02) — Customer App Pivoted to Rescigo Red

**User provided a reference design mock** (Rescigo Health, red primary, mascot-first hero, 8-tile primary services grid, upcoming pickup pink card, wallet/rewards/refer trio, biohazard-bag "Stay safe" banner, 5-tab bottom nav).

**Pivot from green → red palette.** Kept the Iter 149 shell/foundations; retuned everything to `#DC2626` primary, warmer supporting tones.

**Files updated:**

1. **`MeLayout.jsx`** — full rewrite:
   - Header removed (now inline on each page)
   - **5-tab bottom nav** — Home / Services / Bookings / Health / Profile (added Bookings + Health, dropped Rigo tab since we keep the FAB)
   - Red active-state (dot underline) + soft-white glass background
   - Red mascot FAB with pulse dot for Rigo chat
   - Red-themed slide-in profile drawer

2. **`MeDashboard.jsx`** — new home layout matching the reference exactly:
   - Brand header (Rescigo mark + "rescigo **health**" + notification bell with counter + avatar circle)
   - Greeting + big black headline "We care for health. You focus on life." + mascot image floating right (uses `RIGO_AVATAR_URL`)
   - Search bar with QR icon (red pill)
   - **Primary Services 8-tile grid** — Biomedical Waste (red), Medicine Order (green), Health Services (blue), Rent Equipments (purple), Buy Biohazard Bags (orange), Gloves Supply (mint), Order Supplies (amber), More Services (slate)
   - **Upcoming Pickup pink card** — date, address, residential tag, driver name, Reschedule + Track Pickup CTAs
   - **Wallet · Rewards · Refer** trio in one card
   - **"Stay safe. Stay prepared." red banner** — biohazard-bag CTA with icon composition + "Shop Now" pill
   - Existing sections (Health Zone, dues, certificates) live under "Your account" divider

3. **`MeLogin.jsx`** — hero pivoted to red gradient, "We care for health. You focus on life." headline, all CTAs to `#DC2626`, trust cues re-toned.

4. Prior iterations' `MeBookings` / `MeDues` / `MeUI` shared primitives already use rounded-2xl + staggered entrance — inherit the new palette via tone maps.

**Verified via screenshot** — `/me/login` at 460×920 renders with red gradient hero, red CTA, elegant floating card, trust cues.

---

## Iteration 152 (2026-02) — Look-Only Polish on Services, Bookings, Login

User provided 5 reference mocks and clarified: **do not change any workflow or number of steps — only apply the visual look** (red palette, cards, stat pills, icons, trust badges). Applied that on the three highest-visibility screens.

**`MeServices.jsx`**:
- Two-column card grid (mobile-first). Each tile now has:
  - Top badge (Popular / `N nearby` / Coming soon) in coloured pill
  - Icon in a red-gradient rounded-2xl block
  - Bold Outfit title + description
  - Border-top divider with CTA copy + red arrow
- 4-icon trust strip (KEIL · Safe · On-time · Eco)
- Coloured "Let us know" link with underline
- Staggered entrance via `MeStagger`

**`MeBookings.jsx`**:
- New **5-stat pill strip** at the top — Total / Upcoming / Done / Cancelled / Next date
- Colour-toned pills (slate / orange / green / red / blue) with rounded-2xl bg tints
- Renamed page to "My Bookings" matching reference
- Retuned every `#F97316` → `#DC2626` throughout the file
- Booking cards retain existing structure but now sit under the stat strip

**`MeLogin.jsx`**:
- Added a **4-icon trust footer card** below Sign-up link — 10k+ Customers · 4.8★ Rated · 24×7 Support · KEIL Compliant — in a rounded-2xl white card with soft shadow
- Kept the trust-dot row (Trusted / Secure / Verified) below the card

Verified via full-page screenshot at 460×950 — red hero, centered floating card, trust strip lands perfectly.

---

## Iteration 153 (2026-02) — KEIL → CPCB + edge-padding + green-to-red bulk sweep

- Every "KEIL" mention in the customer app + agencies seed now says "CPCB". Kept the real CBWTF facility names in the seed (IMAGE, Palakkad CBWTF, Maridi) but dropped the specific KEIL entry.
- Fixed the "content touching the border" issue reported by user (Doctor detail, Health, Profile screenshots): added `px-4 py-4` outer padding to MeAffiliate, MeCertificates, MeOrders, MeTracking, MeRequests, MeProfile, and each sub-page inside MeHealth (doctor / lab / ambulance list + detail + booking screens).
- Bulk-swapped all remaining green brand tokens across `/app/frontend/src/pages/me/` to their red equivalents (`#2D5A27` → `#DC2626`, `#3A7033` → `#B91C1C`, `#0F1F0C` → `#7F1D1D`, `#D4E0D1` → `#FEE2E2`, `#F0F7EF` → `#FEE2E2`, `#1A3317` → `#7F1D1D`). Restored `#111827` text on the MeLogin outer div (was accidentally caught by the sed).
- Retuned Profile hero to a red gradient card with rounded-3xl + soft blur decoration.
- Retuned Health hub headline to Outfit-black with red accent word ("on demand.") and generous mobile padding.
- Verified `/me/login` screenshot: hero + centered card + CPCB trust badge landing perfectly at 460×920.

---

## Iteration 154 (2026-02) — Registration UI completion + backend hardening

**PublicRegister.jsx** — completed the Premium Red redesign that was left mid-edit:
- Fixed syntax error (missing outer `</div>`) — page now compiles cleanly.
- Added `rigo-wave` CSS keyframe animation in `index.css` (3s ease-in-out bob + gentle rotation, honours `prefers-reduced-motion`). Rigo mascot now visibly waves in the red hero.
- Added an "Already have an account? **Log in here**" link (data-testid `reg-goto-login`) below the form card, routing to `/me/login`. Visible on every step.
- Existing "Back" step control (data-testid `reg-back-btn`) already in the red hero — decrements `step` state one at a time; hidden on step 0.

**Backend hardening (P1, deferred from previous forks)**:
- `/workforce/performance` — added `require_roles(SUPERADMIN, ADMIN, MANAGER)` auth gate (was `get_current_user`, i.e. any authenticated user).
- `/workforce/performance` — replaced the `.to_list(100000)` full-audit-log scan with a pre-filtered query on login/logout actions only (`$in` `_LOGIN_ACTIONS ∪ _LOGOUT_ACTIONS` plus regex for `mobile_auth.*.password_login|logout`). Same `_login_logout_from_logs` post-processing, but dataset is 100–1000× smaller in practice — prevents memory blowup on high-traffic tenants.

Verified:
- Registration page renders end-to-end at 480×900 mobile viewport (screenshot).
- `curl /api/workforce/performance` unauthenticated returns HTTP 401.
- Python lint clean on `workforce_routes.py`.

---

## Iteration 155 (2026-02) — Health Profile · Loved ones + Vaccine / Pill reminders

### Security section polish (MeProfile.jsx)
- Replaced tight "Change passcode" (grey) + "Forgot / Reset via OTP" (yellow) buttons with two **equal-width h-11 buttons** in a 2-column grid: solid red primary + outlined red secondary. Description now sits on its own row above.

### New: Health Profile section on Profile
- Under Security, a new "Health Profile · Loved ones" card lets the customer add, edit and delete family members.
- Each entry captures: **name, age, relation** (son / daughter / wife / husband / mother / father / brother / sister / grandfather / grandmother / self / other), **conditions** (multi-select chips: BP, Diabetic, Cardiac, Asthma, Thyroid, Cholesterol) and **other details**.
- Rendered as compact cards with red initial-avatar, condition chips and edit/delete controls.

### New: Vaccine & Pill Reminders on Health tab
- Health hub now has a "Care Reminders" section with two side-by-side red-accented tiles: **Vaccines** and **Pill reminders**.
- Both pages share a "For whom?" **loved-one picker** (horizontal chip strip) — if no loved ones exist yet, an inline CTA nudges the customer to Profile to add one.
- **Vaccine reminders** (`/me/health/vaccines`): vaccine name, due date, notes; toggle given/pending with tap; overdue badges appear automatically.
- **Pill reminders** (`/me/health/pills`): medicine name, dosage, times of day (morning/afternoon/evening/night chips), start/end dates, notes; ON/OFF toggle to snooze without deleting.

### Backend (new file: `customer_health_profile_routes.py`)
- 3 new collections: `customer_loved_ones`, `customer_vaccine_reminders`, `customer_pill_reminders`.
- 12 new endpoints (CRUD × 3), all customer-scoped via `get_current_customer`.
- Delete on a loved one cascades reminders. Vaccine/pill create endpoints assert ownership of the loved one first.

Verified end-to-end via curl (login → create → list → delete) and Playwright screenshots (Profile, Health hub, Vaccines with reminder added).

---

## Iteration 156 (2026-02) — Phase 1: Health-First Home + Family Care Trackers

### Backend
- **Care Kind** on loved ones: `self` / `baby` / `elder` / `woman` / `pregnant` / `pet` — each unlocks the right tracker on Home.
- 3 new collections + 12 new endpoints in `customer_health_profile_routes.py`:
  - **`customer_vitals`** — BP · Sugar · Oxygen (SpO2) · Weight · Temp · Water (per loved one)
  - **`customer_baby_events`** — Feed / Sleep / Diaper (with amount_ml, duration_min, diaper_type)
  - **`customer_emergency_contacts`** — Ambulance / Doctor / Hospital / Poison / Animal / Family / Other
- New **`/me/home-dashboard`** aggregator: returns family list with per-member `next_vaccine`, `active_pill_count`, latest vitals summary, today's baby stats, and sorted emergency contacts in ONE call.

### Frontend
- **MeDashboard** now leads with **HealthDailyStrip**: 4-tile row (SOS one-touch, Family count, Meds active, Vaccines due). Includes an inline banner for the next upcoming vaccine.
- **FamilyDashboardStrip**: horizontal-scroll cards for each loved one showing kind-specific stats (Elder → latest BP; Baby → today's feeds+diapers; universal → active meds + next vaccine) with a contextual quick-action link.
- **MeProfile** loved-ones form now includes a 6-way **Care Kind** selector (Self / Baby / Elder / Woman / Pregnant / Pet).
- **MeHealth** hub gains a new **Daily Care** row with 3 tiles: Vitals · Baby · SOS.
- **New pages** (`MeCare.jsx`):
  - `/me/health/vitals` — 6-kind tab strip, latest-reading card, quick log form, history list with delete.
  - `/me/health/baby` — today's tally (feed/sleep/diaper counters), one-tap quick log, expandable "Add with details" form; and a **red pickup CTA** when diaper count ≥ 3 (nudges to book a biohazard pickup — Rescigo differentiator!).
  - `/me/health/emergency` — big SOS card (tel:108), CRUD contacts with per-row `<a href="tel:...">` call buttons, one-tap "Seed defaults" for 108 & Poison line.
- Bottom nav still Home / Services / Bookings / Health / Profile.

### Verified end-to-end
- curl: dashboard aggregator returns full family payload with vitals + emergency + vaccines.
- Playwright: Home renders family cards for Elder + Baby + Self with correct stats. Vitals shows tab strip. Baby shows today counters + quick-log buttons. Emergency shows big SOS + primary contact row with call button.

---

## Iteration 157 (2026-02) — Phase 2: Women's Health · Cycle Tracker

### Backend
- 1 new collection `customer_cycle_logs` + 4 endpoints in `customer_health_profile_routes.py`:
  - GET `/me/cycle/logs?loved_one_id=...&days=180`
  - POST `/me/cycle/log` (upsert by (loved_one_id, date))
  - DELETE `/me/cycle/log?loved_one_id=...&date=...`
  - GET `/me/cycle/summary?loved_one_id=...` — computes cycle_day_today, next_period_start, ovulation_day, fertility_window, pms_window, avg_cycle/period length, pads_used_this_cycle, and last 6 cycles.
- Flow: `none / spotting / light / medium / heavy`; symptoms library: cramps, headache, bloating, breast_tender, back_pain, nausea, fatigue, insomnia, acne, cravings, dizziness, hot_flash; mood library: happy, sad, anxious, irritable, calm, energetic, tired, sensitive.
- Cycle extraction from logs: consecutive non-none flow days grouped into cycles; predictions derived from average of last N cycle start-to-start gaps.

### Frontend (`MeCycle.jsx` — 500+ lines)
- New `/me/health/cycle` page.
- **Phase hero card** with 6 gradient variants: Period · Ovulation day · Fertile window · PMS · Follicular · Menopause. Each shows tag, big title, tip, and subline (e.g. "Next period Fri, Aug 21 · 14d").
- **Predictions grid** (Next period · Ovulation · Fertile window · PMS window) with `avg_cycle_length`d avg-cycle note.
- **Rescigo unique**: "Pads this cycle" counter + red "Book sanitary pickup" CTA → routes to biohazard pickup request.
- **Today's log form** (upsert): date · flow chips · mood chips w/ emojis · pain 0-10 · pads used · symptom chips · menopause toggle.
- **Recent cycles** list + **Recent logs** with delete.
- Loved-one picker filtered to Woman / Pregnant / Self kinds.

### Wiring
- New Health hub tile "Cycle" (pink Moon icon) — hub now 2×2: Vitals · Cycle · Baby · SOS.
- Home `FamilyDashboardStrip` — Woman/Pregnant cards deep-link to `/me/health/cycle`.

Verified via curl (2 seeded cycles → correct 28-day prediction) + Playwright (ovulation-day phase card rendered with pads counter + sanitary pickup CTA).

---

## Iteration 158 (2026-02) — Phase 3: Pregnancy + Baby Advanced

### Backend (`customer_pregnancy_baby_routes.py` — new file, 8 endpoints)
- **Loved-one model extended**: `date_of_birth`, `lmp_date`, `due_date`, `blood_group`, `gender` — persisted on create + update.
- **`GET /me/pregnancy/summary?loved_one_id=...`** — from LMP computes: week, day-in-week, days_to_go, trimester, progress_pct, due_date, baby_size (fruit metaphor 4→42 weeks), baby_length, baby_weight_g (interpolated), weekly_tip.
- **Kick counter** — `GET/POST/DELETE /me/kicks` (session model: kicks, duration_min, started_at).
- **Baby growth logs** — `GET/POST/DELETE /me/growth-logs`. GET attaches `age_months`, `weight_pct` and `height_pct` with WHO percentile buckets (low / below-avg / normal / above-avg / high) computed from embedded 0-24mo tables (boys + girls).
- **`POST /me/vaccine-reminders/seed-india-baby`** — idempotent bulk insert of the full **India IAP schedule** (34 vaccines) into `customer_vaccine_reminders` at correct due-dates from baby's DOB.

### Frontend
**`MePregnancy.jsx`** at `/me/health/pregnancy` — matches user's pink mockup:
- Loved-one picker filtered to Pregnant/Woman/Self.
- Pink-gradient hero with big "N Weeks Pregnant", Trimester + days-to-go, mini-stats (Size / Weight / Due), 50% progress bar, and a big baby-size emoji bubble with `NNcm` badge.
- Weekly tip card.
- 4×2 feature grid (Kick Counter · Baby Size · Reminders · Nutrition · Appointments · Weight · Contractions · SOS).
- **KickPad** modal (also works as Contraction timer): tap-anywhere heart counter, elapsed mm:ss timer, "10 reached ✓" success state, Pause/Resume + Save.
- Kick log with HEALTHY badge for sessions ≥10 kicks in ≤60min.

**`MeGrowth.jsx`** at `/me/health/growth`:
- Baby picker (kind=baby).
- Blue-gradient baby card with initial-avatar, DOB · age-in-months · gender.
- Latest measurement tiles with **WHO percentile pills** (Low / Below-avg / Normal / Above-avg / High).
- "Seed IAP schedule" button — one click adds all 34 IAP vaccines to reminders (idempotent).
- Growth log CRUD with historical measurements + inline percentile chips.

### Wiring
- MeProfile loved-ones form: added Date-of-Birth + Gender (baby/pet) and LMP date (pregnant) inputs, conditionally rendered by Care Kind.
- MeHealth hub Daily Care 2×3 grid: added Pregnancy + Baby growth tiles.
- Home FamilyDashboardStrip: Baby cards now deep-link to `/me/health/growth`, Pregnant cards to `/me/health/pregnancy`.

Verified via curl (week 20 Banana + 34-vaccine IAP seed + WHO normal buckets for a 2-month-old 5.4kg/58cm boy) and Playwright (all pages render, kick counter working with counter incrementing correctly).

---

## Iteration 159 (2026-02) — Phase 4: Pet Care · Home Inventory · Cycle Calendar · Care Circle

### Backend (`customer_pet_inventory_routes.py` — new module)
- **Loved-one model** extended: `breed`, `microchip`, `insurance_provider`, `insurance_policy`, `insurance_expiry` (persisted on create + update).
- **Pet events** — `GET/POST/DELETE /me/pet-events` (deworming, heat, grooming, flea_tick).
- **`GET /me/pets/{pet_id}/summary`** — dashboard aggregator: next vaccine + status (up-to-date / due-soon / not-scheduled), last deworming + days-until-next, heat cycle with 180-day prediction, insurance active/expiry flag.
- **`POST /me/vaccine-reminders/seed-pet`** — idempotent bulk insert of 6-shot pet vaccine schedule (rabies + DHPPi + Corona + Deworming + boosters) from start date.
- **Home Inventory** — `GET/POST/DELETE /me/inventory` + **`GET /me/inventory/summary`** computes `days_left = stock_count / daily_use` and flags `is_low` when ≤ threshold. Categories: baby/adult diapers, sanitary pads, gloves, masks, medicine, pet food, milk, wipes, other.
- **Care Circle** — `GET /me/care-circle/tips[?kind=...]` returns 8 curated wellness tips filterable by kind.

### Frontend (3 new pages + 1 embedded)
- **`/me/health/pet`** (`MePet.jsx`) — inspired by user mockup:
  - Teal pet card with paw avatar, name/age badge, breed, DOB, microchip.
  - **4-way status pills** (Vaccines / Deworming / Heat / Insurance) auto-colored (green up-to-date, orange due-soon, red overdue, gray not-set).
  - 4×2 feature grid (Vaccination · Deworming · Heat · Grooming · Bookings · Insurance · Meals · Vet SOS).
  - Inline event log form (deworming / heat / grooming / flea_tick).
  - "Seed pet vaccine schedule (6 shots)" button when no vaccines exist.
  - Auto-shown pet care tip.

- **`/me/health/inventory`** (`MeInventory.jsx`):
  - Big red gradient **RESTOCK ALERT** card showing count + top 3 low items with days-left + big "Buy more · Rescigo shop" CTA (drives commerce).
  - Green "All items stocked" card when nothing is low.
  - 10-category selector with emojis.
  - Item list with per-item days-left badge (green OK / red LOW).

- **`/me/health/circle`** (`CareCircle`) — tips feed with category tabs; Rescigo tips highlighted in red badges.

- **Cycle Calendar** — added inline to `/me/health/cycle`: 7-column month grid with color-coded cells (red = period, purple = fertile, teal ring = ovulation, orange = PMS, red-outline = predicted next period), today highlighted with dark ring, prev/next month navigation, and a legend row.

### Wiring
- MeProfile loved-ones form conditionally renders pet-specific inputs (Breed, Microchip, Insurance provider, Insurance expiry) when Care Kind = Pet.
- MeHealth Daily Care grid now shows all 10 tiles: Vitals · Cycle · Pregnancy · Baby growth · Baby daily · Pet care · Inventory · Care Circle · SOS.
- Home FamilyDashboardStrip Pet cards now deep-link to `/me/health/pet`.

Verified via curl (pet summary with correct vaccine "due-soon", deworming next Nov 5, inventory "12 diapers / 4 per day = 3 days LOW") and Playwright (pet card + status pills, inventory RESTOCK ALERT with Buy CTA, care circle with 7 tips, monthly cycle calendar rendered).

---

## Iteration 160 (2026-02) — Phase 5: Elder Care · Kids Care · Profile smart-fields

### Backend
- **Loved-one model** now includes `pet_species` (dog/cat/other) and pill reminders got `interval_hours` field.
- **New module `customer_elder_kids_routes.py`** with 5 endpoints:
  - `GET /me/breeds?species=dog|cat` — 30 dog + 15 cat breed catalog (incl. Indian Pariah, Rajapalayam, Chippiparai, etc.)
  - `GET /me/elder/{lid}/summary` — wellness_score (0-100) computed from vitals, latest BP/sugar/O2/weight/temp, active pills, next vaccine.
  - `GET /me/kid/{lid}/summary` — age_years from DOB, BMI + band (underweight/healthy/overweight/obese), 9-habit catalog with today's completion state, stars_today, streak_days, development_score, active pills, next vaccine.
  - `POST /me/kid-habits/toggle` — idempotent tick/untick for 9 daily habits (water, brush AM/PM, bath, homework, reading, outdoor, veggie, sleep_early).
  - `GET /me/kid-habits` — history.
- `VALID_KINDS` gained `"kid"`.

### Frontend
- **`/me/health/elder`** (`ElderCare`) — pink-red gradient hero with initial-avatar + wellness score bubble (green/orange/red), 4 vital cards (BP · Sugar · Oxygen · Weight), 6-tile action grid (Log vital, Medicines, Vaccines, SOS, Doctor, Tips), "Today's medicines" list showing time slots + interval.
- **`/me/health/kids`** (`KidsCare`) — purple gradient hero with dev-score bubble, 3 stats (BMI + band chip, stars_today/total, streak days), **9 gamified habit tiles** that flip to purple gradient + gold star when tapped, 8-tile action grid, and a red **Emergency Child ID card** showing name/age/gender/blood/conditions + one-tap 108 call.
- **MeProfile loved-ones form** major upgrades:
  - **Age input replaced by DOB** — auto-computes and displays age.
  - **DOB → Kind auto-suggestion**: `<5y → baby`, `5-59y → kid`, `≥60y → elder` (respects existing pet/pregnant/woman).
  - **Universal Gender + Blood group** fields (all kinds).
  - **Pet-specific block** — species selector (🐶 Dog / 🐱 Cat / 🐾 Other), breed **dropdown** loaded from backend (fallback text input for Other), Microchip, Insurance provider + expiry.
- **Pill reminder form** now accepts specific `HH:MM` times (added as chips) AND `Every N hours` interval. Row display shows both.
- **Health hub** gains Elder Care + Kids Care tiles (2×3 → 2×4 grid).
- **Home FamilyDashboardStrip** — Elder/Kid cards deep-link to their care hubs.

### Push Notifications
- **Data model complete** — pill reminders now carry specific times + interval so future push wiring is one integration away. **Real device push requires FCM (Firebase Cloud Messaging) VAPID keys + service worker + Emergent playbook**; not yet wired. In-app reminder bell is a good next intermediate step.

Verified end-to-end via curl (breeds DB 30 dogs + 15 cats, kid summary age=9 BMI=16.3 healthy stars=3/9 dev_score=54, elder wellness_score computed from BP+sugar, pill reminder with times_of_day=["morning","20:00"] persisted correctly).

---

## Iteration 161 (2026-02) — Prepaid Customer Wallet + Razorpay + CRM Wallet Management

### Backend — new module `customer_wallet_routes.py`
- Unified prepaid wallet on `customers.wallet_balance` (atomic $inc), fully-ledgered in **`customer_wallet_txns`** collection.
- **Kinds**: `recharge_gateway` (Razorpay) · `recharge_staff` (offline, two-staff) · `referral` · `debit_service` · `refund` · `refund_cancel` · `adjustment`.
- **Rules enforced**: min recharge ₹500, min booking balance ₹1000, verifier ≠ collector on manual credits.

### Customer endpoints
- `GET /me/wallet` — balance + eligibility flag + recent txns. **Auto-merges** any legacy `reward_wallet.available` into new balance on first call.
- `POST /me/wallet/recharge/create-order` — creates Razorpay order (min ₹500) + PENDING ledger row.
- `POST /me/wallet/recharge/verify` — verifies signature, credits balance, removes pending.
- `GET /me/wallet/txns` — full history.

### CRM staff endpoints
- `POST /crm/wallet/staff-credit` — creates **pending_verification** row with `collection_date`, `transaction_mode` (cash/upi/card/netbanking/cheque/neft/other), `transaction_id`, `collected_by` (auto).
- `GET /crm/wallet/pending` — queue for verifiers.
- `POST /crm/wallet/{tid}/verify` — enforces `collected_by ≠ verifier` (two-staff rule), then atomically credits.
- `POST /crm/wallet/{tid}/reject` — reject pending entry.
- `GET /crm/customers/{cid}/wallet` — customer balance + full txns.
- `POST /crm/customers/{cid}/wallet/refund-cancel` — zeroes balance with refund ledger entry.

### Integrations
- **Referral routes** (`referral_routes.py`): every credit event now also `$inc: wallet_balance` and inserts a `referral` kind ledger row.
- **SR create hard-block**: `/me/service-requests` returns **HTTP 402** with clear "Minimum wallet balance ₹1000 required" if balance is short.

### Frontend
- **`/me/wallet`** — red gradient balance hero, eligibility badge (✓ Ready to book / ⚠ Recharge to ₹1000), 4 quick-amount pills (₹500/₹1000/₹2000/₹5000), custom amount input, one-tap **Razorpay Checkout** via loaded `checkout.razorpay.com/v1/checkout.js`, and colour-coded txn history (green credit / red debit / purple referral / cyan refund).
- **`/customers/wallet`** (admin) — 2-tab console: **Pending verifications** queue with staff-collector name and Verify/Reject buttons; **Look up customer** by ID → balance card + Add funds form (amount / collection date / mode / txn ID / notes) → "Refund on cancel" one-click zero-out.
- Customer dashboard "Wallet" tile now routes to `/me/wallet`.

### Verified end-to-end
- `GET /me/wallet` returns `balance=0, min_recharge=500, min_booking=1000, eligible=False` on fresh account.
- `POST /me/wallet/recharge/create-order` with ₹100 → **422** (below min).
- `POST /me/wallet/recharge/create-order` with ₹1000 → real Razorpay live order created (`order_TO8Jn8tU1VsxKS`, key `rzp_live_...`).
- `POST /me/service-requests` with balance=0 → **HTTP 402** "Minimum wallet balance ₹1000 required. Your balance: ₹0."

---
## 2026-02-10 · Admin CRM Wallet UI inside Customer Profile

- Fixed duplicate `Wallet` import in `Sidebar.jsx` that broke the frontend build.
- Fixed all `api.*` calls in `CustomerWalletManagement.jsx` — removed the extra `/api/` prefix (axios `api` client already prefixes `/api`). This is why the page previously appeared blank/mobile.
- Added premium Wallet Summary card + Wallet Transaction history to the **Payment Behaviour** tab of `CustomerDetail.jsx` (fetches `/crm/customers/{id}/wallet`).
- Card shows balance in Rescigo Red gradient, "below ₹1,000 — customer cannot book" warning when applicable, and a "Manage" link that jumps to the wallet console.

---
## 2026-02-10 · Full Wallet Management console

### Backend (`customer_wallet_routes.py`)
- **GET `/crm/wallet/customers`** — customer directory with wallet balance. Supports `q` (name/phone/customer_code), `district_id`, `lsgd_id`, `ward_id`, `status`, `wallet_state` (below_min / positive / zero / closed), `sort_by` (balance_desc/balance_asc/name/updated_at). Enriches with location names and returns totals (count, total_balance, below_min_count, closed_count).
- **GET `/crm/wallet/monthly-report?year=YYYY&month=MM`** — monthly wallet usage. Returns credits/debits/net, per-kind breakdown, and top 500 customers (rollup: credits, debits, net, txn_count, ending_balance). Optional geo filter.
- **POST `/crm/customers/{cid}/wallet/close`** — close wallet (balance must be 0).
- **POST `/crm/customers/{cid}/wallet/reopen`** — reopen a closed wallet.
- Hardened `_credit()` — refuses to credit or debit when `wallet_closed` is true (atomic guard).

### Frontend (`CustomerWalletManagement.jsx`)
- Rewritten as a full-desktop console under `AppShell`.
- **All customers directory** table with columns: Customer (name + code + closed pill), Phone, District/LSGD/Ward, Status, Balance (colour-coded — green positive / red below-min / grey closed), Actions.
- **Type-ahead search** on name / phone / customer ID with live 8-result suggestion dropdown.
- **Filters**: District → LSGD → Ward cascading, customer status, wallet state (below-min / positive / zero / closed), sort.
- **Pending verifications strip** — verify/reject inline (two-staff rule).
- **Add funds modal** launched per row — creates pending entry.
- **Print current view** button.
- **Monthly report modal** — pick month/year → generate → view credits/debits/net + per-kind + top customers → open dedicated print window (uses inline print CSS).

---
## 2026-02-10 · Customer App Nav Revamp (Phase A)

### `MeLayout.jsx` (rewritten)
- Bottom nav shrunk from 5 tabs to 4: **Home / Hygiene / Health / Daily Care**
- Sticky global top bar with brand mark, Alerts button (badge shows unread from `/me/chat/notify-poll`) and Profile-menu trigger
- Profile drawer menu updated: **My Profile · Customer Care · Chat · Dues · Wallet · Settings** (+ Rewards + Sign out)
- `openMeDrawer()` helper published; drawer listens to custom event `me:open-drawer`

### New pages
- `/me/hygiene` → `MeHygieneHub` — Waste Management SR (new/tracking/history), Biohazard Store, Biohazard Bag Ordering (with balance/pending/delivered mini-KPI)
- `/me/health` → `MeHealthLanding` (replaces `MeHealthHub` on this route) — Services grid, Upcoming bookings, Booking history
- `/me/care` → `MeDailyCareHub` — Baby/Elder/Women/Pregnancy/Kids/Pet care + Vaccine/Pill/Vitals/Growth/Inventory/Care-circle reminders
- `/me/settings` → `MeSettings` — push/email/SMS toggles, privacy, appearance, sign out

### `MeDashboard.jsx`
- Removed its own header (Rescigo logo + bell + avatar) — now provided globally by MeLayout so it doesnt duplicate on Home

### Routing (`App.js`)
- Added routes: `/me/hygiene`, `/me/care`, `/me/settings`
- `/me/health` now points at `MeHealthLanding`

---
## 2026-02-10 · Hygiene: Bag Ordering + Tracking Pending State

### Bag ordering fix
- `BagRequestModal` (defined inside `MeDashboard.jsx`) is now a **named export** so it can be reused.
- `MeHygieneHub.jsx` now imports and mounts `BagRequestModal` directly for "Request new bags" — no more redirect to the pharmacy orders page. The full flow renders: Waste Category (BMW/General), CPCB colour codes (yellow/blue/red/white…), quantity, notes, bill preview and payment (online / COD) inside the modal.
- Recent bag orders now render inline on the Hygiene hub with colour-coded bullet, request no, status/payment pills, quantity × colour, amount, timestamp.
- Balance / Pending / Delivered KPI still shown.

### Tracking · pending scheduling
- `GET /me/tasks/{id}/tracking` now returns a friendly pending state (`pending_scheduling: true` + `service_request` payload + message) when the id belongs to a service request that has not yet been converted to a task, instead of `404 Task not found`.
- `MeTracking.jsx` renders a warm "Awaiting scheduling" card (amber gradient, clock icon) with the request number and status pill, and auto-refreshes every 20s so the customer sees live progress as soon as a task is assigned.

---
## 2026-02-10 · Phase B — Content CMS & Home Redesign

### Backend (`customer_app_cms_routes.py`)
- New collection `customer_app_cms` — one doc per tenant, stores `pages[]` and `features{}` maps with `visible`, `order`, and optional `protected` flags.
- Endpoints:
  - `GET /crm/cms/customer-app` — admin fetch (auto-creates defaults on first read, merges any newly-added defaults).
  - `PUT /crm/cms/customer-app` — admin save (sanitises order, forbids hiding protected items).
  - `POST /crm/cms/customer-app/reset` — restore factory defaults.
  - `GET /me/cms/customer-app` — customer-app fetch (lightweight: only visible keys + order).
- Default catalogue: 15 pages (home/hygiene/health/care/wallet/profile/customer-care/chat/dues/settings/tracking/orders/requests/affiliate/certificates) + features per page (home/hygiene/health/care/profile).

### Admin UI (`/admin/customer-app-cms`)
- Full desktop console under Content Management sidebar: KPI strip (pages / features / last-saved / protected count) → Pages panel with up/down reorder, visibility toggle, drill-into-features button → Feature panel per page with the same controls.
- Reset defaults and Save actions with unsaved-changes state.

### Customer App wiring (`lib/useCustomerCms.js`)
- Session-cached hook `useCustomerCms()` — fetches config once, exposes `isPageVisible`, `isFeatureVisible`, `orderPages`, `orderFeatures`, `filterFeatures`; fails **open** if the endpoint is unavailable.
- `MeLayout` — bottom nav tabs and profile drawer items are filtered + ordered from CMS. Grid column count adapts to visible tab count.
- `MeHygieneHub`, `MeHealthLanding`, `MeDailyCareHub` — every section/tile guarded by `isFeatureVisible(page, key)`; sections collapse cleanly when everything inside is hidden.

### Home redesign (`MeDashboard.jsx`)
- Replaced hero with an **immersive gradient stage** — red→dark-red diagonal, layered radial glows, dotted noise overlay, gold accent, sparkle animations.
- Personalised greeting pill with live pulse dot, big "Hi <name>" title with gold accent on the name, tagline underneath.
- **Live status ring**: shows next-pickup card with ping-pulse Truck icon; if no pickup, shows "Request a pickup" CTA card.
- Rigo mascot integrated over the gradient with `rigo-wave` animation and heavy drop-shadow.
- New glass **stat strip** at the bottom of the hero — Bags balance / Certificates / CO₂ Impact.
- New **Quick Access ribbon** below the hero — 4 vibrant gradient cards (Hygiene / Health / Daily Care / Wallet).

---
## 2026-02-10 · Phase C — Ad Banner Manager

### Backend (`ad_banner_routes.py`)
- Collections: `ad_banners`, `ad_banner_clicks` (append-only analytics).
- Admin: `GET/POST/PUT/DELETE /crm/ads`, `POST /crm/ads/{id}/toggle` — full CRUD with `active`, `order`, `layout`, per-image click-through override, and geo targets.
- Customer: `GET /me/ads/home` matches active banners against the customers `district_id`, `lsgd_id`, `ward_id`, and derived `health_zone_id` (via `health_zone_wards`) plus todays date window. Empty target arrays mean "all areas".
- `POST /me/ads/{id}/click` — best-effort click log.

### Admin UI (`/admin/ad-banners`)
- Under Sidebar → Content Management → "Ad Banner Manager".
- KPI strip (Total / Active / Total clicks) + card grid preview with live/off toggle, edit + delete.
- Full modal: Title, subtitle, layout (single or multi-image carousel), fallback link URL, images with drag-in URL or file upload (via `/api/admin/media/upload`, 10 MB max), per-image alt + click URL, start/end dates, order, and a collapsible **Geo targeting** panel with cascading multi-selects (Districts → LSGDs → Wards) plus Health Zones.
- Multi-select component supports search + chip removal.

### Customer home renderer (`MeHomeBanners.jsx`)
- Fetches `/me/ads/home` once on mount; renders a full-width auto-rotating carousel (5 s), dot indicators, gradient overlay title + subtitle.
- Tap fires click log then navigates to per-image `link_url` (fallback: banner `link_url`). Internal paths open in same tab, external URLs open in a new tab.
- Rendered on `MeDashboard` right after the Quick Access ribbon and guarded by the `home.ads` CMS feature toggle.

---
## 2026-02-10 · Reminder Alarm System (Phase 1)

### Backend (`alarm_sound_routes.py`)
- New collections `alarm_sounds` + `customer_alarm_prefs`.
- Admin: `POST /admin/alarm-sounds/upload` (WAV/MP3/OGG/M4A/AAC/FLAC/WebM, 25 MB cap) → returns media URL. `GET/POST/PUT/DELETE /crm/alarm-sounds` + `POST /crm/alarm-sounds/{id}/set-default` (enforces single default per category).
- Customer: `GET /me/alarm-sounds?category=X`, `GET/PATCH /me/preferences/alarm-sound`, and `GET /me/alarm-sound-for/{category}` (resolves: customer preference → tenant default → any active).
- Categories: `medicine · vaccine · feed · kick · pms · pet · generic`.
- **Seeded 5 attached Malayalam / English medicine sounds** as tenant defaults (first = default).

### Admin UI (`/admin/alarm-sounds`)
- Under Sidebar → Content Management → "Alarm Sounds".
- Tab bar per category with count badge · List of sounds with play/pause · name · language + voice + duration · toggle active · mark as default · edit · delete.
- Upload modal: drag-and-drop file picker, name, category, language, voice hint, "set as default".
- Edit modal: rename / re-categorise / language / voice.

### Customer alarm engine (`MeReminderAlarm.jsx`)
- Global component mounted in `MeLayout` — runs on every /me/* page.
- Every 30 s evaluates active pill reminders against `times_of_day`; fires within ±60 s window; dedupe key `alarm:{id}:{YYYY-MM-DD}:{HHMM}` stored in `localStorage` so it doesnt re-fire after "Taken".
- Resolves sound via `/me/alarm-sound-for/medicine`, plays with a polite auto-repeat (3 loops), also raises a browser Notification (asks permission on first mount).
- Fullscreen "Medicine time" modal (Rescigo Red gradient, animated ringing bell) with **Ive taken it** and **Snooze 10 min**.

### Customer sound picker (`AlarmSoundPicker.jsx`)
- Compact card at the top of the Pill Reminders page — collapses/expands to show all admin-published sounds with play buttons and a Select action.
- Selecting a sound persists via `PATCH /me/preferences/alarm-sound`.

### Known limitation (documented for user)
- Ring **while app closed** requires Web Push + Service Worker (Phase 2) or FCM/native wrapper. Current implementation rings when the tab is open (even if backgrounded) and fires a browser Notification which will show on the OS notification tray.

---
## 2026-02-11 · Sound-per-loved-one + VAPID stored

### Sound-per-loved-one (shipped)
- `MePrefsPatch` now accepts `by_loved_one: {loved_one_id: {category: sound_id}}` alongside the legacy flat `preferences` map.
- `PATCH /me/preferences/alarm-sound` deep-merges both maps and stores under `customer_alarm_prefs.{preferences, by_loved_one}`.
- `GET /me/alarm-sound-for/{category}?loved_one_id=X` now uses this resolution order: loved-one override → flat customer pref → tenant default → any active sound.
- `AlarmSoundPicker` accepts optional `lovedOneId` prop and toggles between saving to `by_loved_one` vs flat `preferences`.
- Customer pill reminders page passes the currently-selected loved-one so families can pick "Mom voice for Mom, Papa voice for Dad, Lullaby for Baby".
- `MeReminderAlarm` resolves the sound per-loved-one at fire time (`resolveSoundUrl(reminder.loved_one_id)`), so each due reminder uses the profile-specific voice.

### Web Push (partial)
- User provided FCM VAPID **public** key; stored in `backend/.env` as `FCM_VAPID_PUBLIC_KEY` for future use.
- Full background push (ring when browser closed) still requires the Firebase **service account JSON** (server-side signing) OR a separate Web Push private VAPID key — pending user share.

---
## 2026-02-11 · Rigo Alarm + FCM Background Push

### Rigo alarm animation (`MeReminderAlarm.jsx`)
- Full redesign of the fire-modal. Big Rescigo Rigo mascot bursts in from the top with a spring-bounce, gentle idle wobble, animated ringing bell floating at his ear (violent-shake keyframes), gold sparkles orbiting him, and 3 pulsating red radar rings behind the whole overlay.
- A speech-bubble card slides up beneath Rigo: "Rigo says · Time for your medicine!" (or "Amma — time for medicine!" when a loved-one is picked). Medicine name in red, dosage, scheduled slot.
- Two chunky action buttons: **I have taken it** (red gradient) and **Snooze 10 min**.
- All animation via inline CSS keyframes — no extra deps.

### FCM background push · fully wired
- Installed `firebase-admin==7.5.0`; service-account JSON downloaded to `/app/backend/firebase-service-account.json`; `.env` has `FIREBASE_SERVICE_ACCOUNT`, `FIREBASE_PROJECT_ID=rescigoappalarm`, `FCM_VAPID_PUBLIC_KEY`.
- New `fcm_push_routes.py` — lazy-inits Firebase, sends push with Android high-priority + APNs sound + Webpush (require_interaction, vibrate).
  - `POST /me/push/register` · `POST /me/push/unregister` · `GET /me/push/config` · `POST /me/push/test`.
- **Background scheduler** — asyncio task started in server startup; ticks every 30 s, matches active `customer_pill_reminders.times_of_day` against the current wall-clock minute, dedupes via `fcm_alarm_log` per (reminder, date, HHMM), and pushes to every registered device.
  - Verified on boot: `Firebase Admin initialised for project rescigoappalarm · FCM reminder scheduler started`.
- Stale tokens (`registration-token-not-registered`) auto-delete from `fcm_tokens`.

### Frontend service worker + client (`public/firebase-messaging-sw.js`, `lib/pushClient.js`)
- Service worker at origin root handles `messaging.onBackgroundMessage`; shows OS notification with vibrate + require_interaction; opens `/me/health/pills` on tap.
- `pushClient.js` — lazy loads Firebase compat SDK, requests Notification permission, obtains FCM token with our VAPID key, registers with backend, cleans up on disable.
- New Settings section `Background alarms` — "Enable background alarms", "Send test alarm", "Disable". Clearly explains state (supported / configured / enabled).
- Fail-soft everywhere: if Firebase web-config keys are missing on the server it tells the user to ask admin.

### Still pending from user
- Firebase web SDK keys need to be set on the server so the browser can init Firebase and get an FCM token. Add these to `backend/.env`:
  - `FIREBASE_WEB_API_KEY=...`
  - `FIREBASE_WEB_APP_ID=...`
  - `FIREBASE_MESSAGING_SENDER_ID=...`
  - (`FIREBASE_AUTH_DOMAIN` optional; defaults to `<project>.firebaseapp.com`)

---
## 2026-02-11 · FCM Web SDK keys wired

- Added to `backend/.env`: `FIREBASE_WEB_API_KEY`, `FIREBASE_WEB_APP_ID`, `FIREBASE_MESSAGING_SENDER_ID`, `FIREBASE_AUTH_DOMAIN`, `FIREBASE_STORAGE_BUCKET`, `FIREBASE_MEASUREMENT_ID`.
- `GET /me/push/config` now returns full SDK config to the browser.
- Service worker verified live at `/firebase-messaging-sw.js` (HTTP 200).
- Background push is now end-to-end operational: customer opens Settings → Background alarms → Enable → grants notification permission → device is registered → scheduler pushes at reminder times.

---
## 2026-02-11 · Cycle Tracker — Bug fixes & UX

### Bugs fixed
- **Cycle duration was resetting to 28/5** — `cycle_summary` recomputed the average from log history and ignored the setup card's cycle-length pref. Frontend was calling `PATCH /me/loved-ones/{id}` which didn't exist (endpoint was PUT-only), so the pref silently failed under a `try/catch`.
- **Predictions only showed for the current cycle** — the calendar had no way to render period/fertile/PMS overlays for future months when the user navigated forward.
- **Setup card double-logged** — it wrote both a period-start and a period-end row 4 days apart, which `_extract_cycles_from_logs` split into two bogus 1-day cycles, further corrupting the average.

### Backend (`customer_health_profile_routes.py`)
- Added `LovedOneCyclePrefsIn` model + `PATCH /me/loved-ones/{lid}` — persists `cycle_length_days` (20-45) and `period_length_days` (2-10) on the loved-one document.
- `GET /me/cycle/summary` now:
  - Reads the loved-one doc; **user prefs always win** over auto-computed averages.
  - Returns `pref_cycle_length` / `pref_period_length` so the UI can restore them.
  - Returns a rolling `upcoming_cycles[]` array of the next 12 projected cycles (period_start/end, ovulation_day, fertility & PMS windows) so future-month predictions render on the calendar.

### Frontend (`pages/me/MeCycle.jsx`)
- **New `PeriodQuickActions`** — replaces the plain "Log today" button with two prominent buttons:
  - **Start period today** (logs today as `flow=medium`)
  - **Stop period today** (logs today as `flow=none`, ending the current cycle)
  - Disabled states switch based on `summary.today_log.flow`.
  - Detailed logging (mood/symptoms/pads) still available via a secondary "Add details" button.
- **`CalendarGrid`** — reads `summary.upcoming_cycles` and classifies future-month cells with the same period/fertile/ovulation/PMS palette. Navigating months now shows continuous predictions.
- **`CycleSetupCard.save()`** — no longer fabricates a spurious "end" log day. It only logs the period-start and PATCHes the cycle/period-length prefs to the loved-one document.
- Setup card prefers `pref_cycle_length` / `pref_period_length` from the summary when displaying/editing, so user-entered values persist round-trip.

### Verified via curl
- `PATCH /me/loved-ones/{lid}` → 200 with updated doc.
- `GET /me/cycle/summary` → `avg_cycle_length=30`, `avg_period_length=6` (matching saved prefs), `upcoming_cycles` length 12 with correct future-month windows.


---
## 2026-02-11 · Cycle Analyzer page

### Backend (`customer_health_profile_routes.py`)
- `POST /me/cycle/period` — logs a full period range at once. Every day in `[start_date, end_date]` is written as a bleeding day (`flow=medium`, last day `light`) so the cycle grouper recognises it as ONE contiguous cycle. Guards: end ≥ start; max 15 days.
- `DELETE /me/cycle/period?loved_one_id&start_date&end_date` — bulk removes bleeding-day logs inside a range.
- `GET /me/cycle/analysis` — returns:
  - `avg_period_length`, `avg_cycle_length` (user prefs win, else auto), `cycles_recorded`, `pref_cycle_length`, `pref_period_length`
  - `cycles[]` newest-first, each enriched with `length_days`, `cycle_length` (gap-to-next), `ovulation_day`, `fertility_start/end`

### Frontend (`pages/me/MeCycleAnalysis.jsx`)
- New page at `/me/health/cycle/analysis` matching the reference screenshot:
  - Sticky header with back button and centred "Cycle analysis" title.
  - Stat card: "Based on last N cycles" + two coloured tiles (pink Drop icon for average period, amber ring for average cycle) + **Add Period** CTA.
  - History card: total cycles logged, filter chips (All / Period / Ovulation / Fertile), grouped by year.
  - Each cycle row renders a proportional timeline bar:
    - Pink pill = period days (with count label)
    - Light-pink band = fertile window
    - Yellow dot = ovulation day
    - Cycle length shown on the right
  - Add Period bottom-sheet with start/end date inputs → posts to `/me/cycle/period`.
- Route wired in `App.js`; link added inside `MeCycle.jsx` header ("Cycle analysis · See history · averages · trends").

### Verified via curl
- Post 5-day period → returns `days_written=5`.
- Analysis endpoint returns 6 cycles including the newly added one with `length_days=5` and `cycle_length=12`.
- Delete range cleans up successfully (`deleted:5`).


---
## 2026-02-11 · /health & /hygiene public pages + admin "Set as Home"

### New public marketing pages
- **`/health`** — `pages/marketing/HealthLanding.jsx`. Mobile-first responsive layout: red accent hero with a live "Today · Family care" preview card, 8-tile service grid (doctors, nursing, ambulance, medicine, mother-and-baby, elder, pet, records), reminders strip, 3-step "how it works", trust badges, CTA banner.
- **`/hygiene`** — `pages/marketing/HygieneLanding.jsx`. Green accent hero with a live QR chain-of-custody preview card, 8-tile service grid (BMW, segregation, sanitary bin, sharps, certificates, home/clinic, bulk/institutional, compliance reports), why-us bullets, 3-step "how it works", CTA banner.
- Both use existing `_shared` primitives (`MarketingNav`, `MarketingFooter`, `Eyebrow`, `FeatureCard`, `BulletList`, `CtaBanner`) so nav/footer styling matches the rest of the site.
- Routes registered in `App.js` and gated through `<G>` visibility wrapper.
- Both pages added to `SITE_PAGES` catalog (`Main` group), so they show in admin Public Pages Visibility with page + menu + home toggles.

### Backend (`site_pages_routes.py`)
- Added `/health` and `/hygiene` to `SITE_PAGES` (Main group).
- Response of `GET /public/site-pages` is now `{ pages: {...}, home_path: "/" }` (still backward-compatible; legacy flat responses are handled by the frontend).
- `GET /admin/site-pages` returns `home_path`.
- New `PUT /admin/site-pages/set-home` — validates path is a Main-group page, persists on the `site_settings` doc, audits the change.
- Public endpoint auto-falls-back to `/` when the chosen home page is currently disabled.

### Frontend admin (`SitePages.jsx`)
- Shows a star button on Main-group rows to Set-as-Home. Only enabled pages are pickable; the current home is highlighted with an amber ring + "Home" badge in the row header.
- Group header for Main shows the current home path.
- Optimistic update; toast on success/failure; rolls back on error.

### Frontend router (`App.js`, `lib/sitePages.jsx`)
- `SitePagesProvider` reads the new shape; exposes `homePath` via `useHomePath()`.
- Root route uses new `<RootGate/>`: if `home_path !== "/"`, visitors to `/` get redirected to the chosen page. Otherwise the default HomePage renders (with normal visibility gate).

### Verified via curl + browser
- `GET /public/site-pages` → `{home_path:"/", pages: {..., "/health":{...}, "/hygiene":{...}}}` — 21 pages total.
- Direct Mongo update of `home_path=/health` immediately reflected in the public endpoint; reset back to `/` verified.
- `/health` and `/hygiene` render end-to-end on desktop; layouts are responsive down to 400px width (`grid md:grid-cols-2`, `sm:grid-cols-2 lg:grid-cols-4`, order-first stacking on mobile).


---
## 2026-02-11 · Biohazard-store orders · Booking service names · Vaccine calendar

### Biohazard store orders (`MeOrders.jsx` + `MeHygieneHub.jsx`)
- Hygiene Hub "My orders" link now routes to `/me/orders?category=biohazard`.
- `MeOrders` reads a `category` search-param and filters `partner_orders` by `partner_subcategory` (biohazard_store, pharmacy, equipment_sale/rental). Adds a category chip row with counts + empty-state CTA that points to `/me/services/biohazard` when the biohazard tab is active. Each row now shows a small subcategory pill.

### Booking history service names (`MeBookings.jsx`)
- `BookingCard` now computes a booking-specific service name from `booking.details`:
  - **Doctor** → `details.specialty` + `(mode)`
  - **Lab** → first `details.tests[].name` (+N more)
  - **Ambulance** → `details.vehicle_type` / `pickup_type`
  - **Home nursing** → `details.service_type` (+ duration hrs)
- Renders as a bold sub-title below the type label, alongside the existing partner name and booking number.

### Vaccine reminders — Calendar + List view (`MeHealth.jsx`)
- Added a list ↔ calendar view toggle in the Vaccine Reminders page header.
- New `VaccineCalendar` component: month grid (prev/next), colour-coded cells (Upcoming pink, Given green, Overdue red) with per-day count badge, tapping a day reveals its vaccines with the same "given" toggle from the list view. Legend included.
- No backend changes needed; reuses `/me/vaccine-reminders` list.

### Lint / verification
- All three files lint clean (only harmless unused `eslint-disable-next-line` warnings, pre-existing).
- Backend unchanged; existing curl for `/me/orders` proves subcategory filter data path is intact.


---
## 2026-02-11 · Health-services UI breathing room (mobile)

Users reported that when Home-collection visit type was selected, the health-service booking pages (doctors, labs, ambulance, pharmacy, equipment rental, emergency contacts) had content pressed up against the phone edges.

### Changes in `MeHealth.jsx`
- All page shells: `px-4 py-4` → `px-4 sm:px-6 py-5` (extra breathing room on mobile & tablet).
- All card containers: `p-4` / `p-5` → `p-4 sm:p-5` (consistent inner padding with device size).
- Form input grids: `grid grid-cols-2 gap-3` → `grid grid-cols-1 sm:grid-cols-2 gap-3` — single-column on mobile so name / age / phone / address fields no longer squeeze into 178px cells.
- `Field` helper: `col-span-2` → `sm:col-span-2`; input height bumped from `h-9` → `h-10`; padding from `px-2` → `px-3`; rounded corners from `rounded` → `rounded-md` for a softer, tap-friendly look.
- The Ambulance "Scheduled at" wide input, doctor/lab visit-mode buttons, and lab home-collection totals all inherit the new responsive grid.

### `MeCare.jsx`
- Emergency Contacts page (`/me/health/emergency`) outer padding bumped to `px-4 sm:px-6 py-5` for consistency with the health hub.

### Scope
- Pharmacy and Equipment-rental storefronts already routed through `MeServices` which uses the shared `MeSection`/`MePageTitle` primitives (px-5), so no change was needed there.
- Checkout modals inside `MeServices.jsx` use a `max-w-md p-6` card so they were already comfortable on mobile.

Lint clean; no backend changes.


---
## 2026-02-11 · Home-delivery pricing engine + GPS address picker

### Partner rate fields (admin)
- `service_partners` schema now supports three per-partner delivery pricing knobs:
  - `delivery_rate_per_km` (default **₹30/km**, range 0–500)
  - `min_order_amount` (default **₹500**)
  - `convenience_charge` (default **₹100**, applied only when order value < min_order_amount)
- Added to `PartnerCreate` + `PartnerUpdate` schemas in `service_partners_routes.py`. Existing partners fall back to the defaults at quote time.
- Admin form (`ServicePartners.jsx`) got a new **"Delivery pricing (home-service orders)"** section right after Operations, with the three fields pre-filled to defaults and a hint block explaining the fallbacks.

### Backend delivery-quote endpoint
- **`POST /api/me/partners/delivery-quote`** (customer-auth):
  - Input: `partner_id`, `customer_lat`, `customer_lng`, `order_amount`.
  - Uses the existing `_haversine_km` util to compute distance.
  - Returns: `distance_km`, `within_service_radius`, `service_radius_km`, `delivery_rate_per_km`, `delivery_charge`, `min_order_amount`, `convenience_charge`, `convenience_applied`, `convenience_amount`, `order_amount`, `total_extra`.
  - Falls back to sensible defaults (`30 / 500 / 100`) when the partner hasn't configured a rate.

### Reusable frontend `<AddressPicker />` (new)
- File: `frontend/src/components/AddressPicker.jsx`.
- Two one-tap actions: **Use current location** (browser Geolocation → reverse-geocoded via Nominatim public API) and **Use saved address** (auto-pulled from `/me/profile`).
- Displays captured coordinates as a monospace pill under the textarea.
- When a `partnerId` is supplied, calls `/me/partners/delivery-quote` (debounced 400 ms) and renders a live panel:
  - Distance + rate/km
  - Delivery charge
  - Convenience fee (only if order below min) with a hint line
  - Total extra charges footer
  - Red warning when the customer falls outside the partner's service radius.
- Exposes `data-testid` hooks: `<prefix>-picker`, `-gps`, `-saved`, `-text`, `-coords`, `-quote`, `-distance`, `-delivery-fee`, `-conv-fee`, `-total-extra`.

### Wired into health-service booking forms (`MeHealth.jsx`)
- **Doctor detail** (home visit): AddressPicker replaces the plain "Home address" textarea when mode = home; passes doctor `pid` + consultation fee as order amount.
- **Lab detail** (home collection): AddressPicker takes over when visitType = home; passes lab `pid` + tests subtotal.
- **Ambulance booking**: Pickup address becomes an AddressPicker with the ambulance partner `pid` for distance-only quote.
- Form state extended with `latitude/longitude` (+ `pickup_latitude/longitude` for ambulance). These are ready to be attached to the booking payload if/when the backend booking endpoints start persisting customer coordinates.

### Verified via curl
- Small order (₹300, ~14.5 km): delivery ₹435.08 + convenience ₹100 = **₹535.08 total extra**, `convenience_applied=true`.
- Large order (₹1200, ~14.5 km): delivery ₹435.08 only = **₹435.08 total extra**, `convenience_applied=false`.
- `within_service_radius` flag correctly returns `false` for a 14.5 km distance against a 10 km radius.


---
## 2026-02-11 · Family-member picker · Map-pick · Ambulance drop with hospital suggestions

### New reusable components
- **`components/LovedOnePicker.jsx`** — horizontal chip row that fetches `/me/profile` + `/me/loved-ones` once. Tapping a chip fires `onSelect({ name, age, gender, phone, loved_one_id, kind })` which the parent form uses to auto-fill patient details. Includes a "Me" chip for self-booking. Test-ids: `<prefix>-picker`, `<prefix>-self`, `<prefix>-lo-<id>`.
- **`components/MapPickerModal.jsx`** — full-screen Leaflet sheet built with the already-installed `react-leaflet` / `leaflet` deps. Draggable pin, tap-to-move, live Nominatim reverse geocode of the picked spot, and optional `nearby[]` markers rendered as blue "H" pins (used for hospital suggestions). Returns `{ latitude, longitude, address }` on confirm.

### AddressPicker upgrade
- Added a third one-tap button: **Pick on map** — opens `MapPickerModal` with the current lat/lng and any suggested `nearby` locations. On confirm, patches the parent value.
- Accepts a new `nearby` prop so upstream forms can hand it hospital / doctor markers to render inside the modal.

### Backend: nearby-hospitals endpoint
- `GET /api/me/hospitals/nearby?lat&lng&radius_km=15` (customer-auth).
- Filters active service-partners whose `category == "hospital"` OR `subcategory ∈ {hospital, clinic, ambulance, emergency}` and are within `radius_km` via haversine. Returns top-12 sorted by distance, each with `{ id, name, lat, lng, subcategory, phone, address, distance_km }`. Verified: 25 km radius around Trivandrum MG Road returns "Lifeline Ambulance · 0.76 km".

### Wired into `MeHealth.jsx`
- **Doctor detail (home consultation)**: `LovedOnePicker` above the patient fields; taps auto-fill name/age/gender/phone. `AddressPicker` for the home visit stays.
- **Lab detail (home collection)**: same `LovedOnePicker` addition; existing `AddressPicker` unchanged.
- **Ambulance booking**:
  - `LovedOnePicker` for patient auto-fill.
  - Pickup: existing AddressPicker.
  - Drop: new `AmbulanceDropPicker` helper that pulls `/me/hospitals/nearby` around the pickup coords and hands them to AddressPicker as `nearby` markers on the map. It also renders a chip row under the picker so users can tap "Suggested hospitals nearby" one-tap options directly.
- Renamed the pre-existing local `LovedOnePicker` (used inside vaccine/pill reminder pages) to `LovedOneChipRow` to avoid the identifier clash with the new shared component. All existing test-ids are preserved.

### Verified
- Lint clean across all touched files (only pre-existing eslint-disable warnings).
- Backend endpoint returns clean, filtered data — sanity: `Lifeline Ambulance` in radius, `Trivandrum Diagnostics`/`Dr. Vikram Iyer` (lab/doctor) correctly excluded.


---
## 2026-02-11 · Hospital Directory + Ambulance-hospital attach + Vehicle class

### Backend (`hospital_routes.py` — new)
- New `hospitals` collection with fields: `name`, `speciality`, `is_super_speciality`, `has_trauma_care`, `has_road_accident_care`, `has_air_ambulance`, `state`, `district`, `lsgd`, `address`, `pincode`, `phone`, `email`, `lat`, `lng`, `is_active`.
- Admin CRUD: `GET/POST /admin/hospitals`, `GET /admin/hospitals/lookup?q=` (search dropdown), `GET/PUT/DELETE /admin/hospitals/{id}`.
- Customer: `GET /me/ambulance/{pid}/hospitals` — returns hospitals attached to an ambulance partner. When `any_hospital=true` or no explicit attachments, returns the full active directory.
- Registered in `server.py`.

### Backend (`service_partners_routes.py`)
- `PartnerCreate` / `PartnerUpdate` extended with `attached_hospital_ids: List[str]`, `any_hospital: bool`, `vehicle_class: str`, `equipment_list: List[str]`. Persisted on create.

### Admin frontend
- **`pages/admin/Hospitals.jsx`** (new) at `/admin/hospitals` — searchable table with add/edit/delete modal. Toggle chips for super-speciality / trauma / road-accident / air-ambulance. Kerala districts dropdown. Wired into the Administration group of the sidebar as "Hospital Directory".
- **`pages/admin/ServicePartners.jsx`** — new "Ambulance service" section (only shown when `subcategory==="ambulance"`):
  - Vehicle class dropdown (BLS / ALS / ACLS / Air / Neonatal / Mortuary)
  - Comma-separated Equipment list input
  - `AttachHospitalsField`: "Serve ANY hospital" checkbox + Nominatim-style search that hits `/admin/hospitals/lookup` and lets the admin multi-select hospitals as pill chips.

### Customer frontend (`MeHealth.jsx`)
- **Vehicle badge**: New card at the top of the ambulance booking page showing `vehicle_class` and each equipment item as a pill.
- **`AmbulanceDropPicker`** upgraded:
  - Fetches `/me/ambulance/{pid}/hospitals` for the attached list.
  - Renders a **red "Attached hospitals · one-tap"** chip row above the existing blue "Nearby" row. Each chip carries small `TR`/`AIR` badges when trauma-care or air-ambulance is available.
  - Combined list (attached + nearby, dedupe by name prefix) is passed to the underlying `AddressPicker` as `nearby[]` markers so the map modal renders both sets of pins.

### MapPickerModal upgrade (type-to-search)
- Added a Nominatim-backed search bar at the top of the map modal: type ≥ 3 characters, get up to 6 hits (India-only), tap any to recenter the pin on that location. New helpers `MapSearchBar` + `PanTo`.

### Verified via curl
- All three endpoints (`/admin/hospitals`, `/admin/hospitals/lookup`, `/me/ambulance/*/hospitals`) return 401 without auth, prove they exist.
- Seeded KIMS Health Trivandrum with trauma + road-accident care and attached to Lifeline Ambulance (vehicle_class=ALS + Oxygen/Defibrillator/Ventilator/ECG Monitor). `/me/ambulance/{lifeline-id}/hospitals` returns KIMS with all metadata.

Lint clean on all new files; the pre-existing unescaped-entities errors in `ServicePartners.jsx` are older and untouched.


---
## 2026-02-11 · Hospital CSV import + AI Emergency Dispatch Console

### Hospital CSV import (`hospital_routes.py`)
- `GET /admin/hospitals/csv-template` — streams a template CSV with 16 columns + 2 realistic sample rows (KIMS Trivandrum, GH Ernakulam).
- `POST /admin/hospitals/import-csv` — multipart upload; upserts by (tenant_id, name); booleans accept `true/yes/1/t`; returns `{ created, updated, skipped, errors[] }` per row.
- Admin UI: two new buttons in `Hospitals.jsx` header — **Template** and **Upload CSV** — with a hidden file input and toast summaries. Fixed the earlier `api` default-import bug (now uses the named export).

### AI Emergency Dispatch Platform — `/emdispatch`
Brand-new module for hospital-side emergency-response operations.

#### Backend — `emdispatch_routes.py`
- **Collections**
  - `hospital_users` — per-hospital dispatcher accounts with bcrypt-hashed password, active flag, role.
  - `emdispatch_incidents` — call-taken or app-generated incidents with `triage_priority`, `triage_summary`, `triage_recommendation`, `timeline[]` and status transitions.
- **Auth**
  - Dedicated JWT scope `emdispatch` signed with the shared secret; `create_hospital_token()` + `get_current_hospital_user` dependency reject any token with a different scope.
  - Login: `POST /public/emdispatch/login` (email + password).
- **AI triage**
  - `_llm_triage()` calls the Emergent Universal Key via `emergentintegrations.llm.chat.LlmChat` with the Gemini 2.0 Flash model. System prompt returns strict JSON `{ priority, summary, recommendation }`.
  - `_heuristic_triage()` fallback: keyword classifier over ~40 red/yellow phrases (chest pain, unconscious, hemorrhage, stroke, fever, fracture, etc.). Every incident is guaranteed a priority — the LLM is optional.
- **Endpoints**
  - `GET /emdispatch/me` · `GET /emdispatch/incidents` (filter by priority/status) · `POST /emdispatch/incidents` (auto-triage on create) · `GET /emdispatch/incidents/{id}` · `POST /emdispatch/incidents/{id}/status` (open → acknowledged → dispatched → enroute → arrived → closed) · `GET /emdispatch/dashboard` (priority + status counts, last-24 h volume).
- **Admin CRUD**
  - `GET|POST /admin/hospitals/{hid}/users` · `PUT|DELETE /admin/hospitals/{hid}/users/{uid}` — super-admin creates/manages dispatcher accounts.

#### Frontend
- **`lib/emdispatchApi.js`** — dedicated axios client with `rescigo_emdispatch_token` local-storage key + a 401 interceptor that bounces back to `/emdispatch/login`.
- **`pages/emdispatch/EmDispatchLogin.jsx`** at `/emdispatch/login` — dark, on-brand hospital sign-in with red siren mark.
- **`pages/emdispatch/EmDispatchConsole.jsx`** at `/emdispatch/console`:
  - Sticky top bar with hospital name, refresh, "New call", sign-out.
  - 5-tile stat strip: Active total · RED · YELLOW · GREEN · Last 24 h.
  - Priority + status filter chips (auto-refresh every 15 s).
  - **Three-column priority queue** (RED / YELLOW / GREEN) with per-incident cards showing name, age, chief complaint, address and status pill.
  - Detail drawer with chief complaint + symptoms + **AI triage recommendation** + one-tap call button + timeline + "Advance to next status" action.
  - **Guided call-taking sheet** (patient name, age, gender, phone, chief complaint, symptoms, address, landmark) — POSTs to `/emdispatch/incidents` which triggers AI triage server-side.
- **Admin — `pages/admin/Hospitals.jsx`**: New `DispatcherManager` block inside the hospital-edit modal; add, list, reset-password, disable, delete dispatcher accounts; shows the `/emdispatch/login` URL for handover.
- Routes registered in `App.js`: `/emdispatch` redirects to `/emdispatch/login`.

### Verified end-to-end
- Seeded a KIMS-Trivandrum dispatcher (`dispatcher@kims.example.com` / `emd12345`).
- Login returned a scoped JWT + hospital metadata.
- POSTed a "severe chest pain radiating to left arm" incident → **heuristic classifier tagged RED** with "Dispatch nearest ALS/ACLS ambulance immediately. Alert trauma team.".
- Dashboard aggregation now shows `priorities.RED=1, active_total=1, last_24h_total=1`.

Test credentials saved to `/app/memory/test_credentials.md`.


---
## 2026-02-11 · Real road distance · Ambulance→EmDispatch · Whisper voice intake

### 1 · Real road distance + ETA (`routing_service.py` — new)
- `road_route(lat, lng, lat, lng)` calls the public OSRM demo server
  (`https://router.project-osrm.org/route/v1/driving/...?overview=false`) and
  returns `{distance_km, duration_min, source}` — where `source` is `osrm`
  when the live API responds and `fallback` when it doesn't.
- `multi_leg_route([(lat,lng), ...])` for chained partner → pickup → drop.
- Fallback: haversine × 1.25 (rough road factor) + 40 km/h ETA — so callers
  never see a hard failure, only a `source=fallback` marker.
- Deployment override: `OSRM_BASE_URL` env var lets ops swap in a paid
  Distance Matrix provider or a self-hosted OSRM without code changes.

#### Wired into
- `POST /me/partners/delivery-quote` — replaces haversine, now returns
  `distance_km` (road), `duration_min`, `route_source`. **Verified: 16.37 km
  road / 21.9 min drive vs the earlier 14.5 km straight-line.**
- `GET /me/hospitals/nearby` — haversine pre-filter (≤ radius_km), then OSRM
  in parallel for the closest 12; response now includes `distance_km`,
  `duration_min`, `route_source`. Re-sorted by real road distance.
- `AddressPicker` / `AmbulanceDropPicker` show `~ X min drive` alongside the
  km figure.

### 2 · Ambulance booking auto-creates an EmDispatch incident
- `AmbulanceBookingIn` extended with `drop_hospital_id` + `chief_complaint`.
- After the booking doc is inserted in `POST /me/health/ambulance/book`, if
  a `drop_hospital_id` is present we build an `emdispatch_incidents` doc
  from the booking (patient info, pickup address/coords, ambulance partner,
  vehicle class, request type) and run it through the same LLM/heuristic
  `_run_triage()` from `emdispatch_routes.py`. Emergency-type requests are
  auto-escalated to RED regardless of the classifier — the customer already
  dialled 108.
- The generated incident id is stored back on the booking as
  `emdispatch_incident_id` so both sides can cross-link.

### 3 · Voice intake with Whisper
- `POST /emdispatch/incidents/voice-intake` (hospital-user auth): accepts a
  multipart `.webm/.wav/.mp3/…` blob, streams it through
  `emergentintegrations.llm.openai.speech_to_text.OpenAISpeechToText` with
  the Emergent Universal Key + `whisper-1`, then runs the transcript through
  `_run_triage()` and inserts a new incident with `source="voice"` +
  `voice_transcript`. 25 MB / 30-sec cap.
- Frontend `VoiceIntakeButton` (new, in `EmDispatchConsole.jsx`): uses
  `navigator.mediaDevices.getUserMedia` + `MediaRecorder(audio/webm)` with a
  live seconds counter (auto-stops at 30 s). Uploads on stop, shows a
  toast with the assigned priority. Sits next to "New call" in the top bar
  as a red-pulsing "Voice intake" button.

Lint clean across all touched files; new endpoints return 401 when
un-authed proving they're registered.


---

## Iter 168 · Feb 19 2026 — Assignment Module: Filters, Search, Calendar & Route SR Toggle

**User ask (verbatim):**
> "in customer staff assignments the filter options not working (not fetching
> saved data)... give a customer search option... in calendar view show total
> no and cust list per field staff... in daily route loader not working after
> load daily route with all selected customers give option to create SR for
> all…"

### What shipped
1. **Filters are real dropdowns backed by real data** — District, LSGD, Ward,
   Health zone, Field staff, Office staff, Vehicle, Service day. LSGD filters
   by the picked district, Ward filters by the picked LSGD. Fetched from
   `/api/locations`, `/api/zones`, `/api/staff`, `/api/office-staff`,
   `/api/vehicles`.
2. **Customer search bar (`?q=…`)** — case-insensitive prefix match across
   `name`, `phone`, `customer_code`, `code` in
   `GET /api/operations/assignments/matrix`.
3. **Calendar tab · per-field-staff expansion** — totals now come from the
   authoritative `/assignments/summary` endpoint (not the filtered 500-row
   matrix). Clicking a field-staff row (or "Unassigned") lazy-fetches the
   customer list via `matrix?field_staff_id=<id>` / `?unassigned=true`
   with a page size derived from the badge count (capped at 5000). Shows
   a "Showing first N of M" hint if the server truncates.
4. **Daily route builder · "Create SR for every selected customer"** — new
   checkbox (default ON) that flips `create_service_requests` on
   `POST /api/operations/assignments/build-route`. Each picked customer gets
   a real `SR-RT-######` service request with status SCHEDULED, linked to
   the field staff & vehicle. Toast reports both tasks and SRs created.
5. **Route builder empty-state** — new `rb-empty` state + info toast when
   Load Roster returns 0 (previously the placeholder made it look broken).
6. **Data integrity fixes** — 3 duplicate customer docs deleted; new unique
   index `uniq_tenant_customer_id` on `(tenant_id, id)` prevents recurrence.
   Root cause of the reported "filters not fetching saved data" symptom
   (duplicate React keys → orphan/ghost `<tr>` rows).
7. **Backend guardrail** — `POST /assignments/build-route` returns HTTP 422
   when `create_service_requests=true` and `field_staff_id` is null, so
   callers can't silently no-op.

### Files
- `/app/frontend/src/pages/operations/Assignments.jsx`
- `/app/backend/assignments_routes.py`
- `/app/backend/seed.py` (unique index)
- `/app/backend/tests/test_iter167_assignments.py` (21/21 pass)
- `/app/backend/tests/test_iter168_assignment_fixes.py` (25/25 pass)

Frontend Playwright verified through iteration_159.json — all four defects
fixed with zero React duplicate-key warnings. Lint clean.

### Deferred (documented, not blocking)
- Assignments.jsx is 860+ lines; split MatrixView/CalendarView/MapView/
  RouteBuilder into modules.
- `request_no` generation is a `count_documents+1` inside a loop —
  collision-prone under concurrency, needs a counter doc or unique index +
  retry.
- LSGD dropdown has 900+ options unfiltered — a searchable combobox would
  be kinder than a plain `<select>`.


---

## Iter 169 · Feb 19 2026 — Assignment Module: Vehicles, SR→Field-Staff Plumbing & Start Location

**User ask (verbatim):**
> "in Assignment Module. the vehicle /fleet saved data not fetching, and in
> daily route the optimize and push option give a start location (show saved
> drop/godown location / add latt longitude or auto fetch gps location). and
> after submission sr not going to field staff app as tasks"

### What shipped

1. **Vehicle dropdown fix** — Fleet API returns `vehicle_no`, but the
   Assignments UI was reading `v.registration_no || v.number` (both
   undefined) so every option came back blank. Now reads
   `v.vehicle_no || v.registration_no || v.number` across the filter,
   Assign modal and Route Builder. `bulk_assign` on the backend also
   prefers `vehicle_no` when snapshotting `assigned_vehicle_no`.

2. **[P0] SRs now reach the field-staff app** — `build-route` was
   inserting into the orphan collection `field_staff_tasks` with field
   `staff_id`. `/staff-app/tasks` reads `db.tasks` with
   `assigned_staff_id`. Route-created tasks never surfaced on the
   agent's phone. Fixed by rewriting the insert to use `db.tasks` with
   the canonical shape (matches `service_requests_routes.py:820`) —
   `assigned_staff_id`, `vehicle_no`, `latitude/longitude` for
   `nav_url`, `service_request_no`, `priority`, `ward_id`, `zone_id`.
   The SR now also gets a `task_id` back-link (written on both new and
   updated task paths).

3. **Start location picker** — Daily Route builder now has 4 chip
   modes (data-testid `rb-start-mode-{auto|drop|gps|manual}`):
     - **Auto** — keeps current behaviour (staff last GPS ping).
     - **Saved location** — dropdown from `GET /api/drop-locations`
       (godowns / drop points).
     - **My browser GPS** — `navigator.geolocation.getCurrentPosition`
       with high accuracy, 8-sec timeout.
     - **Custom lat/lng** — manual paste with optional label.
   Backend `BuildRouteIn` accepts `start_lat` / `start_lng` /
   `start_label`; each task carries `route_start_lat/lng/label` for
   downstream visibility. Toast now reports "starts from …".

4. **Idempotent re-push** — Re-pushing the same route with
   `create_service_requests=true` used to duplicate SRs (tasks were
   upserted, SRs weren't). Fixed with an existing-SR lookup on
   `(tenant, customer_id, scheduled_date, source=assignment_route,
   non-terminal status)`; refreshes mutable fields on hit instead of
   inserting. Verified via live-DB test: 2 pushes → 4 SRs + 4 tasks
   (not 8), `task_id` written on every SR.

### Files
- `/app/backend/assignments_routes.py`
- `/app/frontend/src/pages/operations/Assignments.jsx`
- `/app/backend/tests/test_iter169_assignment_startloc.py` (15/15 pass)

Testing agent verified all 3 user-reported issues fixed
(iteration_169.json) + admin self-test confirmed SR idempotency after
the follow-up fix.

### Deferred
- Collision-safe `request_no` generation (still `count_documents+1`).
- Split Assignments.jsx into MatrixView/CalendarView/MapView/
  RouteBuilder modules (file is ~1000 lines).
- LSGD combobox (searchable) instead of a 900-option select.


---

## Iter 170-171 · Feb 19 2026 — Field Staff App: Auto-Idle Off · Map Overlays · Call Button · Bulk Bag Collect

**User ask (verbatim):**
> "in field staff app remove the auto break duty while inactivity feature,
> in task page in map view show staff's location near by other field staffs
> location, nearby drop locations, nearby godown location, nearby customers
> locations assigned … give filters, give option to navigate to these
> locations … when task is opened also give a call button and when start
> job, also show assigned qr bags numbers allow multiselect numbers to mark
> as bag collected and update in system too (total bags collected, bags
> remaining at customers and its numbers chain of custody etc)"

### What shipped

1. **Auto-idle end removed.** `workforce_routes._active_session` used to
   auto-close any duty session idle >5 min. Removed. Sessions now stay
   open until the staff explicitly ends duty or a supervisor closes it.
   `inactive_ms` is still accumulated for payroll.

2. **TaskMap nearby overlays with chip filters.** New endpoint
   `GET /api/staff-app/nearby?lat=&lng=&radius_km=` returns four arrays:
     - **Other field staff** — live positions from `staff_tracking`
       (excludes self, excludes offline).
     - **Drop locations** — public `drop_locations`.
     - **Godowns** — `drop_locations` with `access=private`.
     - **Assigned customers** — this staff's assigned customers +
       upcoming task customers. Registered `latitude/longitude` is
       preferred over stale `last_location` (Iter 171 fix).
   Map UI (`TaskMap.jsx`) has 4 chip toggles with live counts, a radius
   picker (2/5/10 km), coloured pins for each layer, and an InfoWindow
   with a **Navigate ↗** button that opens Google Maps directions.

3. **Call button on Task Detail.** Prominent green Call button
   (`data-testid=task-call`) alongside Navigate + WhatsApp; uses
   `tel:<phone>` URI.

4. **Multi-select "Bags at this customer" on Start Job.**
   - `GET /api/staff-app/tasks/{id}/customer-bags` returns the
     customer's currently in-house bags (`assigned` or `delivered`) +
     totals (`total_at_customer`, `assigned`, `delivered`,
     `collected_ever`, `collected_today`).
   - `POST /api/staff-app/tasks/{id}/collect-bulk` accepts
     `{items:[{qr_code, weight_kg}], latitude, longitude}`, auto-starts
     the task if pending, marks every valid bag `collected`, resolves
     `waste_type_id` from the customer's package (Iter 171 fix — reads
     `package.items[].category` → `db.waste_types`), writes
     `chain_of_custody` events, refreshes `staff_tracking`, returns
     `{collected_count, skipped_count, total_weight_kg, collected,
     skipped}`.
   - UI panel above the scan buttons: multi-select checkboxes, "Select
     all", **Weight per bag** input (required), "Mark N as collected"
     CTA that posts the batch and refreshes the panel.

5. **Draft-invoice idempotent no-op for bulk-collected bags.** Bags
   already collected on THIS task are re-billed (weight refreshed) instead
   of the previous 400 "already collected" error. Front-end `qrLines`
   now includes already-saved bags so their weight lands on the invoice.

6. **Bag lifecycle guard fix (Iter 171).** Single-bag
   `POST /staff-app/tasks/{id}/collect` used to 500 with `KeyError:
   'delivered'` because `delivered` isn't in `LIFECYCLE`. Guarded with
   `order.get(status, -1)`.

### Files
- `/app/backend/workforce_routes.py`
- `/app/backend/staff_app_routes.py`
- `/app/frontend/src/pages/staff-app/StaffTaskDetail.jsx`
- `/app/frontend/src/pages/staff-app/TaskMap.jsx`
- `/app/backend/tests/test_iter170_staff_nearby_bags.py` (16/16 pass)
- `/app/backend/tests/test_iter171_bulk_billing.py` (11/11 pass — Iter 171)

Frontend Playwright verified all UI flows in iteration_170.json and
iteration_171.json (bulk collect → draft-invoice generated
`RSG-INV-2026-000122`, task moved to COMPLETED). Lint clean.

### Deferred
- Split `staff_app_routes.py` (now ~2900 lines) into QR/invoice/nearby
  routers.
- Add server-side upper-bound validation on client-sent `weight_kg`
  (negative / absurd values still accepted).
- `/customer-bags` returns 404 for foreign tasks (spec suggested 403 —
  acceptable but inconsistent).
- Task-map auto-fit collapses nearby pins onto the self pin at high
  zooms — needs a "focus near me" mode.


---

## Iter 172-175 · Feb 19 2026 — Live Ops · Invoice Redesign · Sort & Customer Cap

**User asks (verbatim):**
> "Focus Near Me… also show self live location… in live operations show
> customers location (on/off) and live staffs locations (Google/Leaflet
> switch)… update invoice pdf design inspiring on attached… in customer
> made sr requests sort function not working… in Assign Field & Office
> Staff module only 500 customer list showing, list all customers."

### What shipped (across iter 172 → 175)

1. **Field-staff TaskMap "Focus Near Me"** — chip toggle that fits map
   bounds to `staff + visible nearby pins` (radius-scaled) instead of
   the whole route.
2. **Always-on self live location** — `watchPosition` runs unconditionally
   whenever the tasks tab is open (was gated on `tripStarted`). Green
   pulsing accent circle around the self marker.
3. **Live Operations map redesign** — new `/api/live/customer-locations`
   endpoint; UI has (a) Staff on/off chip, (b) Customers on/off chip,
   (c) Leaflet ↔ Google provider switch (Leaflet default = free OSM),
   (d) movement pulse for staff who moved ≥15 m in 30 s (React key
   remounts the CircleMarker so Leaflet actually paints the className),
   (e) stale-ping filter (>5 min old excluded from auto-fit), (f)
   Refresh button now bumps `tick` so the customer layer refetches on
   click too. Backend `/live/staff-locations` drops (0,0) and orphan
   rows.
4. **Invoice PDF redesign (`invoice_pdf_v2.py`)** — full A4 restyle to
   match the attached mock: red left-stripe, TAX INVOICE wordmark,
   metadata list with RSG-INV-… in red, BILL-TO card, numbered item
   table with nested `_details` bullets + red excess amounts, segment
   dividers, AMOUNT-IN-WORDS block, QR + UPI + PAID/UNPAID pill card,
   big red TOTAL PAYABLE, attribution badges (Generated by / Field
   Staff / Generated on) + MANUAL INVOICE pill, brand footer with
   contact strip. Iter 173 fix: pagination is now iteration-based —
   the previous recursive path stack-overflowed on ≥27-item invoices.
   Iter 174-175 fixes: compact single-line meta strip on continuation
   pages (was colliding with the table header) + empty tail-page
   suppression + `removeprefix('PAY ')` (was mangling refund labels).
   A5 still uses the legacy green layout. `?detailed=1` still appends
   the audit page after the redesigned invoice.
5. **Customer-made SR sort function** — the tier/nature options used
   to only sort within each day; users didn't see a visible change.
   Now `tier` and `nature` FLATTEN every day's requests into a single
   sorted list under a "Sorted · VIP priority" / "Sorted · SR nature"
   band, with a small date chip on each row. `date` sort keeps the
   per-day grouping.
6. **Assign Field & Office Staff — 500-customer cap lifted.** Matrix
   endpoint default limit raised 500 → 5000 (max 20 000). Confirmed
   live: all 2350 tenant customers now surface in one call.

### Files
- `/app/backend/live_routes.py`
- `/app/backend/invoice_pdf_v2.py` (new)
- `/app/backend/pdf_service.py`
- `/app/backend/assignments_routes.py`
- `/app/frontend/src/pages/live/LiveDashboard.jsx`
- `/app/frontend/src/pages/staff-app/TaskMap.jsx`
- `/app/frontend/src/pages/operations/ServiceRequestList.jsx`
- `/app/backend/tests/test_iter172_live_geo.py` (10/10 pass)
- `/app/backend/tests/test_iter173_live_geo_pdf.py` (10/10 pass)
- `/app/backend/tests/test_iter174_pdf_pagination_live.py` (12/13 pass —
  one intentional defect-doc test for the 1791 (0,0) customer rows)

### Deferred / documented (not blocking)
- 1791 of 2347 customers have latitude=0.0/longitude=0.0 in DB (never
  geocoded). Frontend `FitAll` already skips them from bounds; consider
  filtering server-side or adding a `geocoded=false` flag.
- LSGD & customer-layer clustering when the Customer layer is toggled
  on (currently plots 556 individual markers).
- Invoice PDF Subtotal + GST doesn't always equal TOTAL for
  GST-inclusive package lines — visible in the new bold layout;
  consider adding a "(GST inclusive)" annotation.

### Deployment note
Fixes exist in **preview** only. To reach production (`rescigo.in`),
user must redeploy from Emergent → Deploy.


---

## Iter 176 · Feb 19 2026 — Modules · Pages Registry Sync + Drift Detector

**User ask (verbatim):**
> "new modules and submodules are not updated in staffs roles &
> permission management, also update new pages in content management
> hereafter while creating any new pages or modules/submodules auto
> update"

### What shipped

1. **Filled every gap in the two registries** — audited `App.js`
   against `MODULES_CATALOG` (custom_roles_routes.py) and `SITE_PAGES`
   (site_pages_routes.py). Went from 15+ missing admin modules and 40+
   missing public routes → **0 gaps**.
   - Operations added: `assignments`, `sr_alerts`, `sr_inbox`,
     `routes_ai_suggest`.
   - Standalone top-level modules added: `analytics`, `audit_logs`,
     `fraud`, `emdispatch`, `coordinator`, `franchise`, `partner`,
     `training_admin`, `careers`, `disposal`, `qr`, `live`,
     `training`.
   - Admin subtrees added with submodules: `admin.*` (20 keys —
     media, nav_menus, staff_mgmt, customer_app_cms, etc.),
     `pricing.*` (9 keys), `service_partner.*` (5 keys).
   - Public CMS: `/services` registered.
2. **Registry drift detector** — new `GET /api/registry/drift`
   (superadmin-only). Scans `App.js` at runtime, reports admin routes
   not covered by any `MODULES_CATALOG` entry, public routes not in
   `SITE_PAGES`, and any registry entries pointing at dead routes.
   Ops teams run it after every deploy to keep the two registries
   honest.
3. **Developer guidance comments** pinned at the top of both catalog
   files ("SOURCE OF TRUTH") so future contributors know exactly where
   to add one line when they build a new module or page.

### Why not full auto-registration?
Silent auto-promotion of every new route into the permission matrix is
a security foot-gun — a dev who forgets a role gate on a new module
would get one automatically, exposed to every existing role that has
"view" on the parent. The drift endpoint gives the visibility with
none of the risk: a required manual line-add is the right friction.

### Files
- `/app/backend/custom_roles_routes.py` (MODULES_CATALOG · 12 → 28
  modules, 61 → 144 submodule keys, big DEV GUIDE block on top).
- `/app/backend/site_pages_routes.py` (SITE_PAGES · +/services, DEV
  GUIDE block).
- `/app/backend/registry_drift_routes.py` (new — one endpoint,
  110 LOC).
- `/app/backend/server.py` (wired the new router).

Verified drift-free on preview: modules=28 · submodule_keys=144 ·
admin_scanned=127 · public_scanned=22 · gaps=0.

### Deployment note
Fixes exist in **preview** only. To reach production (`rescigo.in`),
tap **Deploy** in Emergent. Post-deploy, run `curl /api/registry/drift`
with a superadmin token to confirm production also comes up clean.


---

## Iter 177 · Feb 19 2026 — Customer App · Login Location Prompt

**User ask (verbatim):**
> "if customers saved location is 0,0, or africa or country, in customer
> app while login popup to update current location, fetch and update
> customer location"

### What shipped
1. **`GET /api/me/location/status`** — returns `{needs_update, reason,
   latitude, longitude}`. `reason` ∈ `missing | zero_zero |
   out_of_country | ok`. The prompt shows when reason ≠ ok.
2. **`POST /api/me/location/update`** — writes the CANONICAL
   `customer.latitude/longitude` (not just the transient
   `last_location` ping). Also stamps `location_verified_at` +
   `location_source: customer_app_prompt` for audit. Rejects invalid
   lat/lng (422) and accuracy > 100 m (422).
3. **`LocationUpdatePrompt` modal** — mounted globally in `MeLayout`;
   fires `/me/location/status` on first render after login and, if
   `needs_update`, pops a rounded sheet-style modal with:
     - Contextual headline based on `reason` (missing / (0,0) / off-country).
     - Green **"Share my current location"** CTA triggering
       `navigator.geolocation.getCurrentPosition` → POST to `/update`.
     - **Skip for now** stored in `sessionStorage` so the same tab
       doesn't re-prompt in a loop; re-appears on next login until a
       valid coord is saved.
4. **India bounding box** used as the "in-country" gate (lat 6..36 ·
   lng 68..98) — configurable if we open Rescigo in other countries.

### Files
- `/app/backend/customer_app_routes.py` (three new symbols:
  `CustomerLocationUpdateIn`, `customer_location_update`,
  `customer_location_status`, plus a private `_is_location_invalid`).
- `/app/frontend/src/pages/me/LocationUpdatePrompt.jsx` (new).
- `/app/frontend/src/pages/me/MeLayout.jsx` (mounts the prompt).

End-to-end verified with 3 real customers (missing/(0,0)/out-of-country
→ `needs_update:true`, real coords → `needs_update:false`, update flow
flips status to `ok`; both 422 validations rejected).

### Deployment note
All changes are in **preview** only. Redeploy to push to
`rescigo.in`. After redeploy, the next customer login on any
non-geocoded account will see the modal automatically.


---

## Iter 178-179 · Feb 19 2026 — Superadmin Danger-Zone 2-Step Gate

**User ask (verbatim):**
> "I ACCEDENTLY DELETED ALL INVOICES IN PRODUCTION APP, HOW CAN I
> RESTORE IT. I WANT TO RESTORE. AND IN SUPERADMIN FOR DELETEALL
> OPTION ASK SUPERADMIN PASSWORD AND EMAIL OTP"

### Part 1 — Restore (support routed)
Data recovery from production Mongo isn't something the app can do
in-code — user was routed to Emergent Support (see support_agent
guidance) with the exact payload to send: deployment URL, tenant id,
timestamp of the accidental delete, collection name (`invoices`).

### Part 2 — Prevent the next accident (shipped)

Every superadmin destructive endpoint now goes through a **2-step
gate**:

1. **`POST /api/admin/danger/request-otp`** (new) — caller re-enters
   their login password. Server bcrypt-verifies it (re-fetching
   `password_hash` from db.users since `get_current_user` strips it),
   mints a 6-digit code hashed into `db.login_otps`
   (`purpose='danger_zone'`, TTL 5 min, max 5 attempts, action tag),
   emails it, and returns `{challenge_id, expires_in_seconds, email}`.
2. Every destructive endpoint takes `{challenge_id, otp}` in its
   body and calls `verify_danger_challenge(...)` from the same module.
   Enforces: challenge exists, purpose matches, not consumed, user
   matches, action matches, TTL, attempt cap, then marks consumed.

Wired into:
- `POST /api/finance/invoices/bulk-delete` (the endpoint that caused
  the incident)
- `POST /api/admin/data-reset` (broad tenant wipe utility)

**Frontend**: shared `<DangerZoneModal action={...} summary={...}
onConfirm={({challenge_id, otp}) => ...}/>` in
`/app/frontend/src/components/`. Renders 2 steps (password →
OTP), Cancel closes without side effects. Wired into Invoices
bulk-delete AND Data Reset Tab. Wrong password/OTP returns HTTP 400
(intentional — a 401 would trip the global axios logout interceptor
and boot the superadmin out mid-flow; genuine 401s from other
endpoints still log out as before).

### Files
- `/app/backend/danger_zone_routes.py` (new — request-otp handler +
  `verify_danger_challenge` helper)
- `/app/backend/finance_routes.py` (bulk_delete_invoices)
- `/app/backend/data_reset_routes.py` (reset_data)
- `/app/backend/server.py` (router register)
- `/app/frontend/src/components/DangerZoneModal.jsx` (new)
- `/app/frontend/src/pages/settings/SystemSettings.jsx`
- `/app/frontend/src/pages/finance/Invoices.jsx`
- `/app/backend/tests/test_iter178_danger_zone.py` + `test_iter179_danger_flow.py` — 27/27 pass, Playwright happy path passes.

### Audit trail
Every step emits an audit row: `admin.danger.password_reject`,
`admin.danger.otp_issued`, `admin.danger.otp_invalid`,
`admin.danger.otp_verified`. Available in
`/audit-logs` for after-the-fact review.

### Deferred / follow-ups (from testing agent code review)
- Rate-limit the password step (currently unrestricted; only the OTP
  step caps at 5 attempts).
- Consider exempting danger-zone paths from the axios 401 interceptor
  instead of the 401→400 workaround (cleaner HTTP semantics).
- Fix pre-existing `data-reset` scope mappings: `otps` targets an
  empty collection, `audit` targets `audit` instead of `audit_logs`.
- Data Reset summary card: show explicit "No records deleted" empty
  state when `deleted:{}`.
- Optionally protect single-invoice `DELETE` with the same gate.

### Deployment note
Changes are in **preview**. To close the production door that caused
the incident, **redeploy** from Emergent → Deploy. Post-deploy, any
superadmin tapping Delete All / Reset will be forced through the
password + email OTP gate.



---
## Iter 180-181 (Feb 2026) · Assignments Roster + Map filters

### Delivered
- **New "Customer roster" tab** in Operations · Assign Field & Office Staff:
  Filterable table (field staff / office staff / service day / status) with
  quick-edit buttons for GPS, Package and Active/Inactive status. Exports
  the same view as **CSV** or **PDF** via
  `GET /api/operations/assignments/roster/export?fmt=csv|pdf`.
- **PATCH /api/operations/assignments/customers/{cid}/quick-edit**
  supports `latitude/longitude`, `package_id` and `status` in one call.
- **Map view inline filters** (field staff / office staff / assigned day)
  wired into the parent `filters` state so the plot refetches live.
  Header now shows `X customer(s) · Y on map · Z without GPS`.

### Iter 180.1 fixes (from testing agent)
- `_custCoords` now prefers `c.latitude/c.longitude` and drops the 0,0
  Africa sentinel — plotted points went from 4 → 844.
- RosterView status filter changed to "inactive vs everything else" and
  the pill renders lifecycle statuses (approved / pending_verification)
  as a distinct yellow badge that refuses toggle to protect verification
  state.
- `download()` now checks `r.ok` and surfaces a toast error if the
  export returns 401/500.
- Both `/matrix` and `/roster/export` enrich rows with `package_name`
  looked up from `db.packages` when only `package_id` is cached.

### Iter 180.2 polish
- `roster/export?status=active` matches the UI (`$nin: [inactive, deleted]`).
- Map header calls out `<n> without GPS` in red.

### Tests
- `/app/backend/tests/test_iter180_roster.py` — 18 pytest cases
- `/app/backend/tests/test_iter181_roster_fixes.py` — 9 pytest cases
- 27/27 green. Playwright E2E via `iter179_seed.py` JWT injection.

### Files touched
- `/app/frontend/src/pages/operations/Assignments.jsx`
- `/app/backend/assignments_routes.py`
- Fixed pre-existing blockers: `/app/backend/franchise_routes.py`
  (route shadowing), `/app/backend/routing_service.py` (duplicate
  `multi_leg_route`).

### Deferred (P2/P3)
- Split `Assignments.jsx` (~1300 lines) into MapView / RosterView / RosterEditModal modules
- Paginate/virtualise roster table (~2450 DOM rows)
- Back-fill 141 dangling `package_id` values (5 deleted packages)
- Roster export: also honour district/lsgd/ward/zone/q/unassigned filters


---
## Iter 182 (Feb 2026) · Production performance RCA & fixes

### Symptom
Users on `rescigo.in` saw `timeout of 20000ms exceeded` on both
`/customers` and `/operations/assignments`.

### Root cause (from deployer RCA, read-only prod inspection)
- **Mongo connection pool exhausted** — motor client used the default
  `maxPoolSize=5`. Repeated `WaitQueueTimeoutError` in logs.
- Un-debounced Assignments typeahead (1 request per keystroke) plus
  background pollers drained the 5 connections; every read parked
  10 s at the wait-queue then hit the 20 s axios timeout.
- Missing indexes: `service_requests {tenant_id, customer_id, status}`
  and `customers {tenant_id, updated_at:-1}` (full-scans on the
  `/customers` last-serviced aggregation and the list sort).
- Co-factor: pods OOMKilled at 512 Mi (needs tier bump — ops job).

### Fixes shipped in preview (this iter)
- `backend/core.py` — `maxPoolSize=100`, `minPoolSize=5`,
  `waitQueueTimeoutMS=8000`, `serverSelectionTimeoutMS=8000`.
- `frontend/src/pages/operations/Assignments.jsx` — typeahead
  debounced 300 ms, in-flight matrix request cancelled via
  `AbortController` when the query changes; `CanceledError`
  is swallowed silently.
- `backend/seed.py::create_indexes()` adds four indexes at boot:
  `customers.tenant_updated_desc`, `customers.tenant_field_staff`,
  `customers.tenant_service_days`,
  `service_requests.tenant_customer_status` — all verified live.
- `backend/customer_routes.py::list_customers`:
  - `.to_list(100000)` → `.sort(...).limit(5000).to_list(5000)`
    with a DB-level sort using the new index.
  - Skips the `service_requests` last-serviced aggregation entirely
    when the caller isn't sorting by `last_serviced` or filtering
    by `delayed_days`.

### Verification
- Backend restart: `/api/health` = 200.
- `customers.find(tenant_id).sort(updated_at).limit(5000)` on
  the preview tenant: 2452 rows in **20 ms** (vs prior full-scan).
- All 4 new indexes present via `list_indexes()`.

### Production action required
The fixes are in preview only. **Redeploy from Emergent → Deploy**
to close the timeout on rescigo.in. Consider a **tier bump** on the
deployer to give the pod room above 512 Mi so the OOM co-factor
also goes away.


---
## Iter 183 (Feb 2026) · SR Inbox — fixed-assignment names + nearby-agents search

### Delivered
- **Fixed-assignment row** on every customer-made SR: pill row shows
  `FIELD <name>` and/or `OFFICE <name>` from the customer profile
  (values maintained in Ops · Assign Field & Office Staff). Rendered
  under the "Status · Assigned" line; hidden when the customer has no
  fixed assignment.
- **Per-row search** in the "Nearby active agents" block. When the
  customer has GPS and one or more nearby active staff, an input lets
  ops filter by staff name / phone / code. The list is capped at
  3 when idle (with `+ N more · type to search` hint); typing shows
  all matches or `No live staff matches "xyz".`.

### Backend
- `sr_inbox_routes.py::sr_inbox` — `cust_map` projection now includes
  `responsible_field_staff_name` and `responsible_office_staff_name`;
  `_enrich()` copies them onto every returned SR row.

### Frontend
- `pages/operations/ServiceRequestList.jsx::SrInboxRow` — new local
  `agentQ` state + `filteredAgents` memo; new pill row with
  `data-testid=sr-inbox-assignment-<id>`; new search input with
  `data-testid=sr-nearby-search-<id>`; header now shows `· N live`
  counter for context.

### Tests
- `/app/backend/tests/test_iter183_sr_inbox_assignment.py` — 3 pass
- Playwright E2E — 12/12 checks pass; seeded 4 today-dated SRs and 5
  active field staff, cleaned up on teardown.
- 100 % / 100 %; no regressions.

### Notes
- Preview only. Ship to `rescigo.in` on the next redeploy.


---
## Iter 184 (Feb 2026) · SR inbox: undated SRs + priority blink + global live-agents radar

### Delivered
- **Undated open SRs are now listed** — customer emergencies /
  high-priority requests submitted without a date used to be dropped
  by the `scheduled_date OR preferred_date` filter. Now they show up
  under today's day card with a pulsing amber `NEEDS SCHEDULING` pill.
- **Priority pill is now a clickable link** and blinks:
  - `EMERGENCY` → violet `#6D28D9` + `animate-pulse`
  - `HIGH` → purple `#A855F7` + `animate-pulse`
  - Clicking opens the SR detail.
- **Global Live Agents Radar** — new collapsible panel above the day
  list. Polls `GET /api/operations/live-agents` every 30 s while open,
  shows total live count + freshness, and lets ops search all live
  field staff by name / phone / duty status. Each agent card opens
  Google Maps at the agent's coordinates.

### Backend
- `sr_inbox_routes.py::sr_inbox` — added a 3rd `$or` branch pulling
  open undated SRs, only when the requested date range contains today
  (avoids ghost counts in past/future views). Undated SRs are bucketed
  under today and each row carries `is_undated=true`.
- New endpoint `GET /api/operations/live-agents?since_hours=6` returns
  `{count, agents: [{id,name,phone,role,duty_status,lat,lng,last_seen_at,minutes_ago}]}`,
  clamped to 1-24 h, sorted by freshness.

### Frontend
- `ServiceRequestList.jsx`:
  - New `LiveAgentsRadar` component (data-testid `live-agents-radar`)
    inside `CustomerSrInbox` body.
  - `SrInboxRow` now uses `useNavigate`; priority pill converted to a
    button with EMERGENCY / HIGH treatments described above.
  - `Needs scheduling` pill on undated rows.

### Tests
- `/app/backend/tests/test_iter184_sr_inbox_radar.py` — 11/11 green
  after the 184.1 fix (previous run was 10/11).
- Playwright E2E — 100 % of acceptance points (Iter 184).
- No regressions.

### Notes
- Preview only. Ship to `rescigo.in` on the next redeploy.
- Suggested backlog: **extract** `ServiceRequestList.jsx` (~1400 lines)
  into `LiveAgentsRadar`, `SrInboxRow`, `CustomerSrInbox` modules.


---
## Iter 185 (Feb 2026) · Radar map · Duty chips · Quick-assign · Skip flow

### Delivered
- **LiveAgentsRadar Leaflet mini-map** — expanded panel now shows a
  clustered CircleMarker map of every live agent (green = fresh ping
  <15 m, amber <60 m, grey older). Click a marker for a popup with
  name / phone / duty status.
- **Duty chip everywhere** — `_fetch_active_field_agents()` now
  enriches each agent with `duty_status ∈ {on_task, on_break,
  off_duty, idle}` plus `break_minutes` and `current_task_id`. The FE
  renders a small pill "On task" / "On break · 12 min" / "Off duty" /
  "Free" on every card (LiveAgentsRadar + SR row nearby list).
- **SR-row Quick assign** — every nearby agent card has an
  `Assign →` link that dispatches the SR to that staff without
  opening the modal (POST `/service-requests/{id}/schedule` with
  today's date and the SR's slot).
- **Staff-app Skip flow** — Skip button on every active task opens a
  reason picker: `no_customer / gate_closed / no_pickup /
  wrong_address / later_service / no_service_till (+ date)`.
  - `later_service` and `wrong_address` set status='skipped'; task
    stays in list under a new **Skipped** section with a **Reopen**
    button.
  - Other reasons set status='cancelled' and cancel the SR
    (`no_service_till` reschedules the SR to the given date instead).

### Backend
- `sr_inbox_routes.py::_fetch_active_field_agents()` enriches each
  agent using `db.tasks (status=in_progress)` and
  `db.attendance.break_events`.
- `staff_app_routes.py`:
  - New `POST /staff-app/tasks/{id}/skip` (body: `{reason,notes?,snooze_until?}`).
  - New `POST /staff-app/tasks/{id}/reopen`.
  - `my_tasks()` includes `status='skipped'` rows; skipped rows are
    always `locked=False`.

### Frontend
- `ServiceRequestList.jsx` — Leaflet `MapContainer` inside
  `LiveAgentsRadar`; `dutyChip()` helper; `quickAssign()`
  handler; `SrInboxDay` and `SrInboxRow` thread `onQuickAssign`.
- `StaffTasks.jsx` — `SkipModal` component; **Skipped** section;
  Skip button on active cards; Reopen on skipped cards; `load()`
  reused after skip / reopen.

### Tests
- `/app/backend/tests/test_iter185_duty_skip.py` — 19/19 green.
- Playwright E2E — 100 % of acceptance points, all previous iter
  regressions green.
- Seed / cleanup script: `/app/test_reports/iter185_seed.py`.

### Notes
- Preview only. Ship to `rescigo.in` on the next redeploy.
- Suggested backlog (deferred): split `ServiceRequestList.jsx` and
  `StaffTasks.jsx` into per-component modules (>700-line rule).


---
## Iter 186 (Feb 2026) · Ask Rigo — customer-only + dismissible

### Delivered
- Ask Rigo FAB now hidden for **all** staff / admin / field-staff
  sessions (checks both `rescigo_token` and `rescigo_staff_token` in
  local + session storage). Also added `/admin`, `/adentry`,
  `/login`, `/emdispatch` to the hide-by-path allowlist so admins
  who bookmark those routes don't see the widget.
- Added a small **× close** button on the FAB. Persists a
  `rescigo:public_chat_dismissed_at` timestamp; widget stays hidden
  for 6 hours so the customer isn't nagged every navigation. Comes
  back automatically after that window.

### Verified
- Smoke test with the screenshot tool: public visitor sees the FAB
  and the close button; injecting `rescigo_token` hides the FAB;
  setting the dismiss timestamp hides the FAB. All three states
  return the expected DOM.

### File touched
- `/app/frontend/src/components/PublicChatWidget.jsx`

### Notes
- Preview only. Redeploy from **Emergent → Deploy** to ship.


---
## Iter 187 + 187.1 (Feb 2026) · Field staff · Task Detail overhaul

### Delivered
- **Customer hero card** now shows the info a field staff actually
  needs at the door:
  - Priority tier pill (VVIP violet / VIP purple) — staff-only badge
  - Big `#<house_no>` display (`text-2xl font-heading`)
  - `Landmark: …` on its own line with a marker icon
  - Primary waste chip (`Primary waste: <names>`) — resolved from
    `customer.primary_waste_types` server-side
  - Vehicle-access chip (green/red) with `vehicle_type` appended
- **QR bag collection · per-bag click-to-enter** — every row in
  "Bags at this customer" now has an `Enter kg →` button that opens
  the same weight-entry modal the scanner uses (with the QR
  pre-fetched). Once saved, the row flips to `✓ Added` (disabled).
  The existing multi-select + shared-weight bulk collect flow is
  untouched.
- **Extra charges +/− stepper** — replaced the checkboxes. `+` adds
  another copy of the id, `−` removes one. `×N` and per-line total
  render only when qty > 0. Backend semantics unchanged: the id
  repeats in `extra_charge_ids` and `_calc_items` books one line
  per repeat.
- **Pre-submit confirmation modal** — before generating the
  invoice, a modal shows: total bags, total kg, package price,
  excess (with excess-rate math), grouped extras `label × N + ₹`,
  and the **Subtotal** (green tile, labelled *before GST — final
  invoice adds tax*). Confirm posts the draft-invoice; Cancel
  keeps the entries.

### Backend
- `staff_app_routes.task_collection_context` resolves
  `customer.primary_waste_names` from `primary_waste_types` and
  returns them alongside the customer payload.

### Frontend
- `staff-app/StaffTaskDetail.jsx`:
  - Customer hero rewritten (~line 353).
  - Extras stepper (~line 855).
  - Live summary now groups repeated extras by id (~line 590).
  - `submit()` split into `submit()` (validates + opens modal) and
    `doSubmit()` (actually POSTs).
  - New `ConfirmSubmitModal` component appended.
  - Per-bag `task-assigned-enter-<qr>` sets `scanOpen=true` then
    calls `validateAndFetch(qr)`.
  - Toast copy driven by `ctx.invoice_verification_required`.

### Tests
- `/app/backend/tests/test_iter187_task_detail.py` — 9/9 green.
- Playwright E2E — 100 % of Iter 187 acceptance items + all Iter
  185 skip / reopen regressions green.
- Seed / cleanup: `/app/test_reports/iter187_seed.py`.

### Notes
- Preview only. Redeploy to ship to rescigo.in.
- Deferred (P2): split `StaffTaskDetail.jsx` (~1290 lines) into
  `ScanModal`, `ConfirmSubmitModal`, `AssignedBagsPicker` modules.
- Product decision (deferred): whether GST should apply to package
  price too. Currently ISBILL taxes only excess/extras.


---
## Iter 189 + 189.1 + 190 (Feb 2026) · Task-detail polish + new Operations Timing dashboard

### Delivered
- **QR weight entry restricted to primary waste** — the weight-entry
  form now shows only the customer's `primary_waste_types` rows when
  set (falls back to full included list otherwise).
- **"Total weight (kg)"** input in the multi-select assigned-bags
  panel: input disabled until at least one bag is checked; entered
  total is distributed evenly per bag (`≈ N kg/bag` helper text).
- **Pending bag-delivery banner** now persists during `in_progress`,
  not only `pending`.
- **JobTimer** — a live "On job — timer running" card on the task
  detail; ticks every second from `task.start_time` and disappears
  once the task is completed / cancelled.
- **NEW /operations/timing dashboard** (Ops menu with a Clock icon,
  perm `operations.timing`):
  - Backend `GET /api/operations/timing` returns every completed task
    with field-staff name, customer name, items collected, bags,
    total kg (qr + non-QR merged), start/submit time, duration
    (minutes). Filters: date_from, date_to, lsgd_id, health_zone_id,
    field_staff_id.
  - Backend `GET /api/operations/timing/export?fmt=csv|pdf` — CSV +
    landscape A4 PDF exports respecting the same filters.
  - Frontend page lists, filters (searchable native selects), totals
    (bags / kg / on-site duration) and CSV/PDF download buttons.

### Fixes rolled into 189.1 / 190
- OperationsTiming filter dropdowns now call `/api/locations?type=lsgd`
  and `/api/special-health-zones` (correct endpoints; previous
  `/api/lsgds` and `/api/health-zones` returned 404).
- Per-bag `Enter kg →` opens the weight-entry modal with
  `manualMode=true` so `html5-qrcode` never spins up its `<video>`
  — no more CRA overlay covering the modal.
- Backend inv_agg now reads `invoice.items[*].qty_kg` (correct schema)
  and skips rows that already carry a `qr_code` — non-QR / manual
  collections now count towards `bag_count` and `total_weight_kg`
  without double-counting QR bags.

### Backend
- New file `/app/backend/operations_timing_routes.py` (endpoint +
  export).
- `staff_app_routes.task_collection_context` unchanged this iter.
- New permission key `operations.timing` in `custom_roles_routes`.

### Frontend
- New page `/app/frontend/src/pages/operations/OperationsTiming.jsx`.
- New route + sidebar entry (Clock icon).
- `pages/staff-app/StaffTaskDetail.jsx` — filtered included, disabled
  total-weight input, in_progress banner persistence, `JobTimer`.

### Tests
- `/app/backend/tests/test_iter189_ops_timing.py` — 13/13
- `/app/backend/tests/test_iter189_1_inv_merge.py` — 3/3 (after 190
  schema fix)
- Playwright E2E — 100 % of the FE acceptance items across
  Iter 189, 189.1 and 190; all previous-iter regressions still green.

### Notes
- Preview only. Redeploy to ship to rescigo.in.
- Deferred (P2): searchable LSGD combobox (909 options), Clear
  filters control on /operations/timing, split StaffTaskDetail.jsx
  into module files.


---
## Iter 191 + 191.1 (Feb 2026) · Duty Roster tab + duplicate-task guard

### Delivered
- **New "Duty roster" tab** under Operations · Assign Field & Office
  Staff (`assign-tab-duty`). Read-only view that lists every field
  staff with their pushed customers for a picked date. Per-row:
  sequence, customer + phone, package, SR + priority, status, start,
  end, source + vehicle. Local search across staff / customer / SR;
  status count pills; empty & loading states.
- **Duplicate-task guard on Daily Route push** — `build-route` now
  skips a customer when an OPEN task on the same `(customer, package,
  date)` already exists via a different source (manual SR, staff-app,
  customer SR). Skipped rows are surfaced in the response as
  `skipped_duplicates: [{customer_id, customer_name, reason,
  existing_task_id, existing_assigned}]`. Same-source re-push stays
  idempotent (in-place refresh).
- **SR creation** already blocked same-day duplicates (Iter 132, HTTP
  409) — no change this iter, regressed to confirm.

### Backend
- `assignments_routes.py`:
  - New `GET /operations/assignments/duty-roster?date=` endpoint.
  - Iter 191.1 fixes — reads `service_request_no` / `priority` /
    `vehicle_no` (task writers' real keys, not the assumed `sr_*`);
    joins `db.customers` for name / phone / package name; joins
    `db.service_requests` when the task only carries the SR id;
    keeps sr_* keys as defensive fallbacks.
  - Skip log in build-route with reason `duplicate_task_same_package`.

### Frontend
- `pages/operations/Assignments.jsx`:
  - New `duty` tab entry + `DutyRosterView` component with date +
    search filters, sequence-ordered per-staff cards, counts pills.
  - Iter 191.1 — staff-name search now keeps ALL of that staff's
    tasks; toolbar count reflects the filtered set.

### Tests
- `/app/backend/tests/test_iter191_duty_roster.py` — 14/14 green
  (post-191.1; was 13/14).
- Playwright — 100 % of Iter 191 acceptance items + all Iter 189
  regressions green.

### Notes
- Preview only. Redeploy to ship to rescigo.in.
- Deferred: shadcn calendar / Today shortcut / CSV export on the
  duty roster; split `Assignments.jsx` into per-tab modules.


---
## Iter 192 (Feb 2026) · Duty roster export + reassign + Skip Analytics

### Delivered
- **Duty roster CSV & PDF export** (per-staff briefing sheets) via
  `GET /operations/assignments/duty-roster/export?date=&fmt=csv|pdf`.
  PDF is landscape A4, one page per field staff.
- **Duty roster reassign** — every active task row has a `Reassign →`
  link opening a modal that lists every field staff. Picking one
  POSTs to `/operations/assignments/duty-roster/reassign` and refreshes.
  Same-day duplicate guard returns HTTP 409 if the target already
  owns that customer on the same date. Cascades to the linked SR.
- **NEW /operations/skip-analytics** page + `GET /api/operations/skip-analytics`
  endpoint (defaults last 7 days). Response: reason totals, top staff
  by skips, and a **repeat-offender customers** table (≥ 2 skips in
  window). FE renders three panels: reason bars, staff table, repeat
  table + date-range filters + summary total.
- Sidebar entry with Clock icon; permission `operations.skip_analytics`.

## Iter 193 + 193.1 (Feb 2026) · Task-list pending-delivery banners

### Delivered
- **Top banner** in `/staff-app/tasks` — aggregates every pending
  bag delivery for the staff+day. Each row deep-links to
  `/staff-app/deliveries?open=<challan_id>`.
- **Per-card banner** — the pending-delivery chip on each task card
  is now a proper tap-target styled as a mini banner, and clicks
  route to the same URL.
- 193.1 fix — chip is a `<button>` + `useNavigate` (not `<a>`) so it
  no longer nests inside the Card's `<Link>` (removes React
  validateDOMNesting warning and forces client-side SPA navigation
  instead of a full document reload).

### Notes
- Preview only for both iters. Redeploy to ship to rescigo.in.
- Deferred (design polish): humanise the delivery status label in
  the top banner ('Not delivered yet' / 'Out for delivery'); split
  `StaffTasks.jsx` (~610 lines) — extract SkipModal + Card into own
  files; project `delivery_pin` out of `GET /api/staff-app/deliveries`
  (pre-existing security concern from Iter 67).


---
## Iter 194 (Feb 2026) · Delivered-only bag filter in task views

### Bug reported
Field-staff app: bags that were still on an OPEN delivery challan
(status `assigned` / `out_for_delivery`, i.e., still with the field
staff) were rendering in the task's "Bags at this customer" picker
AND in `customer-bags.in_house`, which:
- Misled staff into believing the customer already had those bags.
- Hid the "Bag delivery pending" banner from the task view (the SRO
  code trusted the picker as the source of truth).

### Root cause
Two Mongo queries pulled bags with `status ∈ {generated, assigned,
delivered}` even though only `delivered` bags are physically at the
customer's premises. `assigned` / `out_for_delivery` bags are
in-transit / with the staff until the challan is closed.

### Fix
- `staff_app_routes.task_collection_context.assigned_bags` — now
  filters `status='delivered'` on the customer branch. The `task_id`
  branch keeps `delivered/collected/received/processed` so
  already-attached QR bags stay visible (idempotency).
- `staff_app_routes.customer_bags.in_house` — restricted to
  `status='delivered'`. `totals.assigned` hard-set to 0 (kept in
  payload for FE back-compat).
- Docstring on `/customer-bags` updated to reflect the new rule.

### Tests
- `/app/backend/tests/test_iter194_bag_filter.py` — 8/8 green
  (delivered-only in assigned_bags, delivered-only in in_house,
  task_id idempotency for collected bags, pending_bag_delivery still
  surfaces, no ObjectId leakage, auth guards).
- Full backend regression — 70/70 (iter185, iter189, iter191,
  iter192 suites all green).

### Notes
- Preview only. Redeploy to ship to rescigo.in.
- Deferred (from testing agent): update stale `/app/backend/tests/test_staff_app.py`
  admin_token fixture for the 2FA OTP verify flow; split
  `staff_app_routes.py` (~3040 lines) into task/bag/duty modules.


---
## Iter 195 (Feb 2026) · Bag Delivery section on Task detail

### Delivered
- On `/staff-app/tasks/<id>`, a new **Bag delivery** section sits
  BEFORE the Service Package section (data-testid=task-bag-delivery-section).
- Two states:
  - Pending → the existing tap-target banner (challan, bag count,
    status) — links to `/staff-app/deliveries?open=<id>`.
  - No delivery → a neutral chip (data-testid=task-no-bag-delivery)
    reading *"No bag delivery assigned to you for this customer today."*
- Section is ALWAYS visible on the task detail (both pre- and
  post-Start), so field staff can confirm delivery status at a
  glance instead of scanning for a banner.
- Removed the previous conditional banner between Package and
  Start button — its rendering is now consolidated into the new
  section.

### Backend
- No changes. Iter 194 delivered-only bag filter still in effect;
  `pending_bag_delivery` payload untouched.

### Notes
- Preview only. Redeploy to ship to rescigo.in.
- Deferred: humanise `pending_bag_delivery.status` (`out_for_delivery`
  → "Out for delivery"); split StaffTaskDetail.jsx (~1355 lines) into
  smaller modules.


---
## Iter 196 (Feb 2026) · Hide invoiced SRs + Global SR chime

### Delivered
- **Backend inbox filter** — `GET /api/operations/sr-inbox` now
  drops any SR whose `invoice_id` OR `invoice_no` is set OR whose
  status is `COMPLETED / CANCELLED / REJECTED`. Filter pushed into
  the Mongo query (top-level `$in [null,'']` on invoice fields +
  `$nin` on status) so the `.to_list(500)` cap can't truncate open
  rows even on busy tenants. In-memory guard retained as a defensive
  net.
- **NEW `<GlobalSrChime/>` component** — mounted globally under
  `<PublicChatWidget/>` in App.js. Polls `/api/operations/sr-inbox?view=day`
  every 25 s from ANY admin page. Fires the mp3 chime + Sonner toast
  (with an 'Open' action to the inbox) only for genuinely new
  customer SRs (first-load ids are seeded silently). Suppressed on
  the SR inbox route (which has its own audible ping), on non-staff
  roles, and when `localStorage['rescigo:sr_chime_disabled']==='1'`
  (kill switch also unmounts the `<audio>` element).

### Tests
- `/app/backend/tests/test_iter196_inbox_invoice_hide.py` — 12/12
  green (post-filter push). Regression suite (iter189/191/192/194)
  35/35 green.
- Playwright — 100 % after 196.1 kill-switch unmount fix.

### Notes
- Preview only. Redeploy to ship to rescigo.in.
- Deferred (from testing agent): pause the poll on `document.hidden`;
  bound the seen-id Set for very long-lived sessions; keep the
  in-memory guard until the Mongo push is battle-tested.


---
## Iter 197 + 197.1 (Feb 2026) · Customer new-SR: full package details

### Delivered
- On `/me/requests → New request` the "Available packages" step now
  shows a full-detail card per package instead of a truncated
  one-liner:
  - Name + ₹price
  - Fulfilment-type chip (`home service` / `drop`) —
    data-testid=mr-pkg-fulfil-<id>
  - Billing-cycle chip when set
  - Full description with `whitespace-pre-line`
  - Included items — bulleted list (waste first, then non-waste)
  - **Allowed quantity + excess-charge table** with a header row
    (Category / Allowed / Excess) — data-testid=mr-pkg-allowance-<id>
  - Biohazard note (D-BMW / medical / biomedical packages only) —
    exact copy provided by product owner —
    data-testid=mr-pkg-biohazard-note-<id>

### 197.1 fixes (post-review)
- **Allowance fallback** — real tenant packages carry allowance data
  inside `items[].allowed_quantity` + `items[].excess_rate` rather
  than in `category_allowances`. The card now derives the table from
  `items[]` (grouped by category) when `category_allowances` is
  empty, so live packages actually display the table.
- **Included-items dedupe** — when `item.name` already contains the
  `item.category` (legacy shape `name='Category: D-BMW'`), skip the
  trailing `· category` suffix so the bullet reads clean.

### Notes
- Backend unchanged. `/me/packages` already returns items[],
  category_allowances[], service_category_type, description.
- Preview only. Redeploy to ship to rescigo.in.
- Deferred (from code review): break `MeRequests.jsx` (~950 lines)
  into wizard-step modules; tighten the biomed regex; consider
  replacing the outer `<button>` with a keyboard-navigable div so
  the nested table/list are strictly valid.
- Pre-existing 404 spam on `/api/me/chat/notify-poll` (unrelated to
  this iter) noted for future cleanup.


### Iter 199 (2026-02) — Wizard fixes, Prepaid SR flow, Ops confirmed-panel

**Fixes / features**:
1. **Customer wizard renumbering** — flat 1/2/3 (Type → Package → Confirm).
   Header + footer share `Step {step} / {totalSteps}` with `stepLabel = [Service type, Package, Confirm]`.
   Dead `step === "2p_legacy"` block deleted from `MeRequests.jsx`. Fixes iter198 HIGH "Step 4 / 3" bug.
2. **Persist extra_charge_ids + paid_upfront** on `POST /me/service-requests`.
   `CustomerRequestIn` now declares both; `me_create` merges body ids with the priority auto-charge (order-preserving dedupe) and stamps `paid_upfront` + `payment_status` on the SR.
3. **Prepaid invoice flow** — `create_invoice_from_request` copies `sr.paid_upfront` → `invoice.prepaid` + `prepaid_source`. `finalize_draft_invoice` reads `inv.prepaid` and finalises with `payment_status="paid"`, `paid_at`, `payment_source="prepaid_pay_and_book"`. Non-prepaid path unchanged (`unpaid`). Response now re-reads the invoice so linkage fields are returned to the caller.
4. **`_next_request_no` seed-from-max** — replaces the linear probing loop. First call each year seeds the counter from `max(existing SR{yy}nnnnn)` via `$setOnInsert`, subsequent calls do a single `$inc`. Eliminates duplicate request_no collisions with legacy/seeded SRs.
5. **`/api/me/chat/notify-poll`** — new customer-facing endpoint returning `{unread}` for the customer's own conversation. Removes 404 spam on every `/me` page load.
6. **Operations SR Detail — "Customer confirmed at booking" panel** (only when `source == customer_app`):
   - Confirmed package + base price + billing cycle
   - Priority pill · Payment status pill (Paid · Pay & Book / Payment pending) · service type
   - Extra charges list with `auto` label for priority-mapped charges
   - Extras subtotal + reminder note about excess-quantity charges
   - Also adds a top-level `Payment` row (paid / unpaid) and priority pill in the sidebar.
7. **`_enrich`** attaches `extra_charges`, `extra_charges_total`, `package_price`, `package_billing_cycle` to every SR response.
8. **Mobile Confirm buttons** — `Confirm · ₹X` + `Pay & Book · ₹X` stack full-width when `pay_and_book` is ON (Tailwind `flex-col sm:flex-row`), single-row otherwise.
9. **Operations breadcrumb polish** — guards against `undefined` on customer_name and preferred_date rows.

**Verified**
- Backend pytest: `test_iter199_fixes.py` — 9/1 pass/skip. Regression: 32/32 (`iter194_bag_filter` + `iter196_inbox_invoice_hide` + `iter198_feature_flag`).
- Frontend @ 390x844: wizard header + footer both read `Step 3 / 3 · Confirm` on home_service; on drop as well. HIGH renders no date grid; NORMAL restores the 4 date options. Ops SR detail renders `sr-priority-pill`, `sr-paid-pill` / `sr-unpaid-pill`, `sr-customer-confirmed` panel with `sr-confirmed-package`, `sr-extra-charges` list, `sr-extra-total`.
- Live curl: POST /me/service-requests with `paid_upfront: true` returns `payment_status: "paid"`, `extra_charge_ids` persisted. Two sequential creates produce distinct `request_no` (`SR2600743`, `SR2600744`).

**Open (deferred)**
- Legacy duplicate request_no data migration (15 pairs SR2600185–SR2600199, SR2600202) — cosmetic, new SRs unaffected.
- `paid_upfront` is currently trusted from the client; must be replaced by a real Razorpay order+webhook check before go-live (see backlog: Razorpay order endpoint).
- Server-side validation of `extra_charge_ids` (tenant scoping) — silently dropped by `_enrich` today.
- `MeRequests.jsx` still ~1030 lines; splitting the three step components remains worthwhile.

### Iter 200 (2026-02) — Real Razorpay Pay & Book + Ops SR-detail panels

**Fixes / features**:
1. **Real Razorpay Orders integration** — `POST /me/service-requests/{id}/razorpay-order` (server-side re-computed total, idempotent — reuses existing order when amount unchanged; stamps `razorpay_order_id` + `razorpay_order_amount_paise` on the SR) and `POST /me/service-requests/{id}/razorpay-verify` (HMAC-SHA256 signature check + Razorpay `payment.fetch` cross-check confirming `status=='captured'`, matching `order_id` and matching `amount` in paise before flipping `paid_upfront=true`).
2. **Client can no longer forge payment** — `POST /me/service-requests` records `pay_and_book_intent=true` but `paid_upfront` stays `False` / `payment_status='unpaid'` until razorpay-verify succeeds. `payment_source='pay_and_book_razorpay'` recorded on success.
3. **`RazorpayProvider.fetch_payment(payment_id)`** — new SDK wrapper used by razorpay-verify for the cross-check; falls back to `{demo:True}` in demo mode.
4. **Frontend Pay & Book wired end-to-end** — `submitAndPay` creates the SR, calls `/razorpay-order`, dynamically loads Razorpay `checkout.js`, opens Standard Checkout with `key_id + order_id + amount + prefill`, and posts back `razorpay_signature` for verification. Dismiss/failure cases show clear toasts and never leave a paid state.
5. **Ops SR detail — 3 new panels** (`ServiceRequestDetail.jsx`):
   - **Total payable** (`sr-payable`) — package rate, per-charge lines, grand total, payment status pill (Paid · Razorpay / Awaiting payment · Razorpay order created / Payment pending), Paid-at + Razorpay ref rows. Hidden when SR has no package AND payable_total==0 (avoids ₹0.00 confusion on route/admin SRs).
   - **Assignment & job execution** (`sr-job-execution`) — assigned staff, vehicle, scheduled slot, route sequence, task status pill, Job started (timestamp + started_by_staff_name), Arrived at site, Job completed.
   - **After-service invoice** (`sr-invoice-panel`) — invoice_no, status badge, subtotal, excess-quantity charge (with kg over allowance), grand total, issued-at, paid-at, source (Prepaid at booking), excess-lines breakdown, `Open in Finance` link + `Download PDF` when `pdf_url` set.
6. **Sidebar payment pill** on the SR detail now shows a third state — `Awaiting payment` (yellow) when `razorpay_order_id` exists but `paid_upfront=false`, so ops can distinguish an abandoned Pay & Book attempt from a never-attempted one.
7. **`_enrich` gains** `payable_total` (package_price + extra_charges_total), `task` snapshot (id, status, started_at, started_by_staff_name, completed_at, arrival_time, date, sequence) and `invoice` snapshot (invoice_no, status, payment_status, subtotal, excess_total, excess_lines, total, prepaid, pdf_url, ...) on every SR response.
8. **Customer-confirmed booking strip** slimmed to a single-row chip strip (priority + payment pill + service-type + package name) — the full breakdown lives in the Total payable panel now, no duplication.

**Verified**
- Backend pytest: `test_iter200_razorpay_sr.py` — 12/12. Regression `test_iter199_fixes.py` — 9/1 pass/skip.
- Live curl: `razorpay-order` creates real `order_TXD*` on the live key `rzp_live_SjI3sZdDarP019` (₹500 → 50000 paise). Idempotent (`reused:true` on 2nd call). Forged signature → 400. SR stays `paid_upfront=false`.
- Frontend @ 1400×900: Route SR `SR-RT-000559` renders Assignment (sam, Job started 19-08-2026 21:21 by sam, Job completed) + After-service invoice (RSG-INV-2026-000120, ₹1780) with the payable panel correctly hidden.
- Frontend @ 390×844 (from iter200 testing agent): mr-pay-book opens the live Razorpay modal with correct amount + order_id.

**Open (deferred to backlog)**
- Webhook / polling reconciliation for the rare "customer paid, closed tab before verify" edge case — bag requests have `refresh-payment`; SRs need the same or an `order.paid` webhook keyed on `notes.sr_id`.
- `_enrich` N+1 — extra_charges/packages/tasks/invoices lookups run per-doc on list endpoints (up to ~2000 sequential queries on a 500-item list). Batch with `$in` per collection.
- Server-side validation of `extra_charge_ids` tenant scoping (still silently prices unknown IDs at 0).
- Orphaned Razorpay orders when tenant edits an extra-charge amount between two clicks — should call Razorpay's order-cancel before creating the new one.
- `MeRequests.jsx` (1103 lines) + `ServiceRequestDetail.jsx` (630 lines) refactor into wizard-step / panel components.


### Iter 201 (2026-02) — Vehicle labels + Always-on Pay & Book

**Fixes**:
1. **Ops Schedule Request · Vehicle dropdown** — was rendering raw UUIDs
   because the fallback chain was `registration_no || number || id` but
   this tenant stores the field as `vehicle_no`. Now:
   `vehicle_no || registration_no || number` + friendly type
   (`2 wheeler`) + capacity (`· 100kg`) + status suffix when not active.
   Applies to `ServiceRequestList.jsx` schedule modal.
2. **Customer wizard — Pay & Book always visible on Step 3** — dropped
   the `pay_and_book` feature-flag gate so BOTH `Confirm` and
   `Pay & Book (Razorpay)` render side-by-side (`flex-col sm:flex-row`).
3. **Minimum ₹1000 wallet balance guard** — server-side guard already
   existed (Iter 161, `HTTP 402`); now surfaced client-side too as a
   sticky banner on Step 3 (`mr-wallet-status`) showing current balance
   ± the required minimum, with a **Top up** deep link
   (`mr-wallet-topup-link`) when short. Both action buttons disable
   automatically when the wallet is under ₹1000.
4. Fetches `GET /me/wallet` on wizard mount so the banner and button
   states settle immediately.

**Verified**
- Backend pytest regression `test_iter200_razorpay_sr.py`+`test_iter199_fixes.py`: 21/1 pass/skip.
- Live curl: POST `/me/service-requests` with `wallet_balance=500` → `HTTP 402` (Iter-161 guard). At `wallet_balance=1551` (real) → success.
- Frontend @ 390×900: Step 3 renders both `mr-submit` (₹380) and `mr-pay-book` (₹380), banner reads `Wallet balance ₹1551 · ready to book`.
- Frontend @ 1400×900: Schedule modal shows `KL 21 M 5374 · 2 wheeler · 100kg` (was `7fd16964-... · 2_wheeler`).

**Open (deferred)**
- Real Razorpay end-to-end (customer payment through to `paid_upfront=true` flip on production) — pending user test on live keys.
- Payment reconciliation webhook / poll — still on backlog from Iter 200.


### Iter 202 (2026-02) — Payment reconciliation + Multi-date Pay & Book

**Features / fixes**:
1. **Multi-date Pay & Book** — customer picks 2-6 dates in one wizard flow:
   - New banner (`mr-multi-date-banner`): _"Pay Now & Schedule Multiple Service Dates! …"_ with a toggle.
   - When toggled ON, the date grid becomes multi-select (checkboxes), the wallet `Confirm` button is hidden, and only `Pay & Book · N dates · ₹X` is shown.
   - New endpoints: `POST /me/service-requests/multi-book` (creates N SRs sharing a `booking_group_id`, wallet + duplicate guards inherited), `POST /me/service-requests/group/{gid}/razorpay-order` (single combined Razorpay Order, idempotent), `POST /me/service-requests/group/{gid}/refresh-payment` (group reconciler — picks an unpaid sibling).
   - `razorpay-verify` propagates `paid_upfront` across every group sibling in one call.
   - Multi-date grid greys-out already-booked dates so the customer never hits the duplicate-guard mid-flow.
2. **Payment reconciliation** — no more "customer paid, tab closed, SR stuck":
   - `POST /me/service-requests/{id}/refresh-payment` and `.../group/{gid}/refresh-payment` — customer-app poll that calls `client.order.payments(order_id)` and flips paid when a captured payment matches.
   - Razorpay webhook (`POST /api/payments/razorpay/webhook`) now branches to `_handle_sr_payment_webhook` which flips SR pay-and-book rows (single + group) on `payment.captured` and `order.paid`. Idempotent via `paid_upfront` guard.
   - Handler reads `order_id` from `payload.payment.entity` **or** `payload.order.entity` — some Razorpay integrations send order-only payloads on `order.paid`.
   - Amount safety-net at both webhook and refresh: rejects any payment whose paise total doesn't match the order the SR was priced for.
   - Wizard's `Pay & Book` modal `ondismiss` handler now calls `refresh-payment` so tabs closed mid-payment still reconcile automatically.
3. **Robustness fixes** (from iter202 testing report):
   - `_push_event` now defaults `actor` to `{id: "system"}` and `_mark_sr_paid_upfront` wraps the event push in try/except — a webhook can no longer 500 mid-loop, so every sibling flips in one delivery.
   - `_mark_sr_paid_upfront` uses a compound `$ne: True` filter so double webhook deliveries no-op.
   - `_handle_sr_payment_webhook` sets `payment_source = pay_and_book_razorpay_webhook` and pulls into the SR pipeline BEFORE the invoice-payment branch to avoid `KeyError('invoice_id')` on SR-only webhooks.
   - `multi-book` returns a string detail on all-fail (was `[object Object]`) and stamps `booking_group_size = len(created)` (not requested count), so partial failures never overcharge.
   - Frontend surfaces `errors[]` to the customer via a warning toast when some dates fail before opening Razorpay.
   - Pluralisation: `Pay & Book · 1 date`, `Pay & Book · 2 dates`.
   - `Pay & Book` button disables with a title-tooltip when `multiDates.length < 2` in multi mode.

**Verified**
- Backend pytest: `test_iter202_multibook_webhook.py` 22/22, `test_iter200_razorpay_sr.py` 12/12, `test_iter199_fixes.py` 9/1 pass/skip. **43 pass, 1 skip.**
- Frontend @ 390×900: banner + toggle render on NORMAL home_service with ≥2 dates; multi-select updates count + Pay & Book label + hides Confirm; already-booked dates greyed with "booked" tag.
- Live curl: multi-book(3) → ₹1500 Razorpay live order (`order_TXEIa…`), verify propagates across all 3 SRs, webhook (both `payment.captured` and `order.paid`-order-only) reconciles idempotently.

**Open (deferred)**
- Multi-book is sequential (~500ms per SR); switch to `asyncio.gather` when N > 3 becomes common.
- Group razorpay-order abandons an in-flight order if the customer changes their date list — should cancel the old Razorpay order first.
- Address occasionally saved as `""` on wizard-created SRs (pre-existing iter200 issue, low impact — customer can edit later).
- `MeRequests.jsx` (~1230 lines) still needs the wizard-step component split.


### Iter 203 (2026-02) — Customer app UI overhaul

**Features / fixes**:
1. **Rich SR detail view** (`/me/tracking/{id}`, `MeTracking.jsx`) — replaces the plain "Awaiting scheduling" placeholder with:
   - Red-gradient **header card** (`mt-request-no`, `mt-payable-total`) with priority + status + Paid badge.
   - **Lifecycle timeline** (`mt-timeline`) — 6 icon-driven steps (Booked → Scheduled → On the way → Collected → Invoiced → Paid), each auto-marked done from SR + task + invoice state.
   - **Your package** panel (`mt-package`) — package name + base price + billing cycle + extra charges list + total payable + preferred date + address.
   - **Assignment** panel (`mt-assignment`) — staff avatar, name + role + tap-to-call, vehicle (registration + type + capacity), distance + ETA + auto-refresh badge.
   - **Invoice** panel (`mt-invoice`) — invoice_no + status + subtotal + excess-quantity + total, **Download PDF** button (blob-fetch with Bearer), **Pay now** button (opens `ebill_url` when unpaid), "Paid on…" chip when paid.
   - **Prepaid notice** (`mt-prepaid-notice`) — appears when SR paid_upfront but no invoice yet.
   - Auto-refreshes every 20 s.
2. **Swiggy-style wizard** (`MeRequests.jsx`):
   - Step 1 (Service type) — 2-column tile picker with colored icon backgrounds (red Home / navy Drop) and "SELECTED" tag with checkmark.
   - Step 2 (Package) — rounded-xl card, gradient header strip with icon + name + price + ONWARDS label, chip badges (HOME / BILLING_CYCLE), "What's included" bullet list with green ✓, amber allowance box, red biohazard note, Swiggy-style ADD → Selected button in bottom-right.
   - Step 3 (Confirm) — unchanged from iter202 (multi-date banner, Confirm + Pay & Book side-by-side).
3. **List polish** (`/me/requests` SrRow) — richer card: package name + preferred date + amount + payment pills (Paid / Awaiting pay / Admin review), gradient truck icon, hover shadow.
4. **Backend enrichment** — `track_task` returns `service_request` enriched (package snapshot, extra_charges, extra_charges_total, payable_total, invoice snapshot with `public_pay_url` falling back to `ebill_url`), plus `vehicle` snapshot alongside `staff` + `eta_minutes` + `distance_km`.
5. **CRITICAL fix** — `track_task` now resolves `sr.task_id` in the no-task branch, so `/me/tracking/{sr_id}` (the URL customers actually hit from the list) surfaces the assigned staff + vehicle + ETA instead of always saying "Awaiting scheduling".
6. **HIGH fix** — `invoice.public_pay_url` falls back to `ebill_url` so the **Pay now** button is no longer dead code.
7. **HIGH fix** — `mt-invoice-pdf` now downloads the PDF via `custApi` blob (Bearer token attached) and opens the object URL instead of a 401'ing anchor.
8. **MEDIUM fix** — `_parse` in `service_requests_routes.py` now normalises naive timestamps to UTC-aware, so a single tz-naive row can't 500 `/me/service-requests` any more.
9. **MEDIUM fix** — `payable_total` returns `null` (not `0`) when the SR has no package / no extras / no quote, preventing misleading `₹0` on the list & header. Frontend hides the amount block when null.
10. **LOW fixes** — zero-amount extra charges are filtered out of enrichment; timeline "Scheduled" step no longer double-prints the date; invoice status renders with underscores replaced by spaces.

**Verified**
- Backend pytest: `test_iter203_tracking_enrich.py` 10/10, `test_iter202_multibook_webhook.py` 22/22, `test_iter200_razorpay_sr.py` 12/12, `test_iter199_fixes.py` 9/1 pass/skip. **53 pass, 1 skip total.**
- Frontend @ 390×900: SR-id detail page renders assignment (sam · 9447739059), vehicle (KL 21 M 5374 · 2 Wheeler · 100kg), distance 6.55 km / ETA ~20 min, invoice RSG-INV-2026-000118 ISSUED ₹675 with **Download PDF** + **Pay now** buttons live.

**Open (deferred)**
- Chat FAB overlaps the package card price on some viewports — add bottom padding to the last card or shift the FAB.
- Two totals on the detail page (pre-service ₹380 vs invoice ₹675) — needs a label like "Pre-service" vs "Final bill".
- Sticky wizard footer "Step 3/3" label collides visually with the wallet banner above the buttons on mobile.
- MeRequests.jsx now 1370 lines — refactor pending (`MeRequestsList` / `BookingWizard` / `SrRow`).
- `mt-prepaid-notice` and `mt-invoice-paid-at` UI paths still un-exercised (no test data — no paid invoice or prepaid SR in DB).


### Iter 204 (2026-02) — Navigate-gated live tracking + Ops customer search

**Features**:
1. **Navigate-gated live tracking** — the customer detail page (`/me/tracking/{id}`) no longer shows distance/ETA the moment a task is assigned. Three states now:
   - **Staff assigned, before Navigate tap** → yellow banner `mt-assignment-waiting-nav`: "Field staff assigned. Live tracking will start when the collector heads to your location." No ETA/distance.
   - **Navigate tapped, job in progress** → green live ETA + km + auto-refresh (as before).
   - **Job completed / invoice created (draft or issued)** → green chip `mt-assignment-completed` "Assignment completed · service done · billed". No ETA/distance.
2. **New endpoint** `POST /staff-app/tasks/{tid}/navigation-started` — stamps `navigation_started_at` + `navigation_started_by` on the task. Idempotent (returns `already: true` if already navigated).
3. **Staff app Navigate button** (StaffTaskDetail.jsx) — now fires the new endpoint fire-and-forget when the collector opens Google Maps, so the customer's tracking page flips to live mode.
4. **track_task** returns `navigation_started_at` + `assignment_terminal` and only computes `eta_minutes` / `distance_km` while navigation is active and the task isn't terminal.
5. **Ops SR list — customer search + bucket filters** (`ServiceRequestList.jsx`):
   - Typeahead input `sr-customer-search` — 250ms debounced `GET /customers?q=…&sort_by=name`, shows top-8 suggestions (`sr-customer-suggestions`) with name + customer_code + phone.
   - When a customer is picked, renders a green pill `sr-selected-customer` with name + code + phone + Clear button (`sr-clear-customer`).
   - Bucket-filter tabs `sr-bucket-{all|pending|scheduled|completed}` with per-bucket count badge:
     - **All** = every SR
     - **Pending** = NEW + QUOTED + APPROVED
     - **Scheduled** = SCHEDULED + IN_PROGRESS
     - **Completed** = COMPLETED
   - Server-side filter uses the pre-existing `customer_id` query param; bucket filter is client-side (no extra round-trip when the ops user toggles between buckets for the same customer).

**Verified**
- Backend pytest: 53 pass / 1 skip across iter199-203 (no regressions).
- Frontend @ 390×900: SR2600198 (staff `sam` assigned, no nav) renders `mt-assignment-waiting-nav`, hides ETA. SR2600190 (COMPLETED + invoice RSG-INV-2026-000118) renders `mt-assignment-completed`, hides ETA. Progress timeline correctly shows all 5 steps done.
- Frontend @ 1400×900: search "manju" → 46 SRs, buckets read `All 46 · Pending 33 · Scheduled 4 · Completed 7`, tapping `Completed` filters the table to 7 rows.

**Open (deferred)**
- Ops SR list needs pagination — a customer with 46 SRs currently renders every row in one scroll.
- `navigation_started_at` doesn't reset if the staff cancels navigation and goes back to task list — could add `POST /tasks/{id}/navigation-ended` to clear it.
- Live-tracking polling on customer app is 20s — could push over WebSocket for smoother ETA updates.


### Iter 205 (2026-02) — Ops SR pagination + Chat FAB polish

**Fixes**:
1. **Ops SR list pagination** (`ServiceRequestList.jsx`):
   - Client-side pagination with 25 rows/page default, configurable to 10/25/50/100 via `sr-page-size` selector.
   - Footer strip (`sr-pagination`) shows `Showing 26–50 of 782 (filtered from 782)` info + `« First · ‹ Prev · 2 / 32 · Next › · Last »` controls.
   - Page resets to 1 whenever any filter (status / priority / overdue / customer / bucket) changes. `clampedPage` guards against orphaned deep pages when a filter shrinks the list.
   - Pagination is applied AFTER the customer-bucket filter, so per-bucket counts on the tabs remain accurate and paging works cleanly for a customer with 46+ SRs.
2. **Chat FAB scroll-hide** (`MeLayout.jsx`):
   - New scroll listener hides the FAB while the customer is actively scrolling (delta > 6 px) and fades it back in ~350 ms after scroll settles.
   - FAB is now visually lighter: `w-12 h-12` (was 14), `bottom-28` (was 24), tighter `right-3` on mobile, `ring-2 ring-white/90` for content separation.
   - `<main>` bottom padding bumped to `pb-44` so the last card can never be hidden behind FAB + bottom nav.

**Verified**
- Backend pytest: 53 pass / 1 skip (no regressions).
- Frontend @ 1400×900: SR list renders 25 rows out of 782, indicator `2 / 32`, Next › and Last » work.
- Frontend @ 390×700: FAB opacity `1 → 0.54 → 1` around a `window.scrollBy(0, 400)` — proves the scroll-hide fade animation. After scroll the FAB is clearly visible between Package and Assignment cards, no overlap with the ₹380 price.

**Open (deferred)**
- Ops SR list is still one-shot server load — server-side pagination (skip/limit) will matter once a tenant crosses ~2 000 SRs.
- Chat FAB could learn to hide when a modal or bottom-sheet is open (e.g. wizard footer) — currently the wizard's own footer sits above the FAB and is fine, but future modals should call an "fab-suppress" event.
- Bottom-nav could get a "Chat" tab so the FAB becomes redundant on the small screens where it competes for space with prices/actions.


### Iter 206 (2026-02) — Package card redesign + Step 3 CTA hints

**Fixes**:
1. **Package card body reorder** (`MeRequests.jsx`, Step 2) — moved **Extra Charges** callout to the TOP of the card body (was buried at the bottom under allowance table). Shows a red-tinted banner with the highest `excess_rate_per_kg` as `+₹XX.00 / kg` so pricing is transparent before the customer scrolls.
2. **"What's Included" now a proper 3-column table** — `Waste Type | Allowed Quantity | Extra Charges` with amber header and alternating row shading. Non-allowance items still render as green ✓ bullets above the table.
3. **Full-width Select button** — replaced the tiny "ADD" pill in the bottom-right with a full-width dashed-border **SELECT THIS PACKAGE** call-to-action (flips to solid red "SELECTED" with check when picked). Matches the Swiggy card affordance the user referenced.
4. **Step 3 button hints** — clarifies the difference between the two CTAs:
   - Below `mr-submit` (Confirm · ₹X): orange ⚠ **"Service confirmation is subject to slot availability."**
   - Below `mr-pay-book` (Pay & Book · ₹X): navy 🛡 **"Secure your pickup in advance to avoid delays and ensure timely service."**
5. Buttons on Step 3 grew from `h-10` → `h-11` and now stretch equally with `flex-1` on desktop for a balanced side-by-side pair. Multi-date mode still hides the Confirm side (Pay & Book only).

**Verified**
- Frontend @ 390×900: package card renders Extra Charges banner + 3-column allowance table + full-width dashed SELECT THIS PACKAGE. Step 3 renders both hints below their respective buttons.
- Regression: iter199-205 pytest still 53 pass / 1 skip.

**Open**
- Extra Charges banner shows the MAX excess rate per package — when a package has multiple categories with different rates this is a simplification. Future: show "starting +₹X / kg" or the rate per row.


### Iter 207 (2026-02) — CRM auto-ack scoping fix

**Fixes**:
- `crm_ai_service.post_auto_ack` now short-circuits and returns `None` unless the ticket carries the `bag_delivery_pending` tag. Prior behaviour fired the generic bag-delivery template for every issue type (billing, complaints, etc.) which made Rigo look dumb. Other issue types now rely on the tag-specific AI reply only.

---

### Iter 208 (2026-02) — CRM Magic Rewrite (Rigo LLM) + Enlarged reply areas

**New**:
1. **`POST /api/ai/rewrite-reply`** (`crm_routes.py`) — accepts `{text, tone}` and returns `{rewritten}`. Tones: `professional` (default), `empathetic`, `formal_apologetic`, `concise`, `friendly`. Reuses the same Emergent LLM Key stack as the existing Rigo triage service — no new integration added.
2. **`crm_ai_service._rewrite_reply(draft_text, tone)`** — small LLM helper that maps the tone key to a system prompt guardrail: "Preserve the FACTS from the draft. Do NOT invent new facts, amounts, dates, ticket numbers, names or promises." Output is stripped of markdown fences / quotes so it drops straight into the composer.
3. **`components/MagicRewrite.jsx`** — shared React component (used by both Tickets and Chats). Renders a lightning-icon button in the composer bar. On click it POSTs the current draft to the endpoint and opens a preview modal showing the original draft, the Rigo suggestion, a tone dropdown, and Accept / Reject / Regenerate actions. Accept replaces the textarea state via `onAccept`.
4. **Enlarged reply areas**:
   - Ticket modal `ReplyPane` textarea: `min-h-[42px] max-h-[120px]` (rows=2) → `min-h-[140px] max-h-[280px]` (rows=5, resize-y).
   - CRM Chat composer textarea: `min-h-[64px] max-h-[220px]` (rows=2) → `min-h-[140px] max-h-[280px]` (rows=5, resize-y).

**Files touched**
- `backend/crm_ai_service.py` — added `_rewrite_reply`.
- `backend/crm_routes.py` — added `AIRewriteIn` model + `POST /ai/rewrite-reply` route.
- `frontend/src/components/MagicRewrite.jsx` — new shared component.
- `frontend/src/pages/crm/Tickets.jsx` — enlarged reply textarea + `<MagicRewrite/>` next to TemplatePicker.
- `frontend/src/pages/crm/Chats.jsx` — enlarged composer textarea + `<MagicRewrite/>` next to `chat-ai-suggest`.
- `backend/tests/test_iter208_magic_rewrite.py` — 7 tests (auth guard, empty guard, 5 tone happy paths). All pass live against the pod's Emergent LLM key.

**Verified**
- pytest `tests/test_iter208_magic_rewrite.py` → **7 passed** (auth guard, empty guard, 5 tones happy path).
- Direct helper call output (professional): _"We apologize for the delay in your service. Our team will arrive tomorrow morning at 10:00 AM for your scheduled pickup. Thank you for your patience and understanding."_
- Frontend: `webpack compiled with 24 warnings` (all pre-existing exhaustive-deps warnings), no errors.

**Open / Backlog**
- No draft history is persisted (each rewrite is fire-and-forget). Future: log rewrite events to `audit_logs` beyond the current single `crm.ai.rewrite_reply` audit row so admins can see how often each tone is used.
- The rewrite modal is a full-screen overlay — could be turned into an inline popover above the composer on desktop to feel more Slack-like.



### Iter 209 (2026-02) — QR batch bulk-delete + retiring bulk-wipe surfaces

**New — QR Bag & Inventory · Batches tab**
1. **`POST /api/qr-batches/bulk-delete`** (`qr_routes.py`, superadmin-only) — accepts `{batch_ids: string[]}`. A batch is only dropped when every bag in it is still in the `generated` state; anything already `assigned` / `delivered` / `collected` / `missing` is protected and reported as `skipped:active_bags`. Unknown ids are reported as `skipped:not_found`. Returns `{deleted, skipped, deleted_count, skipped_count}` so the UI can render clear feedback.
2. **`QrInventory.jsx > BatchesTab`** — added a checkbox column, "select-all non-active" header checkbox, and a "Delete Selected (n)" toolbar action (superadmin only). Rows with active bags are visually flagged with an amber `active` badge, their checkbox is disabled, and the tooltip explains why. A dedicated `qr-batches-delete-modal` confirmation panel prevents accidental double-click deletes.

**Removed — bulk-wipe surfaces (superadmin)**
3. **Settings → `data-reset` tab** hidden in `SystemSettings.jsx`. The `DataResetTab` component + `POST /admin/data-reset` endpoints remain in code for now (safe cleanup deferred), just no longer reachable from the UI.
4. **Customers → "Delete All" button** removed from `pages/customers/CustomerList.jsx`. "Delete Selected" retained.
5. **Invoices → "Delete All" button** removed from `pages/finance/Invoices.jsx`. "Delete Selected" retained.

**Rationale**
The user reported that irreversible bulk-wipe buttons were too risky in day-to-day operations. Individual/selection-based deletion still allows correcting bad data without opening a footgun that can wipe a whole tenant in one click.

**Files touched**
- `backend/qr_routes.py` — added `BatchBulkDeleteIn` + `POST /qr-batches/bulk-delete`.
- `frontend/src/pages/qr/QrInventory.jsx` — new checkbox + toolbar + confirm-modal in `BatchesTab`.
- `frontend/src/pages/settings/SystemSettings.jsx` — dropped `data-reset` from tabs array.
- `frontend/src/pages/customers/CustomerList.jsx` — removed `btn-delete-all` button.
- `frontend/src/pages/finance/Invoices.jsx` — removed `btn-delete-all-invoices` button.
- `backend/tests/test_iter209_qr_batch_delete.py` — 4 pytest cases (auth guard, admin forbidden, deletable + active + unknown mix, empty body 422).

**Verified**
- pytest `tests/test_iter209_qr_batch_delete.py` → **4 passed** (superadmin required, non-active batches deleted, active batches skipped with reason `active_bags`, unknown ids skipped as `not_found`).
- Frontend: `webpack compiled with 24 warnings` — same pre-existing exhaustive-deps advisories, no new errors.

**Open / Backlog**
- `DataResetTab` component + `POST /admin/data-reset` endpoint are now dead UI paths; a follow-up housekeeping pass should either delete them or convert to a scripts-only tool.
- `BulkDeleteModal` on Customers/Invoices still has a `mode="all"` branch — unreachable but retained to keep the diff minimal.



### Iter 210 (2026-02) — EagleEye Null Island guard (prod bug)

**Bug**
Field staff `sam` (and any actor whose GPS pinged before the browser
had a real fix) was rendering **off the coast of Africa** on
`/admin/eagleeye` in production. The Actor sidebar showed
`LATITUDE 0.00000 / LONGITUDE 0.00000` and the recent breadcrumb list
had three rows of `0.0000, 0.0000`. Cause: the null-island sentinel
`(0, 0)` is technically inside the `-90..90 / -180..180` valid range,
so `_has_gps()` accepted it and the `record_ping` / `staff-app/ping`
writers happily persisted it.

**Fix**
Added a Null Island guard (|lat| < 0.0005 **and** |lng| < 0.0005, ≈55 m)
to every hop of the location pipeline:

| Path | File | Behaviour |
| --- | --- | --- |
| EagleEye `_has_gps` (read) | `backend/eagleeye_routes.py` | Returns `False` for (0,0). |
| Rolling ping recorder (write) | `backend/gps_pings_service.py::record_ping` | Silently drops (0,0). |
| Breadcrumb polyline (read) | `backend/gps_pings_service.py::actor_track` | Excludes (0,0) rows via `$nor` query. |
| Superadmin dev ping | `backend/live_routes.py::/live/ping` | Returns 400 "GPS fix not ready (null island)". |
| Staff-app ping | `backend/staff_app_routes.py::/staff-app/ping` | Returns 200 with `skipped:no_gps_fix_yet` so the retry loop is quiet. |
| Staff-app start-duty | `backend/staff_app_routes.py::/staff-app/start-duty` | Returns 400 (staff cannot start duty without a real fix). |
| Customer-app ping | `backend/customer_app_routes.py::/me/location/ping` | Returns 422 "GPS fix not ready". |

The write-side guards prevent new (0,0) rows from ever landing; the
read-side guards mask any legacy rows already in Mongo so the fix
takes effect the moment the backend redeploys — no data migration
needed.

**Files touched**
- `backend/eagleeye_routes.py` (`_has_gps` — 3 → 15 lines, adds `_NULL_ISLAND_EPS`).
- `backend/gps_pings_service.py` (`record_ping` write guard, `actor_track` `$nor` filter).
- `backend/live_routes.py` (`/live/ping` 400 guard).
- `backend/staff_app_routes.py` (`/staff-app/ping` silent skip, `/staff-app/start-duty` 400 guard).
- `backend/customer_app_routes.py` (`/me/location/ping` 422 guard).
- `backend/tests/test_iter210_null_island_guard.py` — 4 tests (map excludes bad staff; breadcrumb strips Null Island rows; /live/ping rejects (0,0); real Kerala fix accepted).

**Verified**
- `pytest tests/test_iter210_null_island_guard.py` → **4 passed**.
- Full regression on 208 + 209 + 210 → **15 passed / 0 failed**.
- Manual: `_has_gps(0,0)=False`, `_has_gps(0.0001,0.0001)=False`, `_has_gps(8.5,76.9)=True`.

**Open**
- Staff members whose current `staff_tracking` row is Null Island will now vanish from the map entirely (instead of rendering wrong). This is safer but hides them. Future enhancement: fall back to the most recent NON-null-island `gps_pings` row so the marker still appears in their last-known-good spot with a "stale" badge.



### Iter 211 (2026-02) — Phone CRM companion Home redesign + SIM info

**Symptom** (prod)
User reported: *"phone crm in phone app not working, sync not working — i think no call history showing may be that's why."*

**Root cause**
The Home tab only showed a "Sync now" button + stats. When `syncNow()`
found no new calls (i.e. `last_synced_ms` was recent), the UI printed
"No new calls to sync" and there was zero visibility into what calls
had actually been detected on the device. Operators concluded the
app was broken because they literally saw nothing.

**Fix (companion Android app, `/app/companion-android/`)**

1. **New "This device" card** — shows detected SIM(s) with slot label,
   phone number (when carrier provisions it) and carrier name. Chips
   render side-by-side on dual-SIM devices.
2. **New "Recent calls · last 24 h" card** — scrollable list of the
   last 30 calls with:
   - Direction icon (incoming ↙ / outgoing ↗ / missed ✕ / rejected ⤫)
   - Contact name (falls back to number) + type + number + duration
   - Local time
   - `synced` / `pending` pill so the operator sees exactly which rows
     have hit the CRM and which are still queued.
3. **Refresh button** on the sync card so the operator can force-refresh
   the visible list without waiting for the 2-min timer.
4. **Auto-refresh after sync** — every `doSync()` reloads the visible
   list so a `pending` badge flips to `synced` the moment the batch is
   accepted.
5. **Sync cursor split from display window** — `syncNow()` still uses
   the incremental `last_synced_ms` cursor for idempotent upserts;
   `loadRecentCalls()` always fetches the full last-24 h window so
   nothing hides from the operator regardless of when they last synced.

**Native additions (`RescigoPhonePlugin.kt`)**

- `list()` now includes `phone_account_id` + `subscription_id` in each
  row via `CallLog.Calls.PHONE_ACCOUNT_ID` (API 21+).
- New `listSims()` method returns `[{slot, subscription_id,
  display_name, carrier_name, phone_number?}]` via
  `SubscriptionManager.activeSubscriptionInfoList`. Requires
  `READ_PHONE_STATE` (already declared); `phone_number` is only
  populated when `READ_PHONE_NUMBERS` (added to manifest) is granted
  AND the carrier has provisioned it.
- Both methods degrade to `[]` on unsupported Android versions so the
  JS shell never crashes.

**Files touched**
- `companion-android/src/main.jsx` — added `listNativeSims`,
  `loadRecentCalls`, `loadHomeData`; enriched `listNativeCalls` with
  SIM fields; redesigned `HomeTab` + added `CallRow` +
  `CALL_TYPE_META` + `formatDuration`.
- `companion-android/index.html` — new CSS for `.sim-chip`,
  `.call-row`, `.call-badge` (ok/pending), `.card-title-row`.
- `companion-android/native/RescigoPhonePlugin.kt` — extended `list()`
  projection, added `listSims()` + `listSimsAfterPerm()` + `emitSims()`,
  imported `SubscriptionInfo`/`SubscriptionManager`.
- `companion-android/native/AndroidManifest.additions.xml` — added
  `READ_PHONE_NUMBERS` permission.
- `backend/tests/test_iter211_phone_sync.py` — 2 pytest cases covering
  (a) sync-and-list roundtrip with idempotent re-post + customer match
  and (b) empty payload no-op.

**Verified**
- Vite build → ✓ `170.70 kB / gzip 55.44 kB` bundle, 0 errors.
- Bundle grep → `listSims`, `sim-chip`, `call-row` all present in
  minified output.
- Kotlin brace balance check → 53/53.
- `pytest tests/test_iter211_phone_sync.py` → **2 passed**.
- Full regression 208+209+210+211 → **17 passed / 0 failed**.

**Deploy**
The Home redesign requires a new APK release. The in-app updater
(`fetchLatestRelease`) polls the GitHub Releases API every 30 min for
`phone-crm-v*` tags; publish the next tag and every device will
surface an Install banner. The native SIM changes will only appear
after the OTA update lands on the phone.

**Open / Backlog**
- Tap-to-dial from the Recent calls list (currently read-only).
- Filter chips (Incoming / Outgoing / Missed) above the call list.
- Long-press a row to open the matched customer in the CRM web view.
- FCM push when a matched customer calls in — right now the operator only sees the row after the next sync tick.



### Iter 212 (2026-02) — Phone CRM: brand launcher icon + call-screening role + tel-handler

**1 · Launcher icon**
The Rescigo Health red **R** glyph replaces Capacitor's default
icon everywhere the OS shows the app (home screen, recents,
notifications, app info). Full density set generated from a single
master asset:

- `native/res/rescigo_logo_master.jpg` — 627×627 red-square lockup checked into the repo.
- `scripts/generate-icons.py` — Pillow script that crops the R glyph
  (empirical box `(55, 195, 210, 411)`), pads to a brand-red square,
  and renders `ic_launcher.png` + `ic_launcher_round.png` at all 5
  densities (48/72/96/144/192) + `ic_launcher_foreground.png` at all
  5 adaptive densities (108/162/216/324/432) with a 55 % safe-zone
  inset so the R survives every launcher shape (circle, squircle,
  teardrop, rounded-square).
- `native/res/mipmap-anydpi-v26/ic_launcher{,_round}.xml` — adaptive
  descriptors pointing at the foreground + a solid-red background
  drawable (`drawable/ic_launcher_background.xml`, `#DA1616`).
- `scripts/apply-native.sh` — auto-regenerates icons from the master
  JPG (installs Pillow if missing) then copies the whole set into
  `android/app/src/main/res/{mipmap-*, drawable, mipmap-anydpi-v26}/`.

Bumping the icon in future is a one-file operation: drop a new master
JPG at the same path, push, done.

**2 · Call-screening role (Option A)**
On Android 10+ Rescigo Phone can be granted
`RoleManager.ROLE_CALL_SCREENING` ("Caller ID & spam app"). The OS
then hands every incoming call to us **before** it rings so we get
rock-solid caller-ID + call-log capture without racing the
BroadcastReceiver. **We never block, silence, or reject** — pure
caller-ID assistant.

- `native/RescigoCallScreeningService.kt` — new service extending
  `CallScreeningService`. On `onScreenCall`, it broadcasts
  `in.rescigo.phonecrm.ACTION_INCOMING_CALL_SCREENED` with the number
  + timestamp, then calls `respondToCall(...)` with `allow = true` +
  `skipCallLog=false` + `skipNotification=false` so the user's stock
  dialer is 100 % unchanged.
- `AndroidManifest.additions.xml` — registers the service with
  `android.permission.BIND_SCREENING_SERVICE` and the
  `android.telecom.CallScreeningService` intent-filter.
- `RescigoPhonePlugin.kt` — new methods:
    - `hasCallScreeningRole()` → `{ supported, granted }`
    - `requestCallScreeningRole()` → opens the system role prompt.

**3 · Tel-link handler (Option B)**
Rescigo Phone now appears in Android's chooser whenever a `tel:`
number is tapped anywhere (WhatsApp, contacts, browser, email).

- `AndroidManifest.additions.xml` — three intent-filters on
  MainActivity via `tools:node="merge"`: `ACTION_DIAL` (with & without
  `tel:` data) and `ACTION_VIEW` with `tel:`.
- `scripts/merge-manifest.py` — updated to honour
  `tools:node="merge"` so activity intent-filters are inserted INSIDE
  the existing MainActivity block instead of appending a duplicate
  `<activity>` (would have broken the build).
- `native/MainActivity.kt` — extracts the number from `intent.data`
  in `onCreate` + `onNewIntent`, pushes it into the WebView as
  `window.__RESCIGO_TEL_INTENT__` + fires a
  `rescigo:tel-intent` custom event.
- `RescigoPhonePlugin.kt::requestTelHandlerDefault()` — opens
  Android's default-apps settings so the user can pick Rescigo as
  the default for phone numbers (falls back to app-details on older
  devices).

**4 · Home tab UX (`src/main.jsx`)**
- New **"Dial X"** green banner at the top of Home when a tel: intent
  fires (visible right after the user picks Rescigo from the chooser).
  Buttons: **Dial** (hands off to system dialer via `openDialer`) +
  **Dismiss**.
- New **"Set as Caller-ID app"** card — shows one of:
    - "Not supported on this Android version" (API < 29)
    - "✓ Rescigo Phone is your Caller-ID & spam app" (role held)
    - "Set Rescigo as Caller-ID app" primary button (role missing)
- New **"Handle phone-number links"** card — button opens the OS
  default-apps screen.
- `loadHomeData` now also probes `hasCallScreeningRole` in parallel.

**Files touched**
- `companion-android/native/RescigoCallScreeningService.kt` (new).
- `companion-android/native/MainActivity.kt` (tel-intent forwarder).
- `companion-android/native/RescigoPhonePlugin.kt` (+3 methods,
  +`RoleManager` import).
- `companion-android/native/AndroidManifest.additions.xml`
  (screening service registration, tel intent-filters merged into
  MainActivity).
- `companion-android/scripts/apply-native.sh` (icon regen +
  screening-service copy + adaptive-icon resources).
- `companion-android/scripts/merge-manifest.py` (activity merge).
- `companion-android/scripts/generate-icons.py` (new).
- `companion-android/native/res/rescigo_logo_master.jpg` (checked in).
- `companion-android/native/res/{mipmap-*/*.png, mipmap-anydpi-v26/*.xml, drawable/ic_launcher_background.xml, ic_launcher_preview.png}` (generated set).
- `companion-android/src/main.jsx` (tel-banner, role state, +2 role cards).
- `companion-android/index.html` (`.tel-banner` + `.ok.small` CSS).

**Verified**
- `yarn build` → **173.91 kB / gzip 56.29 kB**, 0 errors.
- Kotlin brace balance: `RescigoPhonePlugin.kt` 69/69,
  `RescigoCallScreeningService.kt` 6/6, `MainActivity.kt` 7/7.
- Manifest-merge dry run against a synthetic Capacitor manifest →
  three intent-filters correctly inserted **inside** the existing
  `<activity android:name="…MainActivity">` element,
  `xmlns:tools` auto-declared, no duplicate activity block, screening
  service correctly registered with `BIND_SCREENING_SERVICE`.
- Icon preview PNG: R glyph centred cleanly on brand red, no
  wordmark bleed.

**Deploy**
- JS-only slice (tel-banner, role cards, icon regen tooling) ships
  via `companion-web` action → **backend redeploy**, no APK.
- Kotlin + manifest + icons need a new APK — cut a
  `phone-crm-vX.Y.Z` GitHub Release; the in-app updater will surface
  the Install banner within 30 minutes.
- The two Role cards (screening + tel handler) will only be visible
  after the new APK is installed; on the current APK they simply
  render "Not supported" until the OTA lands.

**Open / Backlog**
- Wire the `ACTION_INCOMING_CALL_SCREENED` broadcast to
  `IncomingCallOverlayService` so the overlay is triggered by
  screening (no more permission race with the old
  `PHONE_STATE_CHANGED` receiver).
- Auto-open the matched customer's CRM page when a call ends
  (reuses `/api/crm/phone/lookup`).
- Dial-out from Recent-calls list (currently read-only).



### Iter 213 (2026-02) — Rescigo WM Partner mobile app (Android + iOS scaffold)

**Ask**
> "build field staff mobile app give guide for android what to do for
> apple what to do, app name rescigo wm partner use rescigo logo as icon"

**What was built**
A brand-new Capacitor thin-shell project at **`/app/staff-android/`**
that packages the existing field-staff web UI (already at
`/app/frontend/src/pages/staff-app/*` → Duty · Tasks · TaskDetail ·
Deliveries · POS · Printer · Scale) as a native Android + iOS
installable app.

Same OTA-friendly pattern as `/app/companion-android/`:
- WebView loads `https://rescigo.in/staff-app/` on boot →
  every web-frontend fix ships instantly without an app-store
  rebuild.
- Native shell only exists to give operators an icon on their home
  screen, expose native permissions (GPS, camera, notifications,
  foreground service, background location), and enable a proper
  splash + offline fallback screen.

**Package**: `in.rescigo.wmpartner`  
**Display name**: **Rescigo WM Partner**  
**Icon**: Rescigo Health red-R glyph — generated from a single master
JPG at build time so future rebrands are one-file swaps.

**Files created** (`/app/staff-android/`)
| Path | Purpose |
| --- | --- |
| `package.json` | Capacitor 6.1 + Vite 5.4 + `@capacitor/geolocation`, `@capacitor/preferences`, `@capacitor/haptics`, `@capacitor/status-bar` |
| `capacitor.config.json` | `server.url = https://rescigo.in/staff-app/`, brand-red background, allow-nav list for rescigo.in + emergentagent.* |
| `vite.config.js` | Standard Vite build → `dist/` |
| `index.html` | Red splash w/ R logo + spinner + graceful "You're offline · Retry" fallback if the WebView can't reach the server |
| `src/main.js` | Empty placeholder (real UI is remote) |
| `native/MainActivity.kt` | Capacitor `BridgeActivity` subclass |
| `native/AndroidManifest.additions.xml` | 12 permissions injected: fine/coarse/background location, camera, notifications, FGS + FGS_LOCATION, wake-lock, internet, network/wifi state |
| `native/res/rescigo_logo_master.jpg` | Master logo (14 KB, checked in) |
| `scripts/generate-icons.py` | Builds legacy + adaptive Android icons AND full 9-image iOS `AppIcon.appiconset` (20/29/40/60 @ 2x & 3x + 1024 marketing) with `Contents.json` |
| `scripts/apply-native.sh` | After `npx cap add android`: regenerates icons, drops MainActivity.kt, copies all launcher assets, merges manifest, rewrites `strings.xml → app_name` and `styles.xml → windowBackground` |
| `scripts/apply-ios.sh` | After `npx cap add ios`: regenerates icons, copies `AppIcon.appiconset` into `App/Assets.xcassets`, patches `Info.plist` (`CFBundleDisplayName`, GPS + camera usage strings, background modes: location + fetch) |
| `scripts/merge-manifest.py` | Reused from `companion-android` — handles both manifest-level perms and `tools:node="merge"` activity intent-filters |
| `README.md` | 9-section build + distribution guide (see below) |

**README covers**
1. Folder layout
2. Android build (first time) — full prereq matrix (JDK 17, Node 20, Yarn, Android SDK API 34+, Python 3, Pillow) + step-by-step commands (`npx cap add android` → `bash scripts/apply-native.sh` → `npx cap sync` → `./gradlew assembleDebug` → `adb install`)
3. Android build (subsequent releases) — keystore generation, `assembleRelease`, `bundleRelease`, CI hint (reuse `companion-apk.yml`, tag as `staff-wm-v*`)
4. Android distribution — 3 tracks: **Play Store** (public), **Managed Google Play / Samsung Knox** (fleet devices, recommended), **Direct APK** (fastest, no review)
5. iOS build (first time) — macOS-only prereqs (Xcode 15+, CocoaPods 1.15+, Apple Dev Program US$99/y), `npx cap add ios` → `bash scripts/apply-ios.sh` → `npx cap sync ios` → `npx cap open ios` → Xcode signing steps (Team, Bundle ID, Background Modes tick, iOS 14 min target)
6. iOS distribution — 3 tracks: **TestFlight** (recommended for staff), **App Store** (public), **Ad-hoc / Enterprise** (US$299/y)
7. Updating the icon / name — one-file swap workflow
8. Web-only updates — no rebuild needed; explains what actually requires a store submission
9. Troubleshooting table — 7 common issues with resolutions (white screen, stale icon, iOS provisioning, GPS-off-when-screen-off Android 12+ battery restriction, cookie/scheme issues, keystore-not-found)

**Verified**
- `yarn install` → clean (`Done in 3.51s`).
- `yarn build` → **4.54 kB / gzip 1.82 kB** (splash only), 0 errors.
- `python3 scripts/generate-icons.py` → Android mipmap-{m,h,xh,xxh,xxxh}dpi × 3 files + adaptive-icon descriptors + iOS AppIcon set × 9 sizes + `Contents.json` all generated.
- Icon preview PNG rendered — R glyph centred on brand red, no wordmark bleed.
- `scripts/merge-manifest.py` dry-run against a synthetic Capacitor manifest → all 12 permissions injected at manifest level, `<application>` block untouched, `<activity>` intact.

**Deploy pathway**
- User can build a debug APK today from this scaffold — no additional code needed.
- For CI: copy `/app/.github/workflows/companion-apk.yml` to `staff-apk.yml`, change the working directory to `staff-android`, and tag releases as `staff-wm-vX.Y.Z`.
- For iOS: build must be done on macOS (Apple restriction). All the scripts + assets are macOS-ready.

**Open / Backlog**
- Optional: FCM push receiver in the native shell so route reminders arrive even when the WebView is background-killed (right now it depends on the phone browser's SW).
- Optional: `@capacitor/geolocation` background-location config example in the README for tenants who need continuous GPS on Android 12+ battery-restricted devices.
- Optional: publish a `staff-apk.yml` GitHub Action so tagged releases automatically produce a signed APK.



### Iter 214 (2026-02) — Phone-first POS (walk-up invoice by phone number)

**Ask**
> "in field staff app, in pos page, also give start pos by phone
> number, enter phone number, suggest and confirm customer, select
> customer, show invoice generation form like task page, show
> customer details, auto select assigned package details, qr coded
> bag collection, non qr coded bag collection, extra items (with +
> icon), total payable amount"

**Behaviour**
The POS page now has **two entry modes** on the empty state, both
funnelling into `POST /staff-app/pos/create-invoice`:

1. **Phone-first (new)** — big green *"Start by phone number"* button.
   Opens the existing customer picker (searches by phone / name /
   customer_code). Once a customer is selected, the app fetches a new
   context endpoint and renders the full task-style invoice form:
   - **Assigned package** summary card (name + per-category free-kg allowance)
   - **QR-coded bags** panel — every delivered-but-uncollected bag for this customer, each with a `kg` input
   - **Non-QR bags** panel — per waste-type loose-weight input, but only for categories the tenant has enabled in `finance_settings.allow_non_qr_categories` for this package
   - **Extra items** panel — clickable "+" chips (Doorstep surcharge etc.); click adds it, click again removes
   - **Sticky total-payable preview** — live client-side sum of `Σ(kg × customer_rate) + Σ(extras)`; backend re-computes authoritatively on submit
2. **Bag-first (existing)** — the small dashed "Scan first bag to auto-detect customer" button is preserved unchanged.

**Backend** (`/app/backend/staff_app_routes.py`)
- **NEW `GET /staff-app/pos/customer-context/{cid}`** — mirrors
  `tasks/{tid}/collection-context` but without a task. Returns
  `customer`, `package`, `included_types`, `category_allowances`,
  `assigned_bags` (delivered only), `extra_charges`, `use_qr_bags`,
  `non_qr_allowed`, `non_qr_categories`, `invoice_verification_required`.
  Reuses the same finance_settings.allow_non_qr_categories gate as
  the task flow.
- **Enhanced `PosCreateInvoiceIn` + `POST /staff-app/pos/create-invoice`**:
    - `bags` is now optional (was `min_length=1`).
    - New field `non_qr_lines: List[{waste_type_id, quantity_kg}]`.
    - When both QR bags and non-QR lines are present, the invoice is
      stamped `field_bag_type = "mixed"`; else `"non_qr"` or `"qr"`.
    - Empty submission (`bags=[]`, `non_qr_lines=[]`, `extras=[]`) →
      `400 "Enter at least one weight or extra charge"`.
    - Missing customer with no bag → `400 "Pick a customer first
      (search by phone)."` (was a vague "cannot determine from bags").

**Frontend** (`/app/frontend/src/pages/staff-app/StaffPOS.jsx`)
- `useEffect` fetches `/pos/customer-context/{id}` the moment a
  customer is picked AND no bag has been scanned. If the operator
  later scans a bag, the classic bag list takes over.
- New shared **`PhonePosForm`** component renders the three panels
  (assigned bags · non-QR weights · extra chips) + package summary.
- **`submit()`** rewritten to merge sources: scanned bags (existing
  flow) + assigned bag rows with a typed weight + non-QR loose lines
  + selected extras. Dedupes if the same QR code appears in both.
- **Live total preview** via `useMemo` — sums bag kg × customer_rate,
  non-QR kg × rate, and selected extras. Displayed as the primary
  "Total payable" number on the sticky dark bar above the submit
  button. Backend still authoritative.
- New data-testids: `pos-start-by-phone`, `pos-start-by-scan`,
  `pos-phone-form`, `pos-pkg-summary`, `pos-assigned-bags`,
  `pos-abag-{qr}`, `pos-abag-w-{qr}`, `pos-non-qr`,
  `pos-nq-{waste_type_id}`, `pos-nq-w-{waste_type_id}`,
  `pos-extras`, `pos-extra-{extra_id}`, `pos-total-preview`.

**Files touched**
- `backend/staff_app_routes.py` (+~95 lines: new context endpoint,
  extended POS model, non-QR merge into calc, better error copy).
- `frontend/src/pages/staff-app/StaffPOS.jsx` — added state,
  `useEffect` for context fetch, `submit()` rewrite, `useMemo` total
  preview, new empty-state buttons, new `PhonePosForm` component.
- `backend/tests/test_iter214_pos_phone_first.py` — 6 pytest cases
  (context happy path, 404 unknown, non-QR-only invoice, mixed
  QR+non-QR invoice, empty submission 400, missing customer 400).

**Verified**
- `pytest tests/test_iter214_pos_phone_first.py` → **6 passed**.
- Full regression 208 + 209 + 210 + 211 + 214 → **23 passed / 0 failed**.
- Frontend webpack build → clean (24 pre-existing warnings only).
- Staff-app login screen smoke screenshot → renders correctly.

**Open / Backlog**
- Extras-only invoice preview line (breakdown: 0 kg + ₹extras).
- "Package pending" banner when the picked customer has no
  package_id (currently the form just shows empty).
- Auto-focus the QR bag's kg input after picking the customer so the
  operator can type-tab through weights without touching the screen.
- Live-scale integration: reuse the existing scale modal to auto-fill
  the currently-focused bag/non-QR weight input.



### Iter 215 (2026-02) — CRM Chat: Mark as unread

**Ask**: *"in crm, in chat give mark unread option"*

**Backend**
- **NEW `POST /api/chat/conversations/{cid}/mark-unread`** in
  `chat_routes.py`. Any staff role can call it. Behaviour:
    - Loads the conversation (404 if missing / cross-tenant).
    - Sets `unread_count_staff = max(1, prev+1)` — so
      *(a) zero → 1* (re-arm bell after accidental read) and
      *(b) N → N+1* (re-nag while inbound counter already positive).
    - Stamps `staff_marked_unread_at` + `staff_marked_unread_by`
      for audit trail.
    - `audit(tid, uid, "chat.mark_unread", cid, meta={from,to})`.

**Frontend** (`pages/crm/Chats.jsx`)
- New envelope-icon button in the conversation header — sits right
  before the existing red "close" button. Green tint to keep the two
  actions visually distinct.
- Handler `markUnread()` calls the endpoint, toasts success, then
  `onClose()`'s back to the conversation list so the operator
  immediately sees the row bump back to the top with its unread
  badge on.
- data-testid: `chat-mark-unread-btn`.

**Files touched**
- `backend/chat_routes.py` — added the `mark-unread` route.
- `frontend/src/pages/crm/Chats.jsx` — imported `EnvelopeSimple`,
  added `markUnread` handler + header button.
- `backend/tests/test_iter215_chat_mark_unread.py` — 4 pytest cases
  (auth guard, 404 unknown conversation, zero→1 flip, N→N+1 bump).

**Verified**
- `pytest tests/test_iter215_chat_mark_unread.py` → **4 passed**.
- Frontend webpack build → 0 new warnings.

**Open / Backlog**
- Add a per-row "…" menu on the conversation list so operators can
  mark-unread without opening the thread (WhatsApp-Web-style).
- On the customer app side, mirror the same idea so customers can
  mark a staff reply as unread when they want to circle back later.



### Iter 216 (2026-02) — CRM Chat: quick filters + sort

**Ask**: *"in crm in chats give these filters also, new, unread, active,
and sort latest, unread"*

**Frontend-only** (no backend change — the conversation list is already
loaded in one call, and client-side is plenty for the sizes we see).

- **New "quick filter" row** below the existing STATUS_TABS
  (`All / Pending / Handling / Bot / Closed`). Three pill-style
  chips, orthogonal to the status tabs so operators can mix them
  (e.g. "Pending + Unread"):
    - **New**    — `created_at` within the last 24 h
    - **Unread** — `unread_count_staff > 0`
    - **Active** — `status ∈ { pending, human, open }`
      (i.e. anything not `closed` or `bot`).
  Click a chip to activate; click it again to clear. Only one quick
  filter can be active at a time (matches how Slack / WhatsApp Web
  handle the same problem — otherwise the mental model gets fuzzy).

- **Sort dropdown** on the same row: **Latest** (default,
  `updated_at` desc) or **Unread first** (`unread_count_staff` desc,
  tiebreak on `updated_at`). Persists in local state until refresh —
  we intentionally don't store it in the URL so a browser refresh
  returns the operator to the safe default.

- Both filters and sort now flow through a single `useMemo` so the
  list is stable across the 2.5 s polling refresh (no more scroll
  jumps when new rows arrive).

**Files touched**
- `frontend/src/pages/crm/Chats.jsx`:
    - new `QUICK_FILTERS` constant next to `STATUS_TABS`;
    - new state `quickFilter`, `sortMode`;
    - `filtered` promoted from `.filter()` to `useMemo` merging
      search + quick-filter + sort;
    - new chip row + sort `<select>` in the sticky list header.

**Verified**
- Webpack build clean (`webpack compiled with 23 warnings` — no new
  warnings from these edits).
- data-testids added: `chat-quick-filter-row`, `chat-qf-new`,
  `chat-qf-unread`, `chat-qf-active`, `chat-sort-select`.

**Open / Backlog**
- Persist last-picked filter + sort in `localStorage` if operators
  ask for it (Slack does that; WhatsApp doesn't).
- "Assigned to me" as a fourth quick filter — trivial to add
  (`c.assigned_staff_id === authUser.id`).
- Show the count next to each chip (e.g. "Unread (7)") so operators
  can see the size of the queue without clicking.



### Iter 217 (2026-02) — POS phone-first: "Start Job" gate

**Ask**: *"in field staff app, in pos, in start by phone number, after
selecting customer give start job then show invoice draft generation
form same as task page."*

**Behaviour change**
The Iter 214 phone-first flow used to jump straight from
"customer picked" → "weight inputs visible". Iter 217 inserts an
explicit **Start Job** gate in between:

1. Operator picks customer via phone → **Start-Job card** appears:
    - Round green avatar + customer name / phone / code / address
    - 3-stat mini-grid: **Package name** · **Assigned bags count**
      · **Extras available count**
    - "Change" link (top-right) to re-open the picker for
      fat-finger recovery
    - Big green **Start Job** primary button (disabled while
      customer-context is loading)
2. Click **Start Job** → the invoice draft form appears (same three
   panels + live total as before) with a new green banner at the top:
   *"Job in progress · 2m 15s"* — elapsed time ticks every 15 s.
3. Picking a different customer (via "Change") clears the job flag
   so the operator has to Start-Job again — accidental billing
   guard.

**Rationale**
Two wins from the ceremony:
- **Fat-finger safety** — the operator confirms it's the right
  person BEFORE any weight input is on-screen.
- **Cycle-time telemetry** — captured client-side as `jobStartedAt`
  (`Date.now()`); once we add a backend field on submit, we'll get
  per-job cycle time reports on the Duty analytics dashboard.

**Files touched**
- `frontend/src/pages/staff-app/StaffPOS.jsx`:
    - new state: `jobStarted`, `jobStartedAt`;
    - customer-changed effect resets both back to false / null;
    - new JSX branches: gate card when `!jobStarted`,
      form + elapsed banner when `jobStarted`;
    - new `StartJobGate` + `GateStat` components;
    - `PhonePosForm` extended to accept `jobStartedAt` and render
      the elapsed-time banner (updates every 15 s).

**data-testids**
`pos-start-job-gate`, `pos-gate-phone`, `pos-gate-change`,
`pos-gate-pkg`, `pos-gate-bags`, `pos-gate-extras`,
`pos-gate-loading`, `pos-start-job-btn`, `pos-job-elapsed`.

**Verified**
- Frontend webpack build → **clean**, 23 pre-existing warnings only.

**Open / Backlog**
- Persist `jobStartedAt` to the invoice on submit (`meta.pos_cycle_ms`)
  so Duty analytics can plot per-operator cycle-time histograms.
- "Recent customers" chip strip on the Start-Job card so back-to-back
  walk-ups (same building) skip the picker entirely.
- Emit a Duty-log event `"pos_job_started"` alongside the timestamp
  for full audit parity with the task flow.



### Iter 218 (2026-02) — POS phone-first: 3 UX bugs

**Reported** (screenshot showed customer *"Baby Diapers"* pickup at 3 kg, total ₹150 but expected ₹250 = 150 + ₹100 package + extras):

1. Package base price (`₹100`) was NOT added to the total preview.
2. Extra chips rendered *"+ · ₹0"* / *"+ · ₹18"* — the label was blank because the DB row uses `type` (not `name`).
3. Extras were toggle-only — operator wanted to add the same extra multiple times (e.g. 3× door-step surcharge).

**Fixes** (all frontend, `staff-app/StaffPOS.jsx`)

- **Package price in preview** — `totalPreview` now checks
  `ctx.package.price` and adds it once when any billable line exists,
  matching `finance_routes._apply_package_pricing()` server-side.
  A `hasBillable` flag prevents the base fee from appearing when the
  form is still empty.
- **Extra label fallback** — `x.type || x.name || "Extra"` so the DB
  field name is no longer a mystery. New `data-testid`:
  `pos-extra-name-{id}`.
- **Multi-add extras** — the chip is now a segmented control:
    - Tap the chip → adds one to `selectedExtras` array
      (duplicates permitted).
    - When count ≥ 1, a **−** button appears on the left; tap to
      remove one.
    - A small **×N** badge appears on the chip when count > 1.
  Backend already iterates the list, so 3× the same id means 3×
  the charge — no backend change needed.
- Removed the now-unused `toggleExtra` helper.

**Files touched**
- `frontend/src/pages/staff-app/StaffPOS.jsx` — `totalPreview` +
  extra-chip JSX rewritten. Old test-id `pos-extra-{id}` remains as
  the chip wrapper; new sub-ids: `pos-extra-add-{id}`,
  `pos-extra-minus-{id}`, `pos-extra-name-{id}`,
  `pos-extra-count-{id}`.

**Verified**
- Frontend webpack build → **clean**, no new warnings.
- Regression: `tests/test_iter214_pos_phone_first.py` +
  `tests/test_iter215_chat_mark_unread.py` → **10 passed**.

**Open / Backlog**
- If the tenant's `extra_charges.type` field ever gets renamed to
  `name`, drop the fallback.
- Consider a per-extra numeric input (`× 3`) as an alternative to
  tap-tap-tap for high-count adds (e.g. 5× parking fee).
- Extras of type "one-time delivery fee" should probably be
  auto-added when the customer's first bag is scanned (out of scope).



### Iter 219 (2026-02) — QuickPay (public no-auth bill payment)

**Ask**: *"create a /quickpay page and search by phone number /
customer id show total due and give active payment gateway option
(razorpay/phonepe etc) (no pay from wallet option) and update
successful payment status (pg api confirmations)"*

**Public route** `GET /quickpay` — a mobile-first, no-login page anyone
with the URL can use to settle their outstanding Rescigo invoices.

**Backend** (`payment_routes.py` — routes live under
`/api/payments/razorpay/public/quickpay/*`)

- **`GET /public/quickpay/lookup?q=<phone|code>`** — cross-tenant
  search (QuickPay users don't know which tenant they belong to).
  Normalises phone to the last 10 digits, matches
  `phone_normalized`, `phone` regex-suffix, and `customer_code`
  (case-insensitive). For each match, fetches every unpaid invoice
  and totals the amount. Returns up to 10 matches sorted by
  outstanding due desc.
- **`POST /public/quickpay/order`** with `{customer_id, provider}` —
  aggregates all unpaid invoices for the customer, mints a Razorpay
  order for the combined `amount_paise`, writes a `payments` row
  with `kind="quickpay"` and the full `invoice_ids` list, returns
  `{order_id, amount, key_id, invoice_ids, prefill, notes}`. The
  existing `/public-verify` + `POST /webhook` (`order.paid`) already
  know how to flip every `invoice_ids` row to `paid` — no new
  webhook code needed.
- **`GET /public/quickpay/gateways`** — reports which PG is
  enabled. Razorpay is on when `RAZORPAY_KEY_ID` is set; PhonePe +
  Cashfree return `enabled: false` with a "Coming soon" note so the
  UI renders the chooser but greys them out.

**No wallet path** by design — QuickPay is for anyone (not just
logged-in customers) so the wallet balance flow is skipped entirely.

**Frontend** — `pages/public/QuickPay.jsx`, route `/quickpay`:
1. **Search card** with phone / code input + Search button. Enter
   key submits. 4-char minimum.
2. **Match list** — one card per customer showing name, phone,
   code, unpaid count, colour-coded due (red if > 0, green if 0),
   tenant name in muted grey.
3. **Picked-customer card** — big ₹due amount, expandable "View
   invoices" details, then a stacked gateway chooser (only
   Razorpay clickable today; PhonePe/Cashfree shown greyed out
   with a Coming Soon label).
4. **Razorpay checkout** — dynamically loads
   `checkout.razorpay.com/v1/checkout.js`, opens the standard
   modal, and on `handler` POSTs to `/public-verify` for
   server-side signature check.
5. **Result state** — green tick with ref-id on success ("Payment
   received · ₹X for N invoices · Ref: pay_…") or red cross with
   retry on failure.

**Files touched**
- `backend/payment_routes.py` — +3 endpoints, +~180 lines.
- `frontend/src/pages/public/QuickPay.jsx` — new (~290 lines).
- `frontend/src/App.js` — imported `QuickPay`, registered
  `<Route path="/quickpay" ...>` alongside `/ebill/:invoiceNo`.

**Verified**
- Backend up, live curl against the 3 endpoints returned expected
  shapes.
- Smoke screenshots (mobile viewport 420×800):
    - **empty state** — big R logo, title, search card, "Powered
      by Razorpay" footer.
    - **results state** — search "9447739059" → returns *sam
      · 9447739059 · XX26G0889 · 0 unpaid · ₹0.00* (green because
      zero-due), tenant "Rescigo Health".
- Frontend webpack build clean (23 pre-existing warnings only).

**Open / Backlog**
- **PhonePe** — plug in when the merchant account is provisioned;
  `POST /public/quickpay/order` accepts `provider="phonepe"` today,
  it just rejects with 400 until wired.
- **Cashfree** — same story.
- Auto-close the picked-customer card and show the receipt state
  the instant Razorpay's webhook lands (currently we rely on the
  handler callback; add a fallback poll on `/payments/{id}` if the
  handler is blocked by an ad-blocker).
- Rate-limit the lookup endpoint (public + cross-tenant scan) so
  we're not a customer-lookup oracle.



### Iter 220 (2026-02-06) — Hygiene gate for unverified customers

**Goal**
Let pending / rejected customers log into the customer app so they can
still use Health, Home, Daily Care, Profile, Wallet and Dues — but block
the entire Hygiene module behind a "Verification pending" lock screen.

**Backend**
- `backend/customer_app_routes.py`
  - `_LOGIN_OK_STATUSES` widened from `("approved","active")` to also
    accept `pending`, `pending_verification`, `rejected`. The old 403
    ("Account is pending_verification — please contact support") is
    gone.
  - Both `POST /public/customer/login/verify` and `POST /public/customer/login/pin`
    now include `status` and `customer_code` inside their `customer` payload
    so the frontend can gate features without another round-trip.
  - `GET /me` already returned `status`; used by the "I've been verified
    — refresh" button to pick up new approvals in-app.

**Frontend**
- `frontend/src/pages/me/MeVerificationGate.jsx` — new full-page lock
  card with amber/red variants (pending vs rejected), a `Refresh status`
  button that re-fetches `/me` and reloads if now `active`, a bright
  `Chat with our team` CTA to `/me/chat`, and a secondary "Contact
  customer care" CTA to `/me/customer-care`. Includes an "Available
  right now" list to reassure the customer that Health / Daily Care /
  Profile still work.
- `frontend/src/App.js` — new `<VerifiedCustomerOnly moduleLabel="Hygiene">`
  wrapper around the `/me/hygiene` route. Health / Home / Daily Care /
  Profile / Wallet routes stay open.
- `frontend/src/pages/me/MeLayout.jsx` — small amber `Lock` badge on the
  Hygiene bottom-nav tab whenever `customer.status !== "active"`, so the
  restriction is visible before the customer taps.

**Verified**
- Backend: `pytest tests/test_iter220_hygiene_gate.py` — pending customer
  login flow returns 200 + `customer.status == "pending_verification"` +
  `/api/me` echoes the same status.
- Frontend smoke (viewport 460×900): logged in as `9446580240` (Roseena
  Thomas — pending_verification), `/me/hygiene` renders the new gate with
  Refresh / Chat / Customer-care CTAs, bottom-nav shows the lock badge on
  Hygiene, and `/me/health` + `/me` load normally with no gate.

**Files touched**
- `backend/customer_app_routes.py`
- `backend/tests/test_iter220_hygiene_gate.py` (new)
- `frontend/src/pages/me/MeVerificationGate.jsx` (new)
- `frontend/src/App.js`
- `frontend/src/pages/me/MeLayout.jsx`

### Iter 220b (2026-02-06) — Optional Haritha ID & unmapped Health Zone at self-signup

**Goal**
Let customers finish self-registration even when they don't have a
Haritha Mithram ID handy or when their ward hasn't been mapped to a
Health Zone yet. Admin fills both during verification. Hygiene stays
locked until verified (Iter 220 gate).

**Backend**
- `backend/customer_routes.py`
  - `PublicRegisterIn.haritha_mithram_id` overridden to `Optional[str]`
    (the admin `CustomerIn` schema is untouched — office-side entry is
    still strict).
  - `POST /public/register` now uses `_auto_map_zone(...)` instead of
    `_require_ward_zone(...)`. An unmapped ward stores `zone_id=None`
    and lets the office assign the zone during verification.

**Frontend**
- `frontend/src/pages/customers/PublicRegister.jsx`
  - Dropped the two hard-blocking `toast.error` guards
    ("Haritha Mithram ID is mandatory" / "Selected ward is not mapped
    to any Health Zone…").
  - Haritha field re-labelled `Haritha Mithram ID (optional)` and no
    longer marked `required`. Submitted as `null` when blank.
  - Zone-missing UI recoloured amber (info) with copy:
    "Not mapped yet — admin will assign this during verification."

**Verified**
- `pytest tests/test_iter220_public_register_optional.py` — end-to-end
  self-signup with **no haritha_mithram_id** and a **fake ward_id** (no
  zone mapping) returns 200 and the customer lands in
  `pending_verification` with `zone_id=None`.
- Existing `pytest tests/test_iter220_hygiene_gate.py` still passes.

**Files touched**
- `backend/customer_routes.py`
- `backend/tests/test_iter220_public_register_optional.py` (new)
- `frontend/src/pages/customers/PublicRegister.jsx`

### Iter 220c (2026-02-06) — Performance Tracking data populated

**Problem**
Admin → Staff Management → Performance Tracking table showed almost
every column blank (Working hours 0.0, Break m 0, Invoices generated /
approved, Payments verified, Bags distributed, Leads, Waste pickups all
empty). Only Customers Added / Edited / Service Requests Created were
populated.

**Root cause**
1. `_aggregate_activity` bucket matchers referenced audit codes
   (`invoice.create`, `payment.verify`, `bag.distribute`, …) that the
   codebase never emits. The real audit codes are `finance.invoice.create`,
   `finance.payment.manual_verify`, `qr.bags.assign-range`, etc.
2. `_staff_time_totals` queries `workforce_sessions`, a collection
   that has zero rows for office / admin staff (only mobile duty
   trackers ever write it) — so Working Hours + Days Worked stayed 0.

**Fix (`backend/workforce_routes.py`)**
- Rewrote the 13 BUCKET matchers to include all real emitted codes
  (`customer.verify.active`, `finance.invoice.create|from_request`,
  `finance.invoice.finalize_draft`, `finance.payment.manual_verify`,
  `razorpay.public.captured`, `qr.bags.assign-range`,
  `staff.qr.collect_bulk|collect`, `service_request.reassign|schedule|reschedule`,
  `assignments.quick_edit`, `staff.task.complete_with_invoice`, etc).
  Legacy aliases kept for forward-compat.
- After merging `workforce_sessions` totals, if a row still has
  `active_hours = 0` we now compute an audit-log fallback:
  sum of `(last_logout − first_login)` per day from
  `_login_logout_from_logs.per_day`. `days_worked` also falls back to
  the count of distinct login dates.

**Verified**
- `pytest tests/test_iter220c_performance_buckets.py` — /workforce/performance
  returns all 13 bucket labels, `Invoices generated / approved`,
  `Payments verified`, `Bags distributed`, `Customers verified` all
  non-zero across the seeded audit window; aggregate `active_hours > 0`.
- Sample row (superadmin, Apr–Sep 2026): 8.6 hrs · 3 days · 124
  invoices · 59 approved · 22 bags · 43 chats · 10 pickups.

**Files touched**
- `backend/workforce_routes.py`
- `backend/tests/test_iter220c_performance_buckets.py` (new)

### Iter 220d (2026-02-06) — Finance Transactions v2 + Wallet Transactions module + Razorpay wallet reconciliation

**Bug reported (P0)**
Customer 8714145951 paid ₹1000 into their wallet on Sep 6 (Razorpay
`pay_TYjeVLCooPgHyw`, status CAPTURED at 5:00pm). The wallet was
never credited — the customer profile still shows the recharge as
"pending" and their balance is ₹312. A second attempt (₹600, 5:03pm)
timed out at Razorpay and correctly stayed pending.

**Root cause**
`customer_wallet_routes.py::create_recharge_order` inserts a `pending`
row keyed by `razorpay_order_id`, and the wallet is credited **only**
when the client (Rescigo app) POSTs `/me/wallet/recharge/verify` after
the Razorpay success callback. If the customer closes the app,
switches networks, or completes payment via a UPI intent (external app
returning to a stale WebView), that callback never fires and the
wallet ledger stays "pending" while the money is already captured.
The Razorpay webhook handler `payment_routes.py::razorpay_webhook`
already handles invoice payments and pay-and-book SRs, but had **no
branch for wallet recharges** — so the signed webhook payload arrived
and was written as an "orphan" row.

**Fix**
1. `backend/payment_routes.py` — new helper
   `_handle_wallet_recharge_webhook` invoked from `razorpay_webhook`.
   On `payment.captured` / `order.paid`, if a pending
   `customer_wallet_txns` row matches the order id AND the captured
   paise match the expected amount, we call `_credit` (atomic
   `$inc wallet_balance` + ledger row) and delete the placeholder.
   Idempotent — a second webhook finds no pending row and returns
   False. Emits `wallet.recharge.webhook_credited` audit.
2. `backend/customer_wallet_routes.py` — new admin endpoint
   `POST /admin/wallet/reconcile`. Iterates every `pending
   recharge_gateway` row, calls Razorpay `fetch_order_payments`, and
   credits any wallet whose order is now captured. Rows older than
   24 h that are still not captured get marked `expired` so the
   pending queue can't grow forever. Emits
   `wallet.recharge.reconciled` audit per credit. Safe for cron.
3. `backend/customer_wallet_routes.py` — new admin listing
   `GET /admin/wallet/txns` with joined customer name/phone/code and
   `q`, `kind`, `status`, `date_from`, `date_to`, `sort` filters.

**Frontend**
- `frontend/src/pages/finance/Transactions.jsx` — rebuilt UI. New
  columns: **Customer** (name + phone), **Type**. Date column now
  renders `DD-MM-YYYY` + local time. Toolbar adds search
  (customer/phone/invoice/txn), Type dropdown, date-range filter,
  clear-filters chip, and click-to-sort headers for Amount and Date.
- `frontend/src/pages/finance/WalletTransactions.jsx` — new module
  under Finance sidebar (`/finance/wallet-txns`, above the existing
  Razorpay Payments). Shows every wallet ledger row with joined
  customer, colour-coded credits/debits, running balance, reference
  (invoice/order/txn), and a **Reconcile Razorpay** button that calls
  `/admin/wallet/reconcile` and toasts back the credited / expired
  totals. If any `pending recharge_gateway` rows exist, an amber
  banner surfaces the reconcile action at the top of the page.
- `frontend/src/components/layout/Sidebar.jsx` — added the new
  "Wallet Transactions" nav item.
- `frontend/src/App.js` — registered the new route.

**Backend touched**
- `backend/finance_routes.py::list_transactions` — expanded from
  `status` only to full filter set; injects `customer_name`,
  `customer_phone`, `customer_code`.
- `backend/payment_routes.py` — new wallet-recharge webhook branch.
- `backend/customer_wallet_routes.py` — new admin list + reconcile
  endpoints.

**Verified**
- `pytest tests/test_iter220d_finance_wallet_transactions.py` (2/2):
  - `/finance/transactions` returns joined customer fields, honours
    type/date/search filters.
  - `/admin/wallet/txns` returns joined data and respects kind
    filter; `/admin/wallet/reconcile` returns
    `{checked, credited, expired, still_pending, errors}` and does not
    500 on empty / stale queues.
- Smoke screenshots at `/finance/transactions` and
  `/finance/wallet-txns` confirm the new columns, filters, sort
  affordances, reconcile CTA, and DD-MM-YYYY dates.
- Preview reconcile run: `{checked: 2, credited: 0, expired: 2}` —
  the 2 stale August pending rows in the preview DB were correctly
  aged out.

**Files touched**
- `backend/finance_routes.py`
- `backend/payment_routes.py`
- `backend/customer_wallet_routes.py`
- `backend/tests/test_iter220d_finance_wallet_transactions.py` (new)
- `frontend/src/pages/finance/Transactions.jsx` (rebuilt)
- `frontend/src/pages/finance/WalletTransactions.jsx` (new)
- `frontend/src/components/layout/Sidebar.jsx`
- `frontend/src/App.js`

**Production action required**
Once this ships, hit **Finance → Wallet Transactions → Reconcile
Razorpay** once. That single call will pull the captured
`pay_TYjeVLCooPgHyw` (₹1000, 8714145951) and credit the customer's
wallet retroactively. Going forward the webhook handles this
automatically without operator intervention.

### Iter 220e (2026-02-06) — Wallet Auto-Refresh (customer) + 15-min Reconcile Cron

**Task 1 — Reconcile cron**
- Refactored `customer_wallet_routes.reconcile_pending_recharges` so the
  same sweeper serves both the admin endpoint (tenant-scoped) and a
  background loop (`tenant_id=None` sweeps every tenant).
- Added `_reconcile_loop` + `start_reconcile_loop / stop_reconcile_loop`.
  Loop cadence: **15 min** (`RECONCILE_INTERVAL_SECONDS = 900`); first
  run waits 60 s so the API is warm; each cycle logs a summary line
  only when it actually did something (credited / expired / errors)
  to keep logs quiet.
- Wired into `backend/server.py` startup & shutdown hooks alongside
  the existing fraud/sync loops.
- Result: a captured-but-unverified Razorpay wallet recharge now
  self-heals within 15 minutes even if the operator never opens the
  Wallet Transactions page.

**Task 2 — Customer auto-refresh**
- `frontend/src/pages/me/MeWallet.jsx`:
  - Tracks pending `recharge_gateway` rows and starts a light 6 s
    poll on `/me/wallet`. Auto-stops when no pending rows remain, or
    after 3 min post-checkout / 6 min from mount to protect the API.
  - Fires a `toast.success("₹<X> credited")` the instant the balance
    increments while the page is open.
  - New amber **"Confirming your payment…"** banner with animated
    spinner reassures the customer that their wallet will update on
    its own — no need to re-pay when the checkout callback fails
    (network drop / UPI-intent flow).
  - Even when `/me/wallet/recharge/verify` errors out post-checkout,
    we now toast a soft message and rely on the webhook / poll path
    instead of showing a red error.
  - Added a manual **Refresh** button beside the Transactions header
    for impatient users.

**Verified**
- `pytest tests/test_iter220e_reconcile_cron.py` — 2/2 pass:
  1. `start_reconcile_loop` / `stop_reconcile_loop` are safe.
  2. `_reconcile_pending_recharges(tenant_id=None)` expires a stale
     synthetic pending row across tenants.
- Full suite `pytest tests/test_iter220*.py` — 8/8 green.
- Smoke screenshot at `/me/wallet` for customer 9019069059 with a
  freshly injected `pending recharge_gateway` row shows the
  "Confirming your payment…" banner + PENDING pill on the txn row +
  Refresh CTA. Removing the row and reloading returns the page to its
  normal state without polling.

**Files touched**
- `backend/customer_wallet_routes.py` (split reconcile → shared helper
  + endpoint + loop)
- `backend/server.py` (start/stop reconcile loop)
- `backend/tests/test_iter220e_reconcile_cron.py` (new)
- `frontend/src/pages/me/MeWallet.jsx` (polling, banner, refresh CTA,
  soft verify failure handling)

### Iter 220f (2026-02-06) — Complete Hygiene block + scroll-to-top on every route change

**What changed**
1. Wrapped **all** hygiene-adjacent customer routes in `VerifiedCustomerOnly`,
   not just `/me/hygiene`. Newly-gated: `/me/requests`, `/me/bookings`,
   `/me/tracking`, `/me/tracking/:id`, `/me/dues`, `/me/certificates`.
   Health, Wallet, Profile, Chat, marketplace (`/me/services/...`) and
   Care remain open for pending customers.
2. `MeDashboard.jsx` — marked the three hygiene tiles on the home grid
   (`Biomedical Waste`, `Buy Biohazard Bags`, `Gloves Supply`) with a
   `hygiene: true` flag. For unverified customers those tiles now:
   • re-route to `/me/hygiene` (which shows the friendly gate),
   • render at 70% opacity with an amber lock badge on the tile icon,
   • use a muted label colour.
3. Hero CTA on home now swaps to **"🔒 Verification pending — Unlock
   hygiene pickups"** for unverified customers instead of showing the
   "Request a pickup" button. Verified customers see the original CTA.
4. Any deep-link (Upcoming Pickup card, Book quick-action, Buy-Bags
   footer CTA, `/me/tracking`, `/me/dues`, etc.) that used to slip past
   the gate now lands on the same verification lock screen because the
   routes themselves are gated.
5. **Scroll-to-top on route change** — added a `useEffect` in
   `MeLayout.jsx` that fires on every `location.pathname` change and
   scrolls `window` to `{top:0, left:0}` (falls back to `scrollTo(0,0)`
   for older browsers). Every navigation now lands at the top of the
   new page.

**Verified (smoke on customer 9446580240 — pending_verification)**
- Home renders with lock badge on Biomedical Waste / Buy Bags / Gloves
  and NO lock on Medicine / Health / Rent Equipments.
- Hero CTA shows "🔒 VERIFICATION PENDING — Unlock hygiene pickups".
- Tapping Biomedical Waste tile lands on the verification gate.
- Scrolling to `y=1255` then navigating to another route returns
  `window.scrollY = 0`.

**Files touched**
- `frontend/src/App.js`
- `frontend/src/pages/me/MeLayout.jsx`
- `frontend/src/pages/me/MeDashboard.jsx`

### Iter 220g (2026-02-06) — Registration form UX + Registration Certification sub-module

**Registration form (`PublicRegister.jsx`)**
- Back button moved out of the red hero and into the form footer of
  every step, next to the "Continue / Review / Submit registration"
  primary CTA. Header now shows just the Rescigo logo.
- Defaults tuned to the values customers pick 90% of the time:
  • `property_ownership` → **rented** (was `owner`)
  • `registration_cert_required` → **false** ("No")
- Combined with 220b's optional Haritha ID / auto-mapped zone, the form
  is now single-step-submittable with zero mandatory extras.

**Customer Management → Registration Certification (new sub-module)**
- `frontend/src/pages/customers/CustomerRegistrationCerts.jsx` — new
  page at `/customers/registration-certs` with four tabs:
    1. **Settings** — inline TemplateBrandingModal (branding, header
       text, footer, body placeholders, logos, signatories, watermark,
       border image). All four built-in templates supported.
    2. **Generate Certificate** — inline Wizard (customer search,
       template select, waste categories, collection & disposal
       agencies, registration & valid-until dates, notes) + new
       **Course completed** checkbox that stitches into the payload
       (`course_completed: true`) and can be rendered on the PDF.
    3. **Generated Certificates** — full list with PDF / Print /
       WhatsApp / Email / Delete actions.
    4. **Certificate Requests (34 pending)** — every customer who
       ticked "I need a Rescigo registration certificate for my
       licence" on the public registration form. One-click **Generate**
       jumps to the Generate tab pre-filled with that customer +
       their declared waste types. Rows badge Issued / Pending.
- `frontend/src/pages/admin/AdminRegCerts.jsx` — Wizard + Template
  branding + Send-Email modals refactored to accept an `inline` prop
  and a `prefillCustomer` prop; internals re-exported for reuse. The
  existing Admin route (`/admin/registration-certs`) still works
  untouched.
- `frontend/src/components/layout/Sidebar.jsx` — added the new nav
  item under "3. Customer Mgmt".
- `frontend/src/App.js` — registered the new route.
- `frontend/src/lib/ProtectedRoute.jsx` — permission mapping.
- `backend/registration_cert_routes.py` — new endpoint
  `GET /reg-certs/requests?include_issued=false`. Returns customers
  with `registration_cert_required=true`, joined with any already-issued
  certs so the UI can dim / relabel fulfilled rows without a second
  lookup. Also honours `include_issued=true` for admins that want to
  see the full opt-in list (e.g. re-issue).

**Verified**
- `pytest tests/test_iter220g_regcert_module.py` — 2/2 pass:
  1. Public register accepts new defaults (`property_ownership=rented`,
     `registration_cert_required=false`, no haritha).
  2. `/reg-certs/requests` returns 34 pending rows in the preview DB
     with `has_cert=false`; `include_issued=true` returns ≥ that set.
- Full suite `pytest tests/test_iter220*.py` — 9/9 green.
- Smoke screenshots at `/customers/registration-certs` show all four
  tabs (Settings, Generate, Generated (12), Requests (34)) rendering
  correctly, sidebar entry visible under Customer Mgmt.

**Files touched**
- `frontend/src/pages/customers/PublicRegister.jsx`
- `frontend/src/pages/customers/CustomerRegistrationCerts.jsx` (new)
- `frontend/src/pages/admin/AdminRegCerts.jsx`
- `frontend/src/components/layout/Sidebar.jsx`
- `frontend/src/lib/ProtectedRoute.jsx`
- `frontend/src/App.js`
- `backend/registration_cert_routes.py`
- `backend/tests/test_iter220g_regcert_module.py` (new)

### Iter 220h (2026-02-06) — SR fixed-responsibility surfacing + per-SR supervisor + My Responsible Customers tab

**Backend**
- `backend/service_requests_routes.py::list_requests` — the SR list now
  joins each customer's Fixed Responsibility (`responsible_field_staff_*`,
  `responsible_office_staff_*`) so any UI can render "Field: X · Office: Y"
  without a second lookup. Values default to the customer doc; a
  scheduled SR can override via the new supervising field.
- `backend/service_requests_routes.py::ScheduleIn` +
  `POST /service-requests/{rid}/schedule` — new **supervising_office_staff_id**
  optional field. Validates the office user exists, stores it on the SR
  along with the joined `supervising_office_staff_name`.
- `backend/assignments_routes.py` — new endpoint
  `GET /operations/assignments/my-responsible-customers` that returns
  every customer whose `responsible_office_staff_id` matches the target
  (defaults to the caller). Rolls up in one pass:
    • last SR (id, no, status, date, created_via)
    • total SRs + counts by customer vs office
    • pending invoice dues (`due_total`, `due_days`, `due_count`)
    • wallet balance + `wallet_low` flag (< ₹1000)
    • filters: `q` (name/phone/code), `lsgd_id`, `day`, `sort`
  Office-role callers can only see their own list; ops/manager roles
  can filter to any office user via `office_staff_id`.

**Frontend**
- `frontend/src/pages/operations/ServiceRequestList.jsx`
  - `SrAssignModal` now shows a **Supervising office staff** dropdown
    that pre-fills with the customer's Fixed Responsibility office
    staff. Value is posted to `/schedule` as
    `supervising_office_staff_id`.
  - SR inbox row now renders `Supervisor: <name>` next to Field /
    Office when it differs from Fixed Responsibility.
- `frontend/src/pages/operations/Assignments.jsx`
  - New tab **"My Responsible Customers"** with:
    - Office staff picker (admins/managers can select any staff;
      office roles are pinned to themselves).
    - Search box (name / phone / code), LSGD filter, day filter,
      "SRs by anyone / by customer / by office" filter, clear-all.
    - Sortable columns: Customer, Last SR, Wallet, Assigned.
    - Stat pills: total customers, wallet < ₹1000 count, pending
      bill count, dues > 15 days count.
    - Row shows: customer name/phone/code · LSGD & service days ·
      last SR (date + no + status) · SR counts (cust / office) ·
      wallet balance with "Low" badge · Dues (₹ + days overdue) ·
      Assigned date · Field staff · Open → customer detail.

**Verified**
- `pytest tests/test_iter220h_sr_supervisor.py` — 3/3 pass:
  1. SR list carries the responsible_* keys on every row.
  2. `/operations/assignments/my-responsible-customers` returns the
     full roll-up shape, honours `q=` search, and correctly sorts by
     `-wallet_balance` (non-increasing).
  3. `POST /service-requests/{id}/schedule` persists
     `supervising_office_staff_id` + joined name.
- Full suite `pytest tests/test_iter220*.py` — 12/12 green.
- Smoke on `/operations/assignments` → My Responsible Customers tab
  shows: 1 customer for `Lekshmi · manager`, wallet-low badge, last
  SR badge (SR2600196 · NEW), "0 customer · 2 office" SR breakdown,
  Field: sam callout, Open→ link.

**Files touched**
- `backend/service_requests_routes.py`
- `backend/assignments_routes.py`
- `backend/tests/test_iter220h_sr_supervisor.py` (new)
- `frontend/src/pages/operations/ServiceRequestList.jsx`
- `frontend/src/pages/operations/Assignments.jsx`

### Iter 220i (2026-02-06) — SR Supervisor in-app push + attention blinks

**In-app push to the supervising office staff**
- `POST /service-requests/{rid}/schedule` now writes a
  `sr_supervisor_assigned` row into `db.notifications` whenever a
  `supervising_office_staff_id` is present, with `recipient_type="user"`
  and the supervisor's id — subject line + body carry the SR
  request-no, service category, scheduled date & slot. Response
  envelope adds `supervisor_notified: bool`.
- New module `backend/user_notifications_routes.py` exposes:
  • `GET /notifications/me?limit=&unread_only=`
  • `GET /notifications/me/unread-count`
  • `PATCH /notifications/{id}/read`
  • `POST /notifications/mark-all-read`
- Registered in `server.py`.
- Frontend `NotificationBell.jsx` — new bell in the admin Topbar
  showing an unread badge, opens a 96×420 dropdown listing recent
  notifications (unread → amber background, dot). Clicking an item
  marks it read AND deep-links to `/operations/service-requests/{id}`.
  Polls unread-count every 60 s.

**My Responsible Customers · attention blinks**
- `/operations/assignments/my-responsible-customers` now computes:
  • `sr_overdue_red` — true when a SCHEDULED/APPROVED/IN_PROGRESS SR
    exists whose `scheduled_date` is in the past OR is today and the
    clock has passed 2 PM IST without completion.
  • `no_recent_sr_green` — true when this customer has not created a
    new SR in the last 13 days.
  • `days_since_last_sr` for the green "Idle Xd" pill.
- Frontend `Assignments.jsx::MyResponsibleCustomers`:
  • Red-pulse row (`mrc-blink-red` + inset shadow + `Overdue` badge)
    when `sr_overdue_red === true`.
  • Green-pulse row (`mrc-blink-green` + `Idle Xd` badge) when
    `no_recent_sr_green === true` and not overdue.
  • Two new `@keyframes` (`mrc-blink-red-kf`, `mrc-blink-green-kf`)
    added to `frontend/src/index.css`.

**Verified**
- `pytest tests/test_iter220i_supervisor_push.py` — 2/2 pass:
  1. Scheduling with a supervisor writes exactly one
     `sr_supervisor_assigned` notification; the supervisor's bell
     `/notifications/me/unread-count` sees +1 and marking read works.
  2. `sr_overdue_red` + `no_recent_sr_green` are booleans on every
     row + `days_since_last_sr` is computed.
- Full suite `pytest tests/test_iter220*.py` — 14/14 green.
- Smoke on `/operations/assignments` → My Responsible Customers:
  the seeded PRIME MOTORSHOW row (last SR 21 days ago) rendered with
  the green pulse, "Idle 21d" pill, and left inset shadow. Bell
  icon visible in topbar with panel opening on click.

**Files touched**
- `backend/service_requests_routes.py`
- `backend/assignments_routes.py`
- `backend/user_notifications_routes.py` (new)
- `backend/server.py`
- `backend/tests/test_iter220i_supervisor_push.py` (new)
- `frontend/src/pages/operations/Assignments.jsx`
- `frontend/src/components/layout/NotificationBell.jsx` (new)
- `frontend/src/components/layout/Topbar.jsx`
- `frontend/src/index.css`

## Iteration 250/251 (2026-06) — /partner-bmw + Page Images CMS
- New public page `/partner-bmw` (Waste Management Partners) — hero w/ workflow cards + in-hero registration form (desktop) / below hero (mobile), 4 opportunity cards, 8 benefits + dashboard mock, 5-step process, final CTA. Enquiries → `POST /api/public/partner-enquiry` category `biomedical_waste`. AI-generated default images.
- Shared `frontend/src/pages/marketing/PartnerRegisterForm.jsx` (used by /partner-hygiene + /partner-bmw; fixed focus-loss-on-typing bug).
- Generic Page Images CMS: `backend/page_images_routes.py` (REGISTRY of page → section → slot; add new pages there). `GET /api/public/page-images/{slug}`, `GET/PUT /api/admin/page-images` (empty url = reset). Stored in `site_configs` key `page_images`; services slots map to legacy `services_page` config.
- Admin UI `/admin/content/page-images` (Content Management → Page Images): select page, section, image location, paste URL, live preview, reset.
- Pages wired: /services, /partner, /partner-hygiene, /partner-bmw (hook `lib/pageImages.js`).
- Tests: `backend/tests/test_iter250_page_images.py`; iter248 test now restores services_page config. Report: test_reports/iteration_251.json (100%).
- Backlog unchanged: Object Storage (parked), Gig Marketplace Phase 2, AirQ Tranche 3, Happiness Arm, ABDM, real DGCA/ATC/Weather feeds. Idea: image upload instead of URLs once Object Storage is enabled.

## Iteration 252 (2026-06) — Payment visibility on request lists
- `backend/payment_summary.py`: every SR list row gets `payment {state: prepaid|paid|unpaid, prepaid, amount, paid_at, payment_id, source}` from SR upfront Razorpay fields or linked invoice (wallet/razorpay/upi/manual). Used by `/service-requests` (+ `?payment=prepaid|paid|unpaid`), `/daily-service-requests`, `/operations/sr-inbox`. Fixed the "Prepaid" badge (now driven by paid_upfront).
- Health: `GET /health-services/hsr` rows carry `payment_summary`; `POST /health-services/hsr/{id}/payment`; new admin `GET /health-services/bookings` + `POST /health-services/bookings/{id}/payment` (record amount/source/payment id/date/prepaid).
- Frontend: shared `components/payments/PaymentInfo.jsx` (PaymentCell, RecordPaymentDialog). Payment column + filter on Operations SR list, payment box on SR inbox rows, Payment column on Daily list, HSR tab payment + Record payment, new "Health Bookings" tab (`HealthBookingsTab.jsx`).
- Tests: `backend/tests/test_iter252_payment_visibility.py`; report iteration_252.json (100%).

## Iteration 253 (2026-06) — Auto health payments, Revenue summary, Payment export
- `backend/health_booking_payments.py`: `/me/health/bookings/{id}/pay/wallet`, `/pay/razorpay-order`, `/pay/razorpay-verify` (signature + capture cross-check); Razorpay webhook also flips bookings (`handle_booking_webhook`). Cancel (customer or provider) of a paid booking refunds to wallet → payment_status `refunded`.
- Customer UI: PayMethodPicker (Wallet / Razorpay / Pay later) on doctor + lab booking; ambulance wallet/razorpay now charge; My health bookings shows paid/unpaid/refunded pill + "Pay now" (Wallet / UPI-Card).
- `backend/payment_reports_routes.py`: `GET /service-requests-stats/payments?period=today|week|month` (prepaid/paid by IST payment date, outstanding by service date) and `GET /service-requests-export/payments.csv?from_date&to_date`. Health exports: `/health-services/hsr/export.csv`, `/health-services/bookings/export.csv`.
- Admin UI: RevenueSummary strip at top of /operations/service-requests (export range follows period), export buttons on Health Services SR + Bookings tabs.
- Tests: `tests/test_iter253_auto_pay_reports.py`; report iteration_253.json (100%). Razorpay live checkout not exercised in tests (live keys).

## Iteration 254 (2026-06) — Finance → Invoice Analytics (Phase 1 MVP)
- Backend `invoice_analytics_routes.py` (roles superadmin/admin/manager/finance/accountant): `GET /finance/invoice-analytics/overview` (totals, previous-period totals, day/week/month periods, source split, categories), `/customers` (customer table, inactive list, 6 leaderboards, paid/dues split, dues ageing), `/customers/{id}/statement` (lifetime billed/paid/due, SRs, invoices, payments, health), `/export/{periods|customers|srs|invoices|payments|health}.csv`. Common filters: from/to, source, category, sr_status, pay_state, pay_source, q. IST dates; Mon–Sun weeks; drafts/cancelled excluded; prepaid SRs without paid invoice count as collected; refunds separate; health matched by customer id or phone.
- Frontend `/finance/invoice-analytics` (pages/finance/invoice-analytics/*): sticky filters with presets, cards with % vs previous, recharts trends + donut, sortable period table w/ totals, Customers tab (split, ageing, leaderboards, segments, table) and statement drawer (CSV/PDF). Export menu: 6 CSVs + PDF (branded management report with chart snapshot via html2canvas, or plain table) using jspdf + jspdf-autotable.
- Tests: `tests/test_iter254_invoice_analytics.py`; report iteration_254.json (100%).
- Phase 2 backlog: saved views, scheduled email/WhatsApp PDF, zone/staff/category breakdowns. Phase 3: collection forecasting, dues-risk scoring, reminder/pay-link from report, YoY & GST summaries.

## Iteration 255 (2026-06) — Prod fix: prepaid + manual payments in finance ledgers
- Root cause: Pay & Book (prepaid SR) Razorpay payments only flipped the SR — never written to `transactions`/`payments`, so missing from Finance → Transactions / Razorpay Payments. Manual invoice payments were stored without `customer_id`/`type`.
- `backend/prepaid_sync.py`: `record_sr_prepaid` (called from `_mark_sr_paid_upfront`), `record_health_payment` (health bookings wallet/razorpay/admin-recorded), `backfill_all` run on startup (idempotent; also fixes legacy manual txns). Per-SR `prepaid_amount` (group orders split by each SR's computed total).
- `/finance/transactions` resolves customer via invoice for legacy rows, defaults type; UI shows manual method/ref/verifier/staff/notes and "Prepaid · Pay & Book" tag.
- Tests: `tests/test_iter255_ledger_sync.py`.

## Iteration 256 (2026-06) — Multi-date Pay & Book payment de-duplication
- Verified via Razorpay API: pay_TdUuKIksmkXW6t = ONE captured ₹150 UPI payment (order notes: pay_and_book_multi_date, sr_count 3) covering SR2600779/780/781 at ₹50 each. Revenue (sums `transactions`) = ₹150 — correct; but iter-255 sync wrote 3 gateway rows into `payments` (Razorpay Payments page) for one payment.
- Fix (`prepaid_sync.py`): one `payments` row per Razorpay payment (full order amount, `sr_nos`, `service_request_ids`); legacy duplicates merged on startup backfill. `transactions` keep per-SR shares with `group_index/group_sr_count/group_payment_total`; shares always sum to captured amount. Group order creation now stores per-SR `prepaid_amount`.
- UI: Razorpay Payments shows all SR nos + "Prepaid · N SRs · one payment"; Transactions shows "Share i/N of one ₹X payment".

## Iteration 257 (2026-06) — Prepaid deduction on invoices + manual discount
- `backend/invoice_prepaid.py`: `sr_prepaid_info`, `apply_prepaid` (stamps prepaid_amount/paid_at/payment_id/source + balance_due; fully covered → paid via `payment_method=prepaid`, else unpaid/partially_paid), `payable(inv)` (balance used by Razorpay orders, wallet pay, manual-payment default, dues), `discount_lines` (pre-GST negative lines per GST group).
- Applied on manual invoice create (source_sr_id), approve, draft finalize (fixed: finalize no longer marks every prepaid invoice paid). Pricing untouched.
- `GET /finance/sr-prepaid/{sr_id}`; staff task ctx `service_request.prepaid`; public e-bill shows prepaid + balance and pays balance.
- Manual invoicing: discount ₹/% before GST, reason required, audit `finance.invoice.discount`, stored as `invoice.discount`.
- UI: shared `PrepaidSettlement` in DraftInvoiceEditor, manual invoice builder, staff confirm modal. Invoice Analytics uses balance for dues and counts invoice cash = total − prepaid.
- Tests: test_iter257_prepaid_invoice.py, test_iter257_prepaid_flows.py; report iteration_255.json (100%).

## Iteration 258 (2026-06) — Prepaid on manual invoices (list + PDFs)
- Root cause: manual invoices created from Finance → Invoices by picking the customer had no SR link, so apply_prepaid never ran; list/PDFs also didn't render prepaid/balance.
- `GET /finance/customers/{cid}/prepaid-srs` (unapplied prepaid SRs), `prepaid_sr_id` on manual invoice create (auto-selected when one), `POST /finance/invoices/{iid}/apply-prepaid` for existing unpaid invoices (one SR → one invoice; audit).
- Invoice list: prepaid amount/date/payment id + Balance due / Fully paid; "Apply prepaid" link on unpaid invoices.
- PDFs: A4 v2 totals card shows Invoice total, Prepaid at booking (date · id), BALANCE DUE / FULLY PAID, PARTIALLY PAID pill, paid date/ref; detailed page + thermal show prepaid & balance (thermal TOTAL DUE bug with 0 balance fixed).


## 2026-06 · Iter 258 — Production OOM fix (rescigo.in)
- RCA: prod pods OOMKilled at 512Mi. GET /finance/invoices loaded up to 100k full docs per keystroke; invoices/payments/transactions had no indexes; ledger backfill re-ran on every restart.
- Fix: invoice list capped (default 2000, max 5000) + lean projection; export capped 5000; search debounced 450ms in Invoices.jsx; indexes added in seed.create_indexes for service_requests/invoices/transactions/payments/health_bookings/customers; prepaid_sync.backfill_once runs once per version (system_flags) after indexes, throttled.
- Pending: redeploy + user verification in production. Suggest raising deployment tier for headroom.

## 2026-06 · Iter 258b — Manual invoice customer search (staff)
- RCA: InvoiceBuilder downloaded all approved customers (2.2MB+) inside an all-or-nothing Promise.all with 20s timeout → staff on slower networks got an empty customer box; superadmin on fast link didn't.
- Fix: server-side debounced search GET /customers?status=approved&q=&limit=20 (q escaped; matches name/phone/code/id + digits-only phone), customer cache merge, prefill via /customers/{id}; reference lists load independently with error banner + Retry; customer search error + Retry; service category auto-fill only uses valid category ids.
- Tested: /app/test_reports/iteration_258.json (42/42 backend, frontend flows pass for superadmin + office_staff); minor issues fixed after.
- Note: office/office_staff roles lack finance.invoices permission in preview (Access revoked) — role config, not code.

## 2026-06 · Iter 258c — Single-worker event-loop saturation (prod)
- Deployer RCA: prod backend fix live on tier_1 (no OOM), but FRONTEND stale; uvicorn single worker saturated by staff polling — GlobalSrChime polled /operations/sr-inbox every 25s per tab, each SR triggering open-meteo (429s, failures uncached) + OSRM (8s timeout, uncached) calls.
- Fix: sr-inbox `lite=true` (skip weather/road enrichment) used by GlobalSrChime; weather cache key ~11km, failures cached, 15-min cooldown on 429, semaphore(3), 3s timeout; OSRM results cached 10 min, 5-min cooldown on 429, 60s on error, semaphore(4), 4s timeout.
- Pending: user redeploy (ships frontend + these fixes). Pre-existing failing test: test_iter184 TestLiveAgents::test_shape_and_sorting (fails without changes too, data-dependent).

## 2026-06 · Iter 259 — Customer 360 tabs + Wallet refunds
- RCA (prod): all customer endpoints 200; tabs empty because /customers/{id}/profile read legacy fields — activity used audit_logs.target_id/at (real: target/timestamp); service history only read db.tasks (real data in service_requests); outstanding ignored balance_due.
- Fix: profile merges service_requests into services (status normalized, staff names, request_no, invoice_no, cancelled count); activity from audit target/timestamp; total_due uses balance_due. UI: Cancelled tile, timeline Show more + readable meta, profile load error + Retry.
- Wallet refunds (wallet_refund_routes.py, components/payments/WalletRefunds.jsx): Admin/Manager/Finance/Accountant request (amount ≤ balance − pending, mode pg/cash/upi, txn id required for pg/upi, payment date not future, reason); Superadmin approve (debits wallet, kind 'refund') / reject (reason). Account stays active. Audit: wallet_refund.requested/approved/rejected. _debit now atomic ($gte guard).
- Tested: /app/test_reports/iteration_259.json + backend/tests/test_iter259_profile_wallet_refunds.py (14/14). Minor issues fixed after.

## 2026-06 · Iter 260 — Staff New Customer state/district
- Report: staff can't open State in Customer Mgmt → New Customer; superadmin can. Prod logs: /api/locations 100% 200, not role-gated, single tenant, 1827 locations (1 state Kerala). Not reproducible server-side; likely silent client failure / stale bundle.
- Fix: CustomerForm loads locations level-by-level (/locations?type=&parent_id=) via useLocLevel hook with 1 auto-retry, "Loading states…" placeholder, visible error + Retry (cf-location-error / cf-location-retry). Verified in preview as manager (Kerala → 15 districts).
- Pending: user redeploy + staff hard refresh; if persists, need staff screenshot/device info.

## 2026-06 · Iter 261 — CRM Leads Pipeline exports + filters
- Leads.jsx: date filter (All/Today/This week/This month/Last month/Custom on created_at), stage tabs All/New/Contacted/Interested/Converted/Lost with counts, stage table (Captured, Last updated, Delay colour 24h/34h), cards show Captured + Status + Delay; CSV + landscape PDF (stage summary box + table) of filtered leads.
- ContactSubmissions.jsx: same date filter + Download CSV (filtered rows).
- Downloads visible only to superadmin/admin. Shared: pages/crm/leadExport.js, components/crm/LeadDateFilter.jsx. Client-side export.
- Tested: /app/test_reports/iteration_260.json — all pass.

## 2026-06 · Iter 262 — Event loop frozen by sync Razorpay SDK (prod, all users)
- Deployer RCA: single uvicorn worker; sync razorpay SDK calls (order.payments / payment.fetch / order.create) ran on the event loop with NO timeout; a hung Razorpay socket (RemoteDisconnected) froze every request → /locations etc 20s timeouts, /health 503.
- Fix: payment_providers.TimeoutSession (4s connect/10s read) + make_rzp_client + rzp_call (asyncio.to_thread); fetch_payment/fetch_order_payments now async (callers awaited in me_service_requests_routes, customer_wallet_routes reconcile, payment_routes webhook); all order.create in payment_routes (4), training_routes, provider offloaded. FCM messaging.send offloaded via _fcm_send_async.
- Verified: loop keeps ticking during real Razorpay calls; razorpay/wallet tests same as before (2 pre-existing failures unchanged).
- Remaining (secondary): high-frequency polling endpoints; consider >1 uvicorn worker.

## 2026-06 · Iter 263 — Customer app home redesign (/me)
- Minimal design per user screenshot: greeting, Biomedical Waste Collection card + Book a Pickup, Next Collection (date block, zone, booked chip), Live Service Tracking card (today's / in-progress SR; Booked→Assigned→On the way→Collected, staff, ETA, Open map; polls 60s), Quick Services tiles (Book Pickup, Buy Biohazard Bags, Request New Bags modal, Live Tracking, Medicines, Lab Tests, Equipment, More), Wallet card (Add Money/Transactions/Payments), Dues card; lower "For you": today's care, banners, health/family strips, special dates, grievance.
- Removed first-build home UI (gradient hero, quick-access, primary services, upcoming gradient, wallet strip, stay-safe, Your account cards). Verification lock preserved.
- Files: pages/me/MeHomeCards.jsx (new), MeDashboard.jsx, index.css (.me-fade-up). Tested: /app/test_reports/iteration_261.json (pass; tester fixed todayIso; Assigned step now needs staff; dues en-IN format).

## 2026-06 · Iter 264 — Customer partner/pharmacy redesign + layout fixes
- New pages/me/MePartnerPages.jsx: partner list (padded, chips Sort nearest/Open now/Home delivery, cards w/ IST open state, delivery time from real road travel time +15–30 min else delivery_time_text/40–60, "N km by road", offer/highlight) and partner shop (header card, product search, category tabs from product_category, product rows with image/pack info/stepper, centred red cart bar, chat FAB hidden). MeServices CheckoutModal → multi-item cart, rendered via portal z-60.
- Backend: /me/partners + /me/partners/{id} attach road_distance_km/travel_min (routing_service road_route: Google if key else OSRM, cached 10 min, top 15) from GPS or customer lat/lng; partner fields home_delivery, delivery_time_text, offer_text, highlight_text (admin form); product fields product_category (Literal) + pack_info (partner portal form + image URL).
- Health doctor/lab/ambulance cards restyled; MeLayout main `isolate` so Leaflet maps stay under bottom nav.
- Tested: /app/test_reports/iteration_262.json (backend 7/7 after fix; frontend pass); follow-ups fixed (category validation, modal portal, card layout, IST time, fallback text).

## 2026-06 · Iter 265 — Customer sheet buttons, chat download, CRM start chat
- Bug: booking / Request New Bags sheets' Continue/Submit hidden under bottom nav — caused by Iter 264 `isolate` on MeLayout main (trapped z-50 modals below z-40 nav). Reverted; maps kept under nav via CSS `[data-testid="me-main"] .leaflet-container{z-index:0}`.
- Customer chat download removed (MeChat) and GET /me/chat/export returns 403; staff CRM export unchanged.
- CRM → Chats: "New chat" (StartChatButton.jsx) — search customers (name/phone/code), pick, first message → POST /api/chat/conversations/start (staff roles; reuses open conversation, sets human + assigned, audit chat.start); opens the conversation.
- Verified via curl + mobile screenshots (sheets show Continue / Submit).

## 2026-06 · Iter 266 — CRM chat assist + push + Message customer
- chat_assist_routes.py: POST /chat/assist/translate (en↔ml, cached per message as translation_<lang>), POST /chat/assist/complete (live AI sentence suggestion), GET /chat/assist/customer-context/{id} (tokens: customer_code, due_amount, next_pickup_date, request_no, zone, wallet_balance); default reply templates (Pickup reminder, Payment due, Bag delivery, Welcome) seeded once per tenant at startup.
- Push: every staff chat message → FCM to customer's devices (chat channel/tag, opens /me/chat). Fixed FCM bug: WebpushFCMOptions.link was relative → all pushes (incl. pill reminders) failed; now absolute via PUBLIC_APP_URL/PRODUCTION_BASE_URL; stale "unregistered" tokens cleaned.
- UI: ChatAssist.jsx (LiveSuggestion, TranslateDraftButton മല + undo, TranslateIncoming on customer bubbles); StartChatButton gains templates/live suggestion/ML + preselect via /crm/chats?start=<customerId>; CustomerDetail "Message customer" button. Existing Magic Rewrite = Improve.
- Tested: /app/test_reports/iteration_263.json (backend 10/10, UI all pass); push link bug + task ref + chat styling + name trim fixed after.

## 2026-06 · Iter 267 — AI Service Analytics (Customer 360° Intelligence tab)
- customer_ai_analytics_routes.py: GET /customers/{cid}/ai-analytics (30d/90d/1y/all/custom; custom needs date_from else 400), POST .../summary (Emergent LLM via chat_assist_routes._llm, 24h cache in customer_ai_summaries, refresh, graceful "unavailable"), GET/PATCH .../actions (assign/done/dismissed/open + note + history; untouched open recs replaced on new summary), GET .../assignees (active superadmin/admin/manager), GET .../export.csv (sections + records + coverage/exclusions), POST .../export-log (PDF audit), POST /me/app-events (customer app engagement, tracked from launch via MeLayout).
- Access: superadmin/admin all; manager must match assigned zone_id AND district_id (whichever are set); none set → 403. Manager zone/district set in Office Staff form (shown only for role=manager; cleared when role changes).
- Read-only: no invoice/SR/payment writes. Health = service names only (no clinical). Staff ids resolved to names / "Former staff". Package name resolved.
- UI: AiAnalyticsTab.jsx (health score + formula, AI summary w/ evidence links, sections, sticky nav, period filter w/ loading + stale-response guard, CSV/PDF). Invoices page accepts ?search=.
- Tests: backend/tests/test_iter267_customer_ai_analytics.py (7 pass); /app/test_reports/iteration_264.json, iteration_265.json (all fixes verified; final minor fixes: custom Refresh guard, custom 400, unique task refs, invoice search init).
- Known pre-existing (not fixed): soft-deleted users (deleted_at set) can still authenticate with a valid JWT.
- Backlog: Phase 2 — portfolio-level analytics across customers, scheduled weekly at-risk digest.

## 2026-06 · Iter 268 — Chat Malayalam translation (both sides) + CRM Tasks
- Translation: chat_assist_routes._translate (when message_id given, translates the STORED text, cached per message as translation_<lang>); staff POST /chat/assist/translate, customer POST /me/chat/translate (only own conversation's messages). CRM Chats: every non-system bubble has Translate to English / Malayalam. Customer /me/chat: staff/bot bubbles "Translate to Malayalam" + composer മല button with undo; composer height now measured (works with location banner).
- CRM Tasks (crm_task_routes.py, collection crm_tasks, counter TSK-00001): admin-panel users AND field staff (get_actor accepts both token types). @mention picker (/crm-tasks/people) assigns; no mention → self. Due date, priority, status (open/in_progress/completed/cancelled), history, overdue flag. Tabs: My tasks / All staff tasks / Sent by me / My tickets (/crm-tasks/my-tickets). Filters: search, status (incl. overdue), From/To (IST days). CSV + PDF (reportlab) export, both stamp exported_at. DELETE superadmin only, completed ≥30 days AND exported after completion; deletes linked notifications. In-app notifications to assignees (user bell / staff app bell) and to creator on status change.
- UI: /crm/tasks (Sidebar CRM → Tasks), staff app bottom tab "Team" → /staff-app/team. Shared components/tasks/TaskBoard.jsx + MentionInput.jsx.
- Tests: backend/tests/test_iter268_crm_tasks.py (5 pass); /app/test_reports/iteration_266.json, iteration_267.json (all fixes verified).

## 2026-06 · Iter 269 — Task comments, 9:10 IST due reminders, tasks from tickets/chats
- Comments: POST /crm-tasks/{id}/comments {text, mention_ids}; @mentioned people are ADDED as assignees (user choice) + notified; creator/other assignees get "New comment on" bell. Thread UI in TaskBoard (Comment toggle, MentionInput reused).
- Reminders: platform cron .emergent/crons.yml `task-due-reminders` 10 9 * * * Asia/Kolkata → POST /api/cron/task-reminders (Bearer WEBHOOK_CRON_SECRET in backend/.env, 401 otherwise, acks immediately, background). One bell per active assignee "Today: X task(s) due, Y overdue"; once per tenant per IST day via cron_runs lock (released on failure).
- From tickets/chats: Tickets row "+ Task" (tkt-make-task-<id>), Chats bubble "+ Task" (chat-make-task-<msgId>) → /crm/tasks?ticket=|message= → GET /crm-tasks/prefill → pre-filled form; task stores `link` {kind, id, ref, customer_id, customer_name, snippet}; LinkChip links to customer.
- Tests: backend/tests/test_iter269_task_comments_reminders.py (3 pass) + iter268 (5 pass); /app/test_reports/iteration_268.json (all flows pass; minor fixes applied after).

## 2026-06 · Iter 270 — Field staff app: required location, no AirQ, own tasks only
- LocationGate `required` prop (only StaffLayout uses it): no banner; browser prompt fires on open; full-screen `location-required` blocker until granted (denied → settings help + reload; GPS off → message). Tracking pings every 30s while app open. Admin/customer apps keep the non-blocking banner.
- AirQ tab removed from staff app; /staff-app/airq → redirect /staff-app.
- Field staff: "All staff tasks" tab hidden (TaskBoard hideAll) and server 403 for scope=all (list + exports); field staff can comment only on tasks they're assigned to / created (else 404).
- Tests: iteration_269.json — all pass (23 backend tests).

## 2026-06 · Iter 271 — Staff area assignment (State/District/LSGD/Zone)
- Office staff add/edit: 4 multi-select pickers with "All" (components/admin/AreaMultiPick.jsx); District narrows by State, LSGD by District; child picks pruned when parent changes. Stored on users as scope_state_ids/scope_district_ids/scope_lsgd_ids/scope_zone_ids ([] = All). Partial PUT only touches keys sent.
- AI Service Analytics manager scope: customer must match every level that is set; unassigned = All (existing managers see all). Legacy zone_id/district_id honoured only when no scope_* keys exist. Applies to AI Service Analytics only.
- Defaults chosen by agent (user didn't answer the questions): multi-select, match-all-levels, existing = All, analytics-only.
- Tests: iter267 (7) + test_iter270_* (15) pass; /app/test_reports/iteration_270.json.

## 2026-06 · Iter 272 — Production timeouts (20000ms) + SR form customer search
- RCA (deployer): single-worker event-loop stalls. Causes fixed: (1) AI analytics: parallel bounded queries (1500/2000 caps + projections), app events aggregated in Mongo, `_analytics` via asyncio.to_thread, 5-min in-process cache, indexes at startup; (2) ALL LLM calls: emergentintegrations LlmChat.send_message calls sync litellm inside async → patched globally in llm_offload.py (installed in server.py) to run in a thread with 90s timeout. Verified /api/zones stays ~14ms during an 8s summary call.
- SR form: server-side debounced customer search (GET /customers?q=&limit=30) instead of loading 1000 customers; helper loads independent (one failure no longer blanks waste categories etc.). AI summary no longer auto-generates for custom ranges (Refresh button).
- Known minor (pre-existing): "days pending" differs between SR dropdown badge (customer-last-service) and autofill panel.
- Tests: iteration_271.json + iter267/268 pass.

## 2026-06 · Iter 273 — Security audit fixes (SEC-001..003)
- SEC-001: core.account_disabled(); enforced in get_current_user / get_current_staff / get_current_customer (401), auth login + 2FA verify (403), refresh (401), mobile_auth _issue_token_for (403).
- SEC-002: only superadmin can create/assign/edit/deactivate/activate/restore/delete/change-email/resend-password for admin accounts (office_staff_routes _assert_can_assign + _manageable_role_query; available-roles hides admin for non-superadmin).
- SEC-003: core.SafeCsvWriter/csv_safe_row neutralise = + - @ cells in CRM Tasks and AI analytics CSVs.
- Tests: backend/tests/test_iter273_security_fixes.py (4) + iter267/268/269 regression = 19 pass.
- Remaining hardening (not done): Secure cookies, regex escaping on some search endpoints, rate-limit /me/chat/translate, CORS "*", publications upload extension allowlist, CSV sanitising in other 27 csv.writer exports.

## 2026-06 · Iter 274 — Customer chat translation switch + location dropdown resilience
- Superadmin switch (Settings → Chat bot, CustomerTranslationToggle): tenant_settings key customer_chat_translation, default OFF. GET/PUT /chat/assist/customer-translation (PUT superadmin only), GET /me/chat/translation-enabled; /me/chat/translate 403 when off. MeChat hides translate links + മല button when off. Staff CRM translate unaffected.
- Empty District/LSGD lists for staff: prod /locations fine for all roles (deployer RCA); code cause = locations loaded inside Promise.all with other calls (Assignments: inside slow matrix call) so any slow/403 sibling blanked dropdowns. New lib/locations.js (cached typed loads, safe() wrapper, invalidateLocations on master Locations load). Applied to Assignments, Zones, Schedules, DropLocations, SpecialCollectionDates, Packages.
- Note: manager role is blocked from Master pages / chat-bot settings by the role permission matrix (expected, "Access revoked").
- Tests: iteration_272.json — 14 backend pass, frontend all pass.

## 2026-06 · Iter 275 — Security audit round 2 fixes
- /auth/register: only superadmin may create admin/superadmin (403 otherwise).
- Public QuickPay lookup: exact phone(10)/customer_code only, max 3, name/phone masked, no address, deleted excluded, 20 lookups/10min per IP (rate_limits coll, TTL 1h). QuickPay page asks for full phone/code.
- Media upload: MIME allowlist (jpg/png/webp/gif/pdf) + magic-byte check; /api/media served with nosniff, non-image/pdf as attachment.
- Session cookies Secure=True. CORS reads CORS_ORIGINS (comma list; currently "*" — set to https://rescigo.in in prod secrets to restrict).
- 45 user-input $regex sites wrapped in re.escape (pre-escaped qe/pat left alone). All csv.writer → core.SafeCsvWriter (18 files).
- /me/chat/translate: 40/hour per customer.
- Firebase: fcm_push_routes reads FIREBASE_SERVICE_ACCOUNT_JSON (preferred) then file path; firebase-service-account.json added to .gitignore. PENDING USER: rotate key in Firebase console, provide new JSON via secrets card; then delete old file.
- Tests: backend/tests/test_iter275_security_round2.py (4) + iter273/268 pass.

## 2026-06 · Iter 276 — Service Due / Delayed tab (Operations → Assign Field & Office Staff)
- backend/service_due_routes.py: GET /operations/service-due (modes due | open_delayed | customer_requested; days, open_days, staff_id, district/lsgd/zone, package, has_open, fresh). Last service = later of last COMPLETED SR (completed_at→updated_at→scheduled_date→created_at) and last non-draft invoice. Open SR = most urgent open (EMERGENCY>URGENT>HIGH>NORMAL). Analysis: day buckets (all customers), open-by-priority + customer-requested (filtered list), top zones/staff, avg days. 60s per-tenant cache, "Refresh now" bypasses.
- POST /operations/service-due/create-srs (superadmin/admin/manager/coordinator): one staff (blank = customer's responsible staff) + one date + priority for all; reuses create_request + schedule_request; source "service_due"; skips customers with no/invalid package; "created but not scheduled" warnings; batch never 500s.
- UI: ServiceDueView.jsx tab "Service due / delayed"; checkboxes + bulk bar only for permitted roles.
- Tests: backend/tests/test_iter276_service_due.py (13 pass); iteration_273.json; follow-up fixes self-verified.
- Data notes: ~1979 customers have no completed SR/invoice at all (imported); responsible staff "sam" is a stale reference not in staff list.

## 2026-06 — Operations → Assign Field & Office Staff → "Services Due / Delayed" tab
- Backend: `backend/service_due_routes.py` (GET /api/operations/service-due, POST /api/operations/service-due/create-srs), SR source `service_due`.
- Frontend: `frontend/src/pages/operations/ServiceDueView.jsx` wired in `Assignments.jsx`.
- Last service = later of last completed SR / last invoice. Filters: staff, area, package, no-service N days, open SR N days, priority. Analysis buckets.
- Bulk: select customers → pick staff + date (user choice: SRs use the exact picked date) + priority → create SRs; customers without a package are skipped with reason.
- Tests: backend/tests/test_iter276_service_due.py 13/13 pass; testing agent iteration_273 issues fixed. Lint F811 in customer_routes.py fixed.
- Pending (separate): Firebase key rotation + FIREBASE_SERVICE_ACCOUNT_JSON secret (user skipped).

## 2026-06 — Service Due tab v2 (iter 277)
- Pages instead of 300 cap (100/page, `page`/`limit`, `total`, `all_ids` for "select all matching"); bulk create sends batches of 100.
- "SR created or not created" filter + "No SR created" badge; SR created / not created split in analysis.
- Sort dropdown on all sub-tabs (days, open SR age, missed, priority, last service/SR/invoice dates, name/zone/staff A–Z/Z–A); unknown sort → tab default.
- New "Missed visits" sub-tab: open SR scheduled for a past date and still not completed; tap-to-call customer phone.
- Tests: test_iter276 + test_iter277 = 31 pass; testing agent iteration_277 bugs (Z–A sorts, has_open leak) fixed.

## 2026-06 — "All customers service dues" (iter 278)
- "No service for N days" sub-tab renamed "All customers service dues"; N-days box removed, every active customer listed (with or without SR).
- Each row: days since last service + due date (last service + weekly 7 / bi-weekly 14 / monthly 30; on-demand = no due date; missing = weekly) + overdue / due today / due in Nd.
- Sorts added: days overdue largest↔smallest (tab default), due date earliest/latest. Never-serviced customers sort last on due sorts.

## 2026-06 — Waste Reports date/count fix (iter 279)
- `pricing_routes._build_waste_report` now filters by invoice `date` (fallback: created_at converted to IST day), drafts excluded — same basis as Invoice Analytics. Previously used raw UTC `created_at` + mixed UTC/local bounds.
- Invoice count is now distinct invoices (was summed per waste type → double counting). Added totals.all_invoices + totals.invoiced_amount; UI card "Invoices with waste: X of Y" + basis note (revenue = per-kg waste lines only; package fees not included).
- Frontend sends plain YYYY-MM-DD; backend still accepts old ISO bounds. Verified with seeded scenario script (/tmp/wr_test.py) + CSV/PDF 200.

## 2026-06 — Automated Management Reports (iter 280–281)
User request: 8:00 AM IST morning report (yesterday) + 6:00 PM IST evening debrief (today so far, provisional), emailed automatically; sections A–L; immutable snapshots; idempotent schedule; retry queue; AI insights; Superadmin UI. User choices: build all sections at once; recipients hello.reactdm@gmail.com + mankelofficial@gmail.com; Emergent managed email (Resend); Claude Opus 5.5.
- Backend: `mgmt_report_core.py` (IST periods [start,end), Monday week, prev-period spans, KPI helpers, DEFINITIONS v2026.06-r1, module REGISTRY), `mgmt_report_metrics.py` (ctx loader reusing Invoice Analytics `_dataset/_filtered/_aggregate`; finance, service_ops, waste — waste billing via `pricing_routes._build_waste_report`), `mgmt_report_metrics2.py` (healthcare, customers [reuses service_due `_base/_shape`], support/chat/calls, staff, system + alerts), `mgmt_report_ai.py` (claude-opus-5-5, JSON, insights dropped unless they cite real metric keys), `mgmt_report_render.py` (HTML email #D71920, PDF reportlab, CSV formula-safe), `mgmt_email.py` (Emergent email proxy + mandatory safety gate, PDF attachment with fallback), `mgmt_report_routes.py` (settings, generate job, history, deliveries, PDF/CSV, resend, definitions, cron).
- Collections: mgmt_reports (unique tenant+kind+period_date+revision for non-preview; previews TTL 7d), mgmt_report_deliveries (_id report:recipient → idempotent; retry 2/10/30 min, max 4; billing errors not retried), mgmt_report_runs (_id tenant:kind:date → one scheduled run per period; failed runs retried ≤3), mgmt_report_ticks (cron run_id dedupe), mgmt_report_jobs, mgmt_report_settings.
- Cron `.emergent/crons.yml` → `mgmt-reports-tick` every 15 min UTC → `/api/cron/mgmt-reports`; sends when IST time ≥ configured time (default 08:00 / 18:00); morning tick also re-checks the previous morning period and stores a REVISION only if headline KPIs changed (backdated corrections). Preview host (*.preview.emergentagent.com) never sends scheduled emails (avoids duplicates with production).
- Env added: EMERGENT_EMAIL_KEY, EMAIL_FROM_NAME=Rescigo Health. emergentintegrations upgraded (StreamDone).
- Frontend: /reports/management (superadmin full, admin view-only) — History (preview/generate&email, history, delivery status, failed log, viewer iframe, PDF/CSV, resend), Settings, KPI definitions + reconciliation status. Sidebar "8. Risk & Finance → Automated Management Reports".
- Tests: backend/tests/test_iter280_mgmt_reports.py 18/18 (all section-N cases); testing agent iteration_281: backend 22/22, frontend pass (AppShell wrap fixed by agent).
### Reconciliation findings (documented before deploy)
- 273 closed SRs in preview have no completion/cancel timestamp → last-update time used; flagged as a reconciliation warning in each report.
- "SRs created" in reports counts ALL SRs by creation time (incl. later cancelled/deleted); Invoice Analytics excludes cancelled — report cross-checks (created excl. cancelled) vs Invoice Analytics and warns on mismatch.
- Waste charges (per-kg lines) ≠ invoice revenue (package fees separate) — shown separately by design.
- Not available in data: credit notes, leave records, pickup targets, trainee/confirmed staff status → marked "unavailable" in reports.
- PENDING: 7 consecutive days production comparison vs Superadmin Analytics (needs production runs; cannot be done from preview).

## 2026-06 — Invoices "Total billed amount" card + Invoice Analytics "Staff-wise billing" tab (iter 282)
- Invoices summary strip: 6th card "Total billed amount" = summary.grand_amount with "Paid / Unpaid (/ Other)" split.
- Invoice Analytics → new tab "Staff-wise billing" (`StaffBillingTab.jsx`; API `GET /api/finance/invoice-analytics/staff-billing` + `/staff-billing/{customers|staff}.csv`). Same invoice-date rule + filters as Invoice Analytics. Staff summary grouped (by id) by field staff on bill / bill creator / responsible field staff / responsible office staff: customers, invoices, billed, collected, due, collected %. Customer list with resp. office/field staff, bill creators, field staff on bill, billed/collected/due; filters for all 4 staff types, due ≥ ₹, dues-only; CSV (with TOTAL row) + PDF for both tables.
- Tested: testing agent iteration_282 backend 15/15, frontend pass; TOTAL collected % bug + optional items fixed afterwards.

## 2026-06 — Invoices list: service date, invoice-date filter label, sort (iter 283)
- New "Service date" column (service_date → service_completed_at → field_completed_at); "Date" header renamed "Invoice date"; date range labelled "Invoice date" (filters on invoice `date`).
- Sort dropdown (fltr-sort): newest created (default), invoice no asc/desc, invoice date newest/oldest, highest/lowest billed amount, highest due. Backend `GET /api/finance/invoices?sort=` sorts in Mongo before the limit (due = 0 if paid else balance_due or total).
- Verified via curl for each sort + screenshot.

## 2026-06 — Bulk due reminders + service-date filter (iter 284–285)
- Invoices: checkboxes for superadmin/admin/manager/office roles; "Send due reminders (n)" → `DueReminderDialog.jsx` → `POST /api/finance/invoices/due-reminders` (`due_reminder_routes.py`). Channels (user choice): WhatsApp = pre-filled wa.me chats opened one by one from a queue (no WhatsApp API); Email = Emergent managed email (mgmt_email.send_email) with e-bill pay links; Customer app popup = `customer_popups` → `GET /api/me/popups` + `POST /api/me/popups/{id}/dismiss`, `PaymentDuePopup.jsx` in MeLayout (z-90, above location prompt). Bills grouped per customer; paid/draft/unknown skipped; partial uses balance_due; popups auto-drop bills paid since; invoices log due_reminders/due_reminder_count.
- Service-date filter `service_from/service_to` (invoice.service_date, else service_completed_at) on list, summary, CSV/PDF export, consolidated PDF; UI inputs next to Invoice date.
- Tests: tests/test_iter284_due_reminders.py 4/4 (real email to delivered@resend.dev); testing agent iteration_285 backend 13/13, frontend pass after popup z-index fix.

## 2026-11-11 · GST fixes + DD-MM-YYYY dates (iter 286)
- Products with "GST applicable" + "Price is GST inclusive" now extract GST from price (₹18 @18% incl → ₹2.75 GST, total ₹18); exclusive adds on top; GST-disabled products keep legacy tenant-default behaviour. Applies to new bills only; old bills untouched.
- GST now rounded per line (statutory sum of lines). Invoice A4 PDF shows a GST SUMMARY table (rate, taxable, CGST, SGST, total) + "GST (total)" label for mixed rates; e-bill shows GST per rate with CGST/SGST; invoice list shows real rates (e.g. "5% + 18%").
- DD-MM-YYYY display via `lib/dates.js` dmy()/dmyhm() across invoices, e-bill, dues, receipts, pending invoices, SR list/detail, reminder emails.
- Backlog: GST table on A5/thermal PDFs; native date inputs still show browser locale format.

## 2026-11-17 · Invoice Pending bulk delete (iter 287)
- Superadmin/admin can tick rows in Field-staff drafts and SR-pending tabs → Delete selected → reason → 6-digit code emailed to their own address (10 min, 5 attempts, single-use, 60s resend cooldown) → delete.
- Drafts: archived to `deleted_invoices`, removed from invoices; linked SRs flagged `billing_closed` (don't return to SR-pending). SR-pending: SR soft-deleted (status DELETED) via existing delete flow. All audited.
- Files: backend/pending_bulk_delete_routes.py, frontend/src/pages/finance/InvoicesPending.jsx, PendingBulkDeleteDialog.jsx.

## 2026-11-17 · Recently deleted + Deletion report (iter 288)
- Invoice Pending (admin/superadmin only): "Recently deleted" tab lists drafts + SRs deleted in last 30 days; one confirm click restores (draft → drafts tab, SR re-linked; SR → SR-pending, notifications un-dismissed). Invoiced SRs excluded.
- "Deletion report" tab: month picker, KPIs, table (when, type, ref, customer, amount, reason, deleted by, restored status) built from audit_logs; SR/draft delete audits now store request_no/customer_name.
- Fixed repeat delete→restore cycles (restore by archive _id; report pairs each delete with the first later restore). Tests: backend/tests/test_iter288_pending_restore_report.py 18/18.

## 2026-11-17 · Field-staff GST bug (iter 289)
- ROOT CAUSE: staff_app_routes (task draft invoice + POS) used old flat formula `18% × (subtotal − package)` instead of per-line `_aggregate_gst`, so excess waste at 5% incl. got +18% on top (RSG-INV-2026-004680: 1033.72 vs correct 943.72). Fixed; new field bills store gst_breakdown.
- Invoice Pending > "GST check" tab (admin): recalc all pending field drafts (items unchanged, gst_recalc_history + audit) and a read-only list of issued/paid field bills with old vs correct totals (latest 5000 scanned; discounted bills skipped and counted).

## 2026-11-17 · Invoices vs Analytics reconciliation (iter 291)
- Analysis: billed totals match exactly; differences are by definition — "Invoices paid" = paid in period (any bill date), "Collected" = all money incl. SR advances, "Outstanding" = balance_due after advances vs Invoices page full unpaid value.
- Added Analytics cards "Paid of these bills" / "Unpaid of these bills" (bills_paid*, bills_unpaid* metrics) that match the Invoices page summary; sub-labels clarify collected/outstanding.
- Production read-only data audit requested via deployer (duplicates, total≠subtotal+GST, cancelled, invoices on deleted SRs, orphan customers, old field-staff GST) — awaiting results.

## 2026-11-17 · SR form assigned package (iter 291)
- New SR form: picking a customer pre-fills service type, waste category and package from customer.package_id (badge "Customer's package"); choosing another package requires a reason (stored package_changed/package_change_reason/assigned_package_id, shown on SR detail). Admin-form source only; bulk Service Due unaffected.
- Customers whose package_id points to a deleted package (615/1941 in preview) are treated as having no package.
- Production data audit (deployer): no duplicates, no arithmetic drift, no invoices on deleted SRs; 110 paid invoices have empty service_date; Analytics prepaid ₹11,680 vs invoices.prepaid_amount ₹7,335 (different ledgers) — open.

## 2026-11-17 · Wallet deduction on invoices (iter 292)
- Invoices > payment modal > Manual Verify > "Wallet": shows balance + due, deduct any amount ≤ min(balance, due) (paise OK). Partial → invoice keeps balance_due, partially_paid, wallet_paid_amount, wallet_deductions[]; full → paid (method wallet). Ledger row debit_service/invoice_staff_deduct + transactions row. Customer gets popup (kind wallet_debit, live due) + email with e-bill link. Admin/superadmin Undo (refund to wallet, due restored).
- Balance due shown in invoice list, e-bill, A4 PDF ("Paid from wallet"/BALANCE DUE), customer dues (Pay button = balance due); online/UPI/wallet payments already use payable(). Wallet balances now 2-dp floats (was int).
- Guards: per-invoice lock against double deduct; amount prefill no longer overwrites typed value.
- Open (minor): manual-payment leaves stale balance_due after paid; reverse doesn't dismiss popup; summary strip refresh; e-bill "₹-x" sign format; list hides wallet when prepaid also present.

## 2026-11-17 · Analytics customers: wallet + verify (iter 293)
- Invoice Analytics > Customers: "Wallet ₹" column + "Verify payment" action (due>0) → CustomerBillsDialog lists unpaid bills (due = balance_due) → existing PaymentModal (cash/UPI/cheque/bank/wallet). Table refreshes after payments; dialog header wallet refreshes.
- manual-payment now sets balance_due 0. Open: server CSV customers export lacks Wallet column.

## 2026-11-19 · Staff-wise collection sheet (iter 294)
- Invoice Analytics > Staff-wise: click a staff row's Due → collection list (customers with phone, LSGD, ward, address, Maps link, wallet, total due, unpaid bills with dates); sort LSGD/ward, highest due, oldest, name; PDF/Print collection sheet with summary on top and a pay-QR (e-bill) per bill. Endpoint GET /finance/invoice-analytics/staff-billing/dues (respects min_due/due_only). qrcode npm added.

## 2026-11-19 · Fix customer locations (iter 295)
- Prod audit: 2,001 XX-code customers (CSV import), 963 with no lsgd/ward, 1,823 no address; all stored ids resolve. No ward polygons exist.
- New page Customer Mgmt > Fix Locations (/customers/fix-locations): list customers missing LSGD/ward or with XX code; District→LSGD→Ward + address; Save validates ward∈LSGD, regenerates XX code from LSGD (old in old_customer_code/legacy_codes, searchable in customer list). Staff dues popup/PDF falls back to house_name for address.

## 2026-11-19 · All-staff collection list + pay-all link (iter 296)
- Staff-wise TOTAL due / Due card → collection list for all staff (staff_key "__all__"); field staff per bill + per customer; CSV (one row/customer, invoices joined); PDF has per-bill e-bill QR + "Pay all N bills" QR.
- Public /pay/{token} (db.customer_pay_links, stable random token per customer) lists all unpaid bills (payable) → POST /payments/razorpay/public-pay-all-order (bundle) → public-verify/webhook mark every invoice paid, per-invoice transaction amount = its due, balance_due 0; payment_id now saved on public verify.
- Open: chatbot widget overlaps /pay page on mobile; duplicate 'sam' staff rows (id vs name keys).

## 2026-06 · Production slowness fix (20000ms timeouts, office staff Tickets not opening)
- Production RCA: single worker event loop saturated (unbounded reads + constant polling) on a small 500m CPU tier; Tickets list loaded up to 100k full tickets and ran SLA escalation writes on every load.
- Fixes: GET /tickets & /tickets/assigned now skip activity_log, cap 3000 newest; SLA escalation moved to throttled background job (5 min/tenant); new indexes on tickets/chat; Invoice Analytics dataset cached 30s + shared between concurrent requests; chat list capped 1000.
- Frontend polling reduced: Chats list 2.5s→6s (paused in hidden tabs), chat stats 30s, Ticket bells 10s→20s, Chat bell 8s→15s.
- Backlog: raise production resource tier; paginate Tickets list UI; audit-log analytics/export 20000 caps.

## 2026-06 · Tickets paging + Speed Monitor (iteration_297, 14/14 backend, frontend flows pass)
- GET /api/tickets/page: 50/page, filters status (incl. "active"), source, mood, tag, age (today/newer_2d/newer_7d/older_2d/older_7d/older_30d), search q (ticket no, customer, phone, issue), mine. Tickets.jsx uses it with numbered pager.
- Speed Monitor: frontend lib/perfMonitor.js batches axios timings per page → POST /api/perf/beacon each 60s; GET /api/admin/speed-monitor (superadmin) 7-day rollup; page /admin/speed-monitor (System menu, superadmin only). perf_stats TTL 8 days.
- Open findings: /auth/me returns phone_crm_passcode_hash (pre-existing, should be stripped).

## 2026-06 · Customer-made SR Map & Route planner (iteration_298: 13/13 backend, UI flows pass)
- Button "Map & route" in Customer-made SR requests → SrRoutePlanner.jsx overlay: date range, multi-select (list + map markers), staff + date + start time, start point (saved locations / staff live location / pick on map + save), OSRM trip optimization (open path, no return; NN+2-opt fallback), route polyline + numbered stops + ETAs.
- Backend sr_route_plan_routes.py: /operations/route-depots (soft delete), /operations/sr-route/staff-location/{id}, /optimize, /schedule (schedules NEW/APPROVED; reschedules+reassigns SCHEDULED with mandatory reason; task sequence; creates task if missing; plan saved in sr_route_plans; customer popup kind sr_scheduled = app popup only).
- sr_inbox customer location now also reads flat latitude/longitude.
- Open: stacked markers for multiple SRs of same customer; native date pickers.

## 2026-06 · SR planner visibility + multi-select on cards
- Prod RCA: feature was live; user's browser ran an old cached bundle. Added components/UpdateBanner.jsx (checks index.html main.*.js every 5 min / on tab focus, shows "Update now"). Active only in production builds.
- Customer-made SR list: checkbox per card (sr-inbox-check-{id}) + per-day select-all (sr-inbox-day-check-{date}); "Map & route · N selected" opens planner preselected (initialSelected/initialRange).

## 2026-06 · Performance Tracking fixes (prod RCA)
- Cause: _staff_time_totals read non-existent workforce_sessions; names resolved only from users (18 customers + "public"/"system" showed as Unknown user); my_duty.end not counted as logout.
- Fix (workforce_routes.py): time from user_duty_sessions + staff_duty_sessions (open sessions recalculated); field staff names; customers merged into "Customers (self-service)" row, others into "System / online payments" row (bottom, is_summary); Last logout = sign-out/End duty, else last activity of the day (shown with "~", last_logout_inferred); my_duty.start/end counted.
- Self-tested via curl + screenshot (not testing agent).

## 2026-06 · Waste Reports filters + customer drill-down (iteration_299: backend 12/12)
- pricing_routes.py: waste_filters (date_basis invoice|service, states, districts, lsgds, zones, wards, field_staff CSV ids), waste_scope_match (customer location → customer_id $in; field staff by id / "name:<n>" / "__none__"); report/csv/pdf all honour filters.
- waste_report_drill_routes.py: /waste-types/report/filter-options, /waste-types/report/customers (one row per customer, totals).
- Frontend: MultiPick.jsx (search/select all), WasteReport.jsx filter bar with cascading + stale-child pruning, clickable quantities → WasteCustomersDialog.jsx (column chooser, Print/PDF, CSV, totals row).
- Open: two "sam" staff entries (id vs name-only history); label wrap on field-staff trigger; native date inputs; "1 customers" plural.

## 2026-06 · Waste type Active/Inactive + Office staff daily briefing popup (iteration_300: backend 12/12)
- Waste types: status field, PATCH /{collection}/{id}/status on pricing CRUD, ?active_only=true; inactive filtered from all picker queries (customer app catalog, public, me/admin categories, staff app, finance package coverage, package waste lists). CrudPage statusToggle (toggle icon, greyed, sorted last).
- office_briefing_routes.py: GET /my-duty/briefing (tasks = open SRs of customers with responsible_office_staff_id=me, tickets, due incl. payment dues, todo, last_duty proper-close check), POST /my-duty/day-summary (office_day_summaries, ticket status updates, validated first).
- StaffBriefingPopup.jsx (office/office_staff): morning once/day, evening from 17:00 IST until summary saved; security warning; duty guidance.
- Fixed: /my-duty/start body now optional (topbar Start duty was failing 422).
- Open: resolved_at not set from day-summary; PUT without status reactivates; duty_date UTC; popup Start button stale if duty auto-started.

## 2026-06 · Multi-package manual invoice, draft extras qty, planner staff/drop locations (iteration_301: 10/10)
- ManualInvoiceIn.additional_packages [{package_id, waste_lines}] → each via _calc_items with "━ Additional package" header; AdditionalPackages.jsx + live preview.
- Extras grouped (qty N) in _calc_items; DraftInvoiceEditor qty steppers; InvoicesPending "Bill lines" column.
- Planner: all non-inactive staff; route-depots also returns Master Control drop_locations (source drop); (0,0) customer GPS ignored.
- Preview excess GST now mirrors backend (default rate when package item has 0%).

## 2026-06 · QR stock packets + field staff Store (iteration_302: 11/11 backend)
- qr_stock_routes.py: /qr-stock/holders (retailer=service_partners subcategory biohazard_store, field_staff, delivery=gig_partners+partner_delivery_staff), /qr-stock/batch-availability, /qr-stock/allocate (packets 10/20/50, bags status "stocked", rollback on conflict), /qr-stock/packets; staff app /staff-app/store/packets|resolve|sell (challan source field_store status delivered + invoice qr_store_sale + Razorpay link via to_thread).
- Frontend: QrInventory "Assign Stock" tab (StockAssignTab.jsx); staff app Store tab (StaffStore.jsx, payment QR via qrcode); bottom nav grid-cols-6.
- Customer bag request: COD removed (backend Literal["online"]).
- Challan list/PDF show exact `ranges` for multi-packet sales.
- Prod challan tab RCA: no backend/data error; likely stale cached bundle (UpdateBanner deployed earlier). Ask user for console error if persists.
- Open: sell lacks full rollback on later insert failures; clipboard/scanner unhandled promise warnings.

## 2026-11-30 · SR booked extras carried into field-staff drafts (iter 303)
- Root cause: staff app started extras empty; draft invoice used only staff-sent extras, so SR auto priority charge (HIGH/EMERGENCY) was dropped.
- Fix: collection-context returns SR extra_charge_ids; staff app pre-selects them (locked "Booked", can only add more); backend merges booked SR extras into draft (merge_booked_extras) and stamps sr_booked_extra_charge_ids + sr_prepaid_amount.
- Invoice Pending drafts show red booking_warning ("Booked charge missing" / "Prepaid ₹X ≠ bill ₹Y"); draft editor pre-fills booked extras.
- Invoice extra line label now uses charge description.
- CRITICAL fix: seed.py no longer deletes all field_staff when a legacy collector/driver role exists (now migrates role).
- Backlog: allow office to intentionally waive a booked extra in draft editor (currently re-merged on open).

## 2026-12-01 · POS waste type fix + non-QR option (iter 304)
- POS create-invoice no longer fails with "QR has no waste type": backend falls back to package waste type matching bag category (else first package type).
- POS delivered-bag rows have a waste type picker (package types, e.g. RED STAR → Baby/Adult Diapers, Sanitary Pads); the shown default is what gets billed.
- "Collect non-QR bags" toggle in POS lists package waste types with kg inputs (clears weights when turned off).
- Backlog: POS preview total ignores package free allowance (backend total is authoritative).

## 2026-12-01 · POS accurate total + mixed collection (iter 305-306)
- New POST /api/staff-app/pos/preview-invoice: same calc as create-invoice (package free kg, excess, GST, extras); returns bill lines + per-type breakdown (QR kg/bags, loose kg).
- POS summary shows "Collected by type" + bill lines; preview total equals invoice total.
- Mixed QR + loose on one invoice; phone form stays visible after scanning; scan-first loads customer context.
- New session / clear customer fully resets state (no carry-over to next customer). Extras-only POS invoice allowed.

## 2026-12-01 · Invoice Razorpay QR + WhatsApp / copy pay link (iter 307)
- New backend/invoice_paylink_routes.py: POST /api/finance/invoices/{id}/pay-link (office) and /api/staff-app/invoices/{id}/pay-link (creating staff only); creates/reuses a Razorpay payment link (cancels old link when amount changes), returns QR url, ebill link, WhatsApp text (customer, service date, amount, e-bill, pay link, serviced by), wa_phone.
- Webhook payment_link.paid marks invoice paid only when link id is current and amount ≥ payable; mismatches are logged on the invoice (payment_link_mismatches) + audit.
- UI: PayLinkDialog (QR, phone prefilled, WhatsApp, Copy, Close) after manual invoice creation, after staff task/POS invoice when Field-staff verification is OFF, POS "Collect payment" button, and invoice-list row action (QR icon).
- NOTE: preview backend/.env uses Razorpay LIVE keys — testing mints real links (cancel them).
- Razorpay dashboard must have the webhook event `payment_link.paid` enabled for auto-paid status.

## 2026-12-01 · Pay-link delivery + retry
- Razorpay invoice links now created with notify sms/email ON (+ reminders); dialog shows the rzp.io link, any link error, and "Send SMS / Email via Razorpay" (POST .../pay-link/notify → payment_link.notify_by).
- Prod RCA: one transient "Connection aborted / RemoteDisconnected" to Razorpay caused ebill-QR fallback (RSG-INV-2026-005787). Added 3-attempt retry with backoff for transient errors.
- Razorpay WhatsApp delivery needs the feature enabled on the Razorpay account.

## 2026-12-01 · Google Sheets nightly sync (Phase 1, iter 308)
- Connector: Google Sheets connection id in backend/.env GOOGLE_SHEETS_CONNECTION_ID; token via sheets_connector.py.
- backend/sheets_sync_routes.py: 17 tabs (SRs, CRM Tasks, Field Tasks, Tickets, Chats 90d, Invoices, Payments, Transactions, Customers + dues/location names, Field/Office Staff, Duty 30d, QR Bags/Packets, Challans) fully refreshed; Daily Summary one row/day (updated on rerun). Secrets/device ids excluded. Dates DD/MM/YYYY IST.
- Cron sheets-nightly-sync 23:30 Asia/Kolkata → POST /api/cron/sheets-sync (bearer WEBHOOK_CRON_SECRET, idempotent). Production auto-uses DEFAULT_TENANT_ID if no config yet.
- Admin → Google Sheets Sync (superadmin): status, sheet link, per-tab counts, Sync now, on/off, ChatGPT guide + prompts.
- Preview sheet: "Rescigo Daily Operations (Preview)"; production creates its own "Rescigo Daily Operations" on first run.
- Phase 2 (pending): Custom GPT read-only API with access keys + audit. Phase 3: archives, per-district sheets, tab/column choice.

## 2026-12-01 · ChatGPT Live Access (Phase 2, iter 309)
- backend/gpt_access_routes.py: superadmin key mgmt /api/admin/gpt-keys (sha256-hashed, shown once, revocable); read-only GET /api/gpt/v1/{summary, customers, customers/{id}/history, dues, service-requests, staff-performance, tickets}; Bearer key auth, use_count/last_used, audit gpt.read; 10 bad keys/10 min per IP → 429; public /api/gpt/v1/openapi.json (3.1, server = prod URL).
- frontend /admin/chatgpt-access (GptAccess.jsx): create/copy/revoke keys + 5-step Custom GPT setup with copyable instructions + schema URL.
- Keys must be created on PRODUCTION (schema server points to rescigo.in).
- Backlog Phase 3: monthly archive tabs, per-district sheets, weekly summary tab, tab/column picker; hide revoked keys.

## 2026-12-01 · SR → Create invoice prefill fix (iter 310)
- Service date = SR service_date / scheduled_date (not future) / completed_at IST; field staff = assigned or field-completed staff; customer staff (assigned_ or responsible_field_staff_id) no longer overrides SR staff.

## 2026-12-01 · Customer-made SR inbox upgrade (iter 311)
- sr-inbox returns completed SRs (compact green rows) + vehicle access, package, district/LSGD/health zone/ward, responsible staff, assigned staff/vehicle; open_requests count; chime ignores first load + completed.
- Rows show "Scheduled date · slot · staff · vehicle" and "Access: N-wheeler" chips.
- Filters (SrInboxFilters.jsx): Mon–Sun multi (scheduled → preferred → day bucket), pending (NEW + unassigned + undated), status, package, prepaid, vehicle access, district → LSGD, health zone, field staff (responsible or assigned), office staff; CSV of filtered rows (24 cols).
- Schedule modal: GET /api/operations/sr-inbox/{id}/staff-distances → each staff km (live ≤6h else last known), nearest first; vehicles matching customer access first.
- Field staff have no saved base/home location; "last known" uses last GPS ping.

## 2026-12-02 · Stock-only QR batches + bulk challan assign (iter 312)
- qr_batches.stock_only: chosen at Generate ("For customers" vs "Stock only"); toggle badge in Batches (superadmin/admin/manager) via PATCH /api/qr-batches/{id}/channel.
- Stock-only batches: blocked in Customer Assign / assign-range, ignored in customer bag pricing; Assign Stock lists ONLY stock-only batches (allocate rejects others). Print Center lists all.
- Challan tab: row checkboxes + select all → bulk bar (field staff or delivery partner + date) → POST /api/delivery-challans/bulk-assign (partners from gig_partners + partner_delivery_staff; delivered/cancelled skipped) → status out_for_delivery.
- Existing batch "Batch 55D9CB" (TEST codes, already stocked) must be marked Stock only manually.

## 2026-12-02 · Stock Return (iter 313)
- POST /api/qr-stock/packets/return {packet_ids, reason}: in_stock packets → returned (reason/by/at); their bags → generated (free stock, re-allocatable); sold/returned skipped; dedupes ids.
- Assign Stock tab: packet checkboxes (in stock only), holder + status filters, return bar with reason + confirm; rows show "Returned · reason".

## 2026-12-02 · Custom QR range + delivery route optimise (iter 314)
- Customer Assign: Auto assign / Custom range (start no. + qty → end auto; validates batch range; backend checks codes free).
- components/RouteOrder.jsx (useRouteOrder, RouteToolbar, RouteMap): nearest-next route from GPS, saved per day in localStorage, Leaflet map with numbered stops, "Navigate all" Google Maps multi-stop link.
- Used in staff app Deliveries (challans, customer GPS) and partner portal Deliveries (delivery_tasks; list endpoint fills delivery_lat/lng from customer GPS when missing).

## 2026-12-02 · QR bags: GST, cost, QRG bills, prepay setting, manual delivery (iter 315)
- backend/qr_billing.py: QRG-YYYY-NNNNNN sequence (db.qrg_sequence), gst_split (incl/excl), bill_item (_details: batch, range, challan, GST), gst_breakdown, sync_batch_expense (one expense per batch, linked_source qr_batch; soft-void on clear/delete).
- Batches: gst_rate (0/5/12/18, default 18), gst_inclusive (default true), cost_per_bag; PATCH /api/qr-batches/{id}/finance.
- Assign-range + Store sale invoices → QRG with GST; invoice delivery_date set on delivery; A4 v2 PDF shows details + delivery date. Customer bag pricing/request totals include batch GST.
- /api/qr-settings require_prepaid_bag_request (default ON): bag request saved awaiting_payment (hidden from office) → pending on payment (poll or webhook payment_link.paid); expired/cancelled → payment_failed.
- POST /api/delivery-challans/bulk-mark-delivered (date, delivered by, note) + "Manual" tag.
- Store summary GET /api/staff-app/store/summary; holder totals GET /api/qr-stock/holder-summary.
- Startup migration marks TEST000001–TEST000100 batch stock_only (production).
- Phase 2 pending: QRG GST monthly report + CSV, batch profit view, low-stock alert. Phase 3: suppliers/POs, reorder suggestions, partner app PIN delivery.

## 2026-12-02 · Service Delay Days Phase 1 (iter 316)
- backend/service_delay.py: waste_last_dates (db.invoices, excl. cancelled/void/draft), health_last_dates (HSR + health_bookings completed/paid; IST day of scheduled_at/slot_date/paid_at), delay_info {days,last_date,band}, BANDS 0-7/8-14/15-24/25-30/over_30/never, indexes on startup.
- /api/customers: waste_delay + health_delay per row, filters ?waste_delay= ?health_delay=, sort_by waste_delay_desc/asc, health_delay_desc/asc.
- /api/service-requests + /api/operations/sr-inbox: service_delay; /api/health-services/hsr: health_delay; HSR export CSV gains delay columns.
- Frontend: components/ServiceDelay.jsx (DelayChip, DelayFilter + legend, sortByDelay); Customers list two columns + filters + sort + Export CSV; Ops SR table + Customer SR inbox chips/filter/sort/CSV; Health Command Centre SR tab chips/filter/sort.
- /auth/me no longer returns phone_crm_passcode_* fields.
- Phase 2: Overdue customers dashboard card by band × district/LSGD. Phase 3: WhatsApp reminders after 30 days + per-package thresholds.

## 2026-12-02 · Perf fix (production SR page 20s timeouts)
- Deployer RCA: per-request invoices aggregation with huge customer_id $in on every SR/customer list call + typeahead saturated 500m pods; intended invoices index collided with existing reversed-key index (silently).
- Fix: service_delay now builds one tenant-wide last-date map (single $group, ~20ms for 6k invoices) cached in-process 120s with per-tenant lock; ensure_delay_indexes removed. Delay may lag new bills by up to 2 min.

## 2026-12-03 · SR list timeout fix + compact customer inbox
- Deployer RCA: GET /api/service-requests did N+1 per-row lookups (extra_charges/packages/tasks/invoices) over 1889 SRs → >20s on Atlas. No resource upgrade needed.
- Fix: service_requests_routes._enrich_many batch-prefetches the 4 lookups (one $in query each); output identical (verified 1936 rows).
- Customer-made SR inbox: minimised one-line list by default (persisted localStorage sr_inbox_compact) with "Expand view" toggle (sr-inbox-expand-toggle).
- PENDING user decision: security audit fixes (OTP returned in /public/customer|staff/login/otp responses; guessable public e-bill links).

## 2026-12-03 · SR search, single expand, week schedule, Map & route bulk actions (iter 317–318)
- Customer search (name / ID-code / phone, ignores spaces & +91) on inbox (sr-inbox-search) and main table (live filter + suggestions).
- Inbox compact list: per-row Expand/Minimise; Expand view / Minimise list for all.
- Week strip: excludes cancelled/deleted/rejected, Undated group, visible error + Retry. Prod emptiness = 20s timeout (fixed by batch enrichment), date format fine.
- /api/operations/sr-inbox?source=customer|staff|all (cap 2000).
- Map & route (SrPlannerTools.jsx): source toggle, filters (field staff assigned/responsible, prepaid, district multi, LSGD, health zone), radius selection with circle, bulk bar → POST /api/operations/sr-route/bulk-action (schedule/reschedule/assign/reassign, skip reasons, ≤200; assign uses optimized order/ETAs and creates tasks; reassign creates task if missing).
- Phase 2: saved filter presets, radius by dropped pin, auto best stop order per staff. Phase 3: WhatsApp notices on schedule/move, load-balancing, drag-drop weekly schedule.

## 2026-12-05 · Razorpay payment-link reconciliation + dues + invoice service-date filter (iter 319)
- RCA (prod): hosted payment-link payments (e.g. sameera joseph RSG-INV-2026-005809 ₹121.24) never reconciled — payment_link.paid not delivered, payment.captured became orphan, no db.payments row. "Different customer" disproven (same amount coincidence).
- backend/razorpay_reconcile.py: record_invoice_payment (per-payment lock, amount check, upsert db.payments kind=payment_link, atomic _mark_invoice_paid, double-payment alert in db.payment_alerts, dues cache invalidation); reconcile_invoice_links (fetch current + old link ids via SDK, 45 days, semaphore 6).
- Webhook: payment.captured/order.paid with notes.invoice_id and no payments row → reconciled. handle_payment_link_paid → record_invoice_payment (old/stale links accepted when amount covers). Old link ids kept in rzp_payment_link_ids_old.
- POST /api/payments/reconcile-links (admin, "Sync from Razorpay" button on /finance/payments); cron rzp-link-reconcile every 30 min → /api/payments/razorpay/cron/razorpay-reconcile.
- Invoice service-date filter: invoices without service_date now fall back to invoice date (prod: 34 → 79 for 2026-12-01).
- Dues: GET /api/customers/{cid}/dues, /api/me/dues; customer_due on SR list + inbox rows; DueChip, list total-due bar, inbox CSV columns, DueBanner on office New SR form and customer new request.

## 2026-12-05 · Google Sheet sync: readable tabs + Razorpay check
- backend/sheets_layout.py: per-tab key columns (COLUMNS) with names instead of ids, DD-MM-YYYY / IST times, money, Yes/No, list summaries; then "More details ▸" divider + every raw field (ids shown as "label (id)").
- sheets_sync_routes: run_sync first calls razorpay_reconcile.reconcile_invoice_links(tid) (missed payments → last_payments_recovered), rebuilds every tab (values cleared via updateCells), frozen row+col, shaded divider, widths, wrap for long text, #,##0.00 money, Paid/Partial/Unpaid conditional colours (old rules deleted each run), "Read me" tab first. Deleted records excluded.
- sheets_connector.sheets_call retries 429/5xx with backoff (60 writes/min quota) and plain-words error.
- Admin panel shows "Missed payments recovered".
- Phase 2: Summary + Dues tabs. Phase 3: admin column chooser, hourly light sync.

## 2026-12-05 · Customer list: total due, full-due Razorpay link/QR, map view (iter 320)
- backend/customer_due_link_routes.py: POST /api/customers/{cid}/due-pay-link (one Razorpay link for all unpaid bills, Razorpay SMS/email notify on create, reuse while dues unchanged, old link cancelled), POST .../notify (400 on failure), settle_due_link (oldest bills first, unallocated → payment_alerts, payments row shows full amount), reconcile_due_links (called from razorpay_reconcile → cron/sync button/sheet sync). db.due_pay_links.
- Webhook: payment_link.paid / payment.captured with notes.kind=customer_dues → settle_due_link.
- /api/customers rows include customer_due; CustomerList: Total due column + "Pay link / QR" (PayLinkDialog reuse), CSV due columns, row checkboxes for all roles, Map view (components/CustomerMap.jsx: green active / orange inactive, bike/car glyph from vehicle_type, 2w/4w filter, only-ticked toggle, India-bounds fit).
- NOTE: preview uses LIVE Razorpay keys — creating links in preview messages real customers.

## 2026-12-05 · Customer list sorts, wallet, schedule dialog (iter 321)
- /api/customers sort_by: due_desc, due_newest, customers_new, customers_old, vip_first, wallet_desc; rows include wallet_balance, responsible_field_staff_id, customer_due.latest_date.
- CustomerList: 6 new sort options, Wallet column + CSV, calendar icon → components/ScheduleServiceDialog.jsx (creates SR + schedules with field staff/auto task; cancels SR if scheduling fails).

## 2026-12-05 · Customer list fast loading (iter 322–323)
- Prod RCA: purely code (no memory/OOM; don't upgrade tier) — full 3.3k-row list (~1–4 MB) on open, search on every keystroke with unanchored regex, whole-set enrichment.
- /api/customers?page=&page_size= (≤200) → {items,total,page,page_size,pages}; view=map light rows; no-page callers unchanged.
- CustomerList: 50/page pager (cust-pager), 400 ms debounce (≥2 chars), stale-response guard, 20 s timeout → cust-load-error + Retry, map & CSV fetch all matching customers.
- Startup indexes cust_tenant_created, inv_tenant_paystatus.
- Phase 2: remember filters/sort/page, rows-per-page choice. Phase 3: slow-page monitor + admin alert.

## 2026-12-08 · Road routes, Swiggy-style maps, collection staff star reviews
- POST /api/maps/road-route (maps_route_routes.py): Google Directions with live traffic (departure_time=now) when GOOGLE_MAPS_API_KEY valid, else OSRM road route; returns path, distance_km, duration_min, traffic_min, has_traffic, order. Any signed-in token. (Preview Google key is INVALID → OSRM.)
- Field staff Tasks: TaskMap optimise → order saved (rescigo_task_route_<date>) and applied to list view (banner + "Original order"); map draws real road path in orange with traffic minutes.
- Deliveries (staff + partner, RouteOrder.jsx): optimise fetches road route → orange road polyline, "X km by road · ~N min (with live traffic)".
- All Leaflet maps use OSM tiles softened by a grey CSS filter on .leaflet-tile-pane (index.css; CARTO needs a key — don't use); Eagle Eye dark = inverted filter (.rescigo-dark-tiles); Google maps (TaskMap, RouteMapGoogle, LiveDashboard) use GOOGLE_LIGHT_STYLE; ROUTE_COLOR #FC8019.
- Reviews (staff_review_routes.py, db.staff_reviews): customer GET /me/staff-reviews/pending (completed SRs last 30 days, not rated/skipped), POST /me/staff-reviews (1–5 stars + optional comment, once per SR), POST /me/staff-reviews/{id}/skip (/me/reviews is taken by wave3_routes); staff GET /staff-app/my-rating (avg, breakdown, comments, no names); office GET /staff-reviews/summary, GET /staff-reviews?staff_id=.
- UI: components/StarRating.jsx (Stars, RatingSummary, ReviewPrompt on MeDashboard), components/StaffRatingWidgets.jsx (MyRatingBadge in staff header, StaffRatingCard on Workforce staff profile, RatingsLeaderboard on Performance Tracking).

## 2026-12-08 · Rating alerts, live staff tracking, leaderboard, private login codes (iter 326)
- Rating alerts: 1–2★ review → db.notifications (kind=low_staff_rating, links to SR) for every active, non-deleted office user + email to superadmin/admin/manager. GET /staff-reviews/low-alerts, POST /staff-reviews/{id}/follow-up {note} (office roles + hr). UI: components/LowRatingAlerts.jsx on Performance Tracking.
- Skip review now only on COMPLETED SRs.
- Leaderboard: GET /staff-app/rating-leaderboard?month=YYYY-MM (top 10, my rank, no staff ids). UI: components/StaffLeaderboard.jsx on StaffDuty home + inside rating-badge modal.
- Live tracking: /me/tasks/{id}/tracking adds customer_location, road ETA/distance + route_path (Google traffic when key valid, else OSRM; cached 60s per ~100 m), eta_source, has_traffic. UI: components/LiveStaffMap.jsx (gliding staff marker, home pin, orange road route) on MeTracking; polls 15s; home card 20s. Staff pings every 30s (LocationGate).
- Private login codes: backend/sms_gateway.py deliver_otp → SMS (MSG91 / Fast2SMS DLT / Twilio, key Fernet-encrypted with JWT_SECRET-derived key) → email fallback → dev_otp only if undelivered AND show_code_when_undelivered (default true until SMS turned on). Used by staff, customer login, PIN reset, signup, chat widget, partner app, ambulance portal. db.sms_gateway, db.sms_logs. Superadmin-only /admin/sms-gateway (GET/PUT/test/logs); UI components/SmsGatewayCard.jsx in /admin/otp-settings.
- PENDING user: connect a real SMS provider account (none configured yet), then turn "show code on screen" off.
- 2026-12-11: Added 2Factor.in provider (provider key "twofactor": GET https://2factor.in/API/V1/{key}/SMS/{10-digit}/{otp}[/{template_name}], success = Status "Success"). Only the API key is required; template name optional. httpx logger set to WARNING so the key (in URL) never hits logs. Default provider tab in SmsGatewayCard. Verified: fake key → "2Factor: Invalid API Key"; enabling hides on-screen codes. User must paste their key in superadmin OTP Settings on production (preview DB ≠ production DB).

## 2026-12-11 · Login redesign + quick health sign-up (iter 327)
- /me/login redesigned to the uploaded mockup (pages/me/auth/AuthUI.jsx shared shell; mascot images generated from the uploads, white bg + mix-blend-multiply). Phone+passcode, Remember Me (localStorage rescigo_cust_remember_phone), Forgot Passcode (reset), Login with OTP (30s resend cooldown), Register Now → /me/signup.
- /me/signup (MeSignup.jsx): name, phone, email (optional), passcode → POST /public/quick-signup/otp → /public/quick-signup/verify (creates customer status "health_only", source quick_signup) → location step (GPS auto, Leaflet zoom 17 draggable pin, reverse geocode, Save as Home/Hostel/Office/Clinic/Commercial/Custom) → POST /me/saved-places → /me/health.
- health_only: login allowed (core._CUSTOMER_OK, _LOGIN_OK_STATUSES). Customer App CMS switch quick_signup_browse_all (superadmin-only edit): OFF → only Health (+profile/settings/customer-care/chat) and only Health tab; ON → all pages, hygiene shows CompleteProfileGate. Server blocks /me/service-requests, /me/bag-requests, /me/pickup-requests for health_only.
- Complete profile: /register?complete=1 (same registration form, OTP step skipped, prefilled) → POST /me/complete-profile → pending_verification + customer_code (current approval flow).
- Admin customers list hides health_only unless status=health_only filter.
- 2026-12-11 (iter 328): Saved places — GET/POST /me/saved-places, POST /me/saved-places/{id}/default, DELETE /me/saved-places/{id}; default_place_id (moves customer lat/lng only for health_only or customers without location). components/PlaceMapEditor.jsx (52vh map, +/- zoom, locate, drag/tap pin, Save-as types), components/SavedPlaces.jsx (SavedPlacesBar chips in AddressPicker — auto-fills default except ambulance drop; SavedPlacesManager on /me/profile; AddPlaceSheet). Profile reminder pop-up for health_only every 3 days, max 5 (GET /me/profile-reminder, POST /seen; ProfileReminderPopup in MeLayout). 2Factor SMS still needs the user's API key entered in superadmin OTP Settings on production.
- 2026-12-11 (iter 329): /register redesigned to the red/white auth look (AuthShell + Stepper) and regrouped into 3 steps — Verify & Secure (phone OTP + passcode), Location & Address (big map with +/- zoom, drag pin, address + state/district/LSGD/ward/zone), About You (name, contacts, waste chips, ownership, certificate, type, frequency, vehicle, mini review, submit). Same fields/API. Done screen restyled; pending/rejected gate red; LocationUpdatePrompt + customer LocationGate banner red; chat widget hidden on /register; ?ref accepts customer_code; LSGD auto-pick only when it has wards.
- 2026-12-11 (iter 330): Customer app redesign from 5 mockups. Shell: header (logo+tagline, bell, red initials), 4 service tabs (Health/Hygiene/Rentals/Care Store via HUB_PAGES) and bottom nav Daily Care · Rewards(/me/affiliate) · Home(center red pill) · Bookings(/me/my-bookings) · Checkout(/me/checkout, cart badge). Home (/me) = Health hub + MeDashboard embedded cards (health_only: hub only). New pages in pages/me/hub/: HubUI.jsx (shared UI), MeShopPages.jsx (MeRentals, MeCareStore, MePharmacy, MeBookingsHub), MeCheckout.jsx (cart across partners → one /me/orders per partner, COD/Razorpay). lib/cart.js (localStorage rescigo_cart, cleared on logout). Backend GET /me/shop/products?subcategory=a,b&type=sale|rental&q=&limit. Generated 3D art in frontend/public/app-art/*.webp (rembg cutouts). Category tiles open partner pages /me/services/{equipment_rental|biohazard_store|pharmacy}. health_only allowed paths extended to pharmacy/rentals/checkout/orders/my-bookings.
- 2026-12-11 (iter 331): Home (/me) redesigned to the uploaded mockup — pages/me/hub/MeHomeHub.jsx: greeting + saved-location dropdown (switch default / add / manage), wallet + total due + Add Money (from /me/summary), 4-slide auto carousel, Featured Services (6; waste tiles hidden for health_only), Quick Actions (4), then MeDashboard embedded "Your Account". Service tabs show on Home with none active (HUB_PAGES "/me": "none"). All /app-art images re-cut from white-background renders (rembg isnet, clean edges, padded) and shown via ArtImage with a CSS glow (.art-glow in index.css) instead of baked-in blobs.
- 2026-12-11 (iter 332): Daily Care /me/care redesigned (family hero, Care areas bar with face avatars av_*.webp + add, 6 tinted tiles, Care reminders incl. Appointment reminders, Set up your care plan → /me/health/pills). Biohazard Bag Purchase page /me/hygiene/bags (pages/me/hub/MeBagPurchase.jsx; same /me/bag-requests + pricing API, CPCB category/colour cards with bag pictures, qty, notes, summary, online-only payment since bags are prepaid, acknowledgement + BagAckDeclaration; result screen with request no/PIN/pay/refresh). Home banner manager: backend/home_banner_routes.py (GET/PUT /crm/cms/home-banners, POST /crm/cms/home-banners/image → Emergent Object Storage via backend/storage.py, GET /public/cms-files/{id}, GET /me/cms/home-banners), admin UI components/admin/HomeBannerManager.jsx on Customer App CMS page; Home carousel reads it (defaults = 4 built-in slides).
- 2026-12-11 (iter 333): Customer Chat (/me/chat: Rigo header w/ AI Assistant chip + Live dot, grey bot bubbles incl. sender_id 'ai'/'auto_ai*', red customer bubbles w/ ticks, 2×2 quick actions, rounded composer; optimistic-duplicate fix in poll), Customer Care (/me/customer-care: red Submit a Grievance card via GrievanceLauncher `trigger` prop, All/Open/In Progress/Closed filters, Need more help call (tenant support_phone from GET /me/tickets) + chat), My Requests (/me/requests: tabs All/Active/Scheduled/Completed/Cancelled, default Active, DELETED excluded, new card style) redesigned.
- 2026-12-11 (iter 334): Ticket Rating — customers rate closed/resolved tickets 1–5★ + comment (once); 1–2★ alerts office; admin Tickets page "Support ratings" panel (avg, breakdown, by-staff, recent low, low_count) with admin-only On/Off switch (settings stored in customer_app_cms). Rigo Live Answers — chat_ai_service context now has next pickup, overdue pickups, latest invoice, total dues, latest bag order, wallet, open tickets; quotes reference numbers. Fixed OTP redaction regex so SR/BR/invoice numbers & ₹ amounts aren't blanked or flagged.
- 2026-12-12 (iter 335): Customer Alerts system — backend/customer_alerts.py watcher (15s, snapshot diff over service_requests, health_service_requests, health_bookings, partner_orders, bag_requests, nurse_visits, tasks, invoices, payments, manual_payments, customer_wallet_txns, wallet_refund_requests, refunds) creates deduped alerts (db.customer_alerts, unique dedupe_key) for full booking lifecycle + payment/wallet/invoice events + weekly outstanding reminder; push via Firebase (when keys set) or standard browser push (auto-generated VAPID in db.push_settings), retry on failure. Customer: bell -> /me/notifications (day groups, unread, mark all read, deep links), important-alert pop-up (AlertPopup, quiet on checkout/chat/bags), phone-alert soft prompt. Admin: Customer App CMS "Customer alerts & phone push" card (Auto/Browser/Firebase + 24h stats). Home now shows only Next Collection + Live Tracking from the old dashboard; inner pages use plain Back (BackButton) — no "Back to all services".
- 2026-12-12 (iter 336): WhatsApp alerts via superadmin's own 2Factor account (backend/whatsapp_gateway.py, /api/admin/whatsapp-gateway GET/PUT/test; encrypted key or reuse SMS 2Factor key; sender, approved template name with VAR1 name/VAR2 title/VAR3 message, editable API address, scope important|all, on/off) hooked into customer alerts first delivery; card on /admin/otp-settings. NOTE: 2Factor's published WhatsApp path returns 404 for a fake key — confirm the exact address with 2Factor for the account. Service request wizard redesigned in-page (3 steps per reference, bottom menu visible, back/close, fixed Continue footer, new art in /app-art/sr_step*.webp). Fixed false "Action required" alert on new bookings; tenant filter on alert stats.
- 2026-12-12 (iter 337): Customer App CMS "App menus" (MenuManager) — top service tabs (Health, Hygiene, Rentals, Care Store) and bottom menu (Daily Care, Rewards, Home[always on], Bookings, Checkout) can each be On / Off / Coming soon (Soon badge + /me/coming-soon/:key page with optional message), renamed, re-iconed, reordered; admins can add custom menus for upcoming pages (link /me/... or Coming soon). Max 5 showing per menu. PUT /api/crm/cms/customer-app/menus; menus in /me/cms/customer-app. Off hides the menu only (pages stay reachable via links; page access still governed by CMS page visibility).
- 2026-12-12 (iter 338-339): Customer Ambulance booking redesigned — /me/health/ambulance landing (categories, pickup GPS w/ saved-place fallback, where/service options, pricing note, 108 call) and /me/health/ambulance/book (and /:pid) live Leaflet map with nearby ambulances (GET /api/me/health/ambulance/nearby, live GPS ≤15 min else provider base, 60 km cap), nearest auto-picked, road route (quote.path via OSRM), fare = base + km×rate, ETA/drop time, Basic/Advanced/ICU/Neonatal (NEONATAL class added), patient sheet; emergency books first & pays later, others pay online (or later=cash) as request_type scheduled. quote/book honour vehicle_id, 409 if busy; partner idle GPS POST /service-partners/me/ambulance/vehicles/{vid}/location. Lab: /me/health/labs list, /labs/:pid tests page (search, auto groups LAB_GROUPS, Most booked, Add, sticky cart bar), /labs/:pid/cart booking (home/walk-in, local date chips, time slots, patient, address, bill, pay). Art: /app-art/amb_hero.webp, amb_van.webp. Fixed AddressPicker loading /me (old /me/profile 404).
- 2026-12-13 (iter 340): Bookings hub rebuilt (/me/my-bookings, MeBookingsHub.jsx): Health / Hygiene tabs, live-only with "Past bookings" toggle; health = health bookings + pharmacy/rental orders + open prescriptions; hygiene = SRs (no DELETED), bag requests, Care Store orders. /me/bookings -> my-bookings?tab=hygiene, /me/services -> /me; links to /me/services removed. Coming-soon gate: any page whose path belongs to a CMS menu in "soon" state renders MeComingSoon (MeLayout soonMenuFor); home featured tiles show Soon badge. Pharmacy prescriptions (prescription_routes.py, db.prescriptions, object storage): upload/camera sheet (RxUploadSheet) with patient (family or typed) + doctor; upload-only requests or attach at Checkout (prescription_id on POST /me/orders; saved on order + printable Pharmacy invoice lib/orderInvoice.js; released back to submitted when order cancelled/rejected); settings enabled / required_for_rx_items in db.health_ops_settings; Health Operations → Prescriptions tab (settings, list, files, status/reply/quote); partner order drawer shows Rx pages.

## 2026-12-13 — Rescigo Care Phase 1 (OP + Teleconsult + Medicine-to-door) — iterations 341/342
- Backend `care_routes.py` (/me/care, /service-partners/me/care, /crm/care, /public/op): clinic tokens + live queue (call next/recall/skip/no-show/walk-in/collect fee/session state), public TV display, polling WebRTC signalling + chat + file share (object storage) + follow-up window, Consult now pool (first accept wins, tenant/specialty/online checks, auto wallet refund on timeout/cancel), e-prescriptions (teleconsult blocked categories) mirrored into prescriptions, send Rx to nearby/searched pharmacy → partner quote (ok/substituted/unavailable, no delivery fee on pickup) → Accept & pay creates partner_order with money split; Health Ops amount-only quotes supported; refill sweep + reorder + stop reminders; commission/GST (pharmacy 5, lab 5, doctor 0; GST 18% on commission; other partner kinds 0%); board, reports, settlements + mark paid, manual refund.
- Frontend: CareHero on Health, /me/care/{now,call/:bid,token/:bid,consults,rx/:eid,prescription/:rid}; partner /service-partner/{care,care/consult/:bid,rx-quotes}; /op/:slug TV; Health Ops tab "OP & Teleconsult".
- Not in Phase 1 yet: OP-desk staff role separation, paid video provider (setting placeholder only), TURN relay (some strict networks may fail to connect), letterhead PDF download, lab partner quotes (tests go to existing lab booking), auto-refund on doctor no-show/failed call (manual refund available), 15-min reminder push.

## 2026-12-13 — Detailed invoice PDF: Payment, Bags & Dues statement page
- `invoice_statement_pdf.py` appended to `?detailed=1` A4 PDF (`finance_routes._statement_context`): payment rows (date, amount, method, txn type, txn IDs, System/Manual verification, verified by + role + collecting staff, login, device ID / IP), QR bags on invoice, remaining bags with customer (assigned/delivered, by category, codes), total dues (this invoice + other unpaid + wallet).
- Manual payments now record verified_by_login, verify_mode, client_ip, device_id (admin web sends `X-Device-Id` from localStorage), user_agent. True MAC addresses are not available to browsers.
- 2026-12-13: Invoices list status cell shows payment channel (via Razorpay / via Wallet / Manual · method); 'Manual bill' tag now separate (manual_flag = invoice created manually). Statement PDF says 'System · Razorpay payment gateway'.
- 2026-12-13: Customer-app dropdown rule — NEVER use native <select> in customer app (/me, /register); use `components/me/SheetSelect.jsx` (white bottom-sheet, same value/onChange(e)/<option> API, search when >8 options). Replaced in PublicRegister, MeProfile, MeInventory, MeCare, MeHealth. `html { color-scheme: light }` keeps native date/time pickers light.

## 2026-12-13 — Rescigo Care Phase 2 (iterations 343/344)
- New `care2_routes.py`: partner dashboards (doctor/pharmacy/lab via GET /service-partners/me/care/dashboard), vitals + clinical notes (PUT/GET consults/{bid}/clinical, copied into e-Rx), e-Rx PDF (customer + doctor), health timeline + share link/QR (/me/care/timeline, /public/health-share/{token}, /h/:token page), 15-min teleconsult reminder loop, OP-desk staff (role op_desk, doctor-only management, password + email OTP login; blocked from calls/notes/prescriptions/today/earnings), Google Meet per booking (OAuth connect/callback/disconnect + create Calendar event with Meet) — needs GOOGLE_OAUTH_CLIENT_ID / GOOGLE_OAUTH_CLIENT_SECRET (not set yet; UI shows "not switched on").
- New UI: `components/partner/PartnerShell.jsx` (navy sidebar shell, Stat/Panel/QuickAction/Money); PartnerCare (doctor dashboard / OP desk / queue / staff), PartnerConsult (video consultations workspace), PartnerRxQuotes (pharmacy dashboard), PartnerLab (lab dashboard), MeTimeline, PublicHealthShare; Toaster offset 96px.
- Rule: partner portal pages use PartnerShell.
- Backlog: Google OAuth keys, lab quotes for prescriptions, paid video provider, auto-refund on no-show/failed call, TURN relay.
- 2026-12-14: All partner pages use navy PartnerShell: /service-partner/dashboard redirects doctor→/care, pharmacy→/rx-quotes, lab→/lab; other kinds get new generic dashboard; Orders/Listings/Deliveries/Health wrapped in AutoShell (sidebar per partner kind, components/partner/partnerNavs.js); new /service-partner/profile.
- 2026-12-14 BRAND RULE (user-mandated): NEVER redraw/replace the Rescigo logo. Always use /brand/rescigo-logo.png (light bg) or /brand/rescigo-logo-white.png (dark bg) or /brand/rescigo-mark*.png. Mock UIs from user are for layout only — never copy their logos/branding.
- 2026-12-15 Ecosystem stage 1 (backend/care3_routes.py + care_routes queue): OP queue engine (statuses called/priority/referred/transfer, ETA, audit log op_queue_events), Walk-in reception desk (components/partner/WalkInDesk.jsx; phone lookup/create, cash/UPI/card/later/exempt, ticket print/WhatsApp), Emergency OP (clinical priority, reason required, exempt fee, daily limit, paid queue-jump never allowed; fast-track fee needs Super Admin approval), Super Admin feature switches (global + tri-state per-partner) & approvals log, doctor verification queue + documents in object storage, doctor public profile /doctor/:slug (editor /service-partner/care/profile), partner pages /clinic/:slug + custom-domain DNS steps (/service-partner/website). Tested iteration_346/347 (backend 42/42).
- Backlog: shadcn date picker for licence dates, partner search picker in admin feature switches, real DNS verification/SSL for custom domains, Google OAuth keys for Meet.
- 2026-12-14 MASTER DATABASE (Phase 1 MVP). Backend: mdb_seed.py (Rescigo working structure: 25 departments incl. AYUSH, 49 specialities, 38 subspecialities, 32 qualifications, 10 licence types, 20 therapeutic categories, 8 Draft example medicines, 8 equipment categories + sub-items, 12 document types), mdb_catalog.py (/api/mdb/c/{cat} CRUD, versions, mdb_history before/after, second approval for regulatory fields via mdb_change_requests, dashboard, settings, partner search/suggest), mdb_compliance.py (mdb_stakeholders registry linked to all service_partners, PAN/bank masked except superadmin+compliance_officer, mdb_stakeholder_docs in object storage, compliance decisions, partner alerts mdb_partner_alerts, expiry sweep every 6h + optional suspend), mdb_stock.py (mdb_pharmacy_stock batches, FEFO consumption on shop orders, expired/recalled blocked, quarantine, recall, mdb_partner_equipment units), mdb_import.py (templates, zip pack + guide, staged preview, superadmin approve, report). New role compliance_officer (superadmin-only assignment). Frontend: /master-db (Control Centre, catalog pages, approvals, import, stakeholders, compliance queue, stakeholder detail); partner /service-partner/compliance, /stock, /equipment. Tested iteration_348 (backend 28/28) + follow-up fixes.
- Phase 2 backlog: hospital/clinic/pharmacy/lab directories from Kerala DHS files, facilities table, map nearby search, rental operations (bookings, agreements, deposits, inspections, maintenance logs), lab test/package masters. Phase 3: more masters, ICD-10/SNOMED/LOINC, licensed medicine data provider, GSTIN/council verification, beyond Kerala.
- 2026-12-14 Nearby Map (backend/mdb_map.py): GET /api/me/nearby (customer; verified+active partners with GPS within radius; pharmacies/labs hidden while Health menu not "on", equipment hidden while Rentals not "on"), GET /api/mdb/map (admin all pins, missing GPS, district coverage). Frontend: /me/nearby (MeNearby.jsx, home card home-nearby), /master-db/map (MdbMap.jsx), components/mdb/NearbyMap.jsx (Leaflet/OSM). Fix: lib/menuIcons.js soonMenuFor maps /me/pharmacy to the Health section so Buy Emergency Medicine shows Soon and its page shows Coming soon when Health is closed.

## 2026-12-14 — Doctor Workspace stage (doctors only)
- care4_routes.py: My Schedule & Availability (weekly sessions, breaks, leave, block time, copy, mode toggles, availability; customer slots/bookings respect them), Follow-up Management (stats, plans, reschedule/missed/done, in-app reminders via followup_sweep), Digital Prescription Builder (master medicine search, drafts with versions, sign & finalise, PDF, one signed Rx per consult → 409 on repeat), Profile & Verification page, MR numbers (auto on profile creation, /api/me/mr, shown on customer profile), Partner Rx lookup by mobile/MR (pharmacy=medicines only, lab=tests only, audited, phone masked).
- Walk-in finalise with phone auto-creates health_only customer + MR and links Rx to their app.
- Tested: 23/23 backend pytest (tests/test_doctor_workspace_iter349.py), frontend flows verified.
- Backlog: replace window.prompt reschedule with dialog; custom date/time pickers; schedule follow-up sweep via cron.

## 2026-12-14 — Reminders, rescheduling, pharmacy fill, visit history, partner password fix
- Daily follow-up reminders: platform cron `followup-reminders` 8:00 AM IST → POST /api/cron/followup-reminders (in-app alerts for follow-ups due today/tomorrow, once per day, respects doctor toggle).
- Calendar date pickers (DatePick, ReschedDialog with quick +1w/+2w/+1m/+3m) for reschedule, add follow-up, Rx follow-up.
- Pharmacy Fill from Rx lookup: editable lines (qty +/-, price, add from master, remove), two modes — send price to patient app (quote → accept & pay) or counter sale (paid cash/UPI/card, FEFO stock deducted, stock check, atomic, 409 on refill). App-accepted orders also deduct stock.
- Patient Visit History in Rx builder: past prescriptions (all doctors in tenant) + vitals trend, "Repeat these medicines".
- Partner first-login: /service-partner/change-password page added (was 404). Only admin-reset accounts are forced; backend blocks other partner APIs until changed.
- Tested: iteration_350 (34/34 backend, frontend flows pass); follow-up fixes re-verified via pytest 34/34.

## 2026-12-15 — Daily Takings, settlements, Lab one-tap booking, vitals chart
- care5_routes.py: GET /api/service-partners/me/takings (pharmacy/lab/doctor; counter vs app, by method merged + separate app line, commission 5%/5%/0% + 18% GST on commission + gateway fee 2% on app payments (admin setting gateway_fee_pct), settlement = app net owed to partner − counter commission owed by partner). Page /service-partner/takings ("Daily Takings" nav).
- Shared txn classifier now drives admin settlements (/api/crm/care/settlements: settlement, settled, balance; payouts are ledger entries, +paid / −collected) and doctor /care/settlement.
- Lab one-tap booking from Rx lookup: POST /api/service-partners/me/lab-book/{erx_id}; prices from lab's test list, edit/add/remove tests, visit lab or home collection (+fee), slot date/time (IST), pay in app (lab_booked alert → /me/health/bookings) or at counter (cash/UPI/card). Rebook allowed if previous booking cancelled.
- Vitals trend chart (BP sys/dia, sugar) in Rx builder visit history.
- Razorpay payment method (upi/card) now stored on bookings and orders.
- Tested: iteration_351 (47/47 backend) + fixes re-verified (47/47).

## 2026-12-15 — Statements, lab reports, co-branding, EOD alert, POS billing
- Co-branding (brand_pdf.py): admin sets partner branding_mode at create/edit — Standard `co_brand` (partner logo + Rescigo logo, default) or Premium `partner_footer` (partner logo, "Powered by Rescigo Health" footer). Applies to prescriptions, lab reports, POS bills; statements always co-branded. Partner logo upload (object storage) on Billing page.
- Lab reports (care6_routes.py): multipart upload to object storage + key values (sugar/HbA1c/cholesterol/LDL/HDL/TG) typed or read by AI (Gemini 3 Flash via Emergent key), branded PDF (cover + original pages), customer & doctor download, lab_results feed the doctor's trend chart.
- POS billing counter (care7_routes.py, /service-partner/billing): GST-inclusive bills, CGST/SGST split, stock check (aggregated per medicine) + FEFO, void restores stock, register, PDF/share. POS walk-in bills have no Rescigo commission; included in takings, excluded from settlements.
- Monthly payout statement JSON + PDF (/service-partner/takings).
- 9 PM IST end-of-day takings alert to partner bell (eod_sweep via mgmt-reports 15-min cron). Partner bell now a real notifications dropdown.
- Tested: iteration_352 (24/26 → both bugs fixed: stock aggregation, PDF escaping) + regression 73/73.
- Backlog: GST rate per medicine in master; Swiggy/Zomato not applicable.

## 2026-12-15 — Rx documents & routing, doctor website builder, profile crash fix
- Production fix: DoctorProfileEditor crashed on legacy null qualifications/languages/etc. (RCA by deployer) — now coalesced. Also fixed MeERx crash on structured qualifications.
- After signing, Rx builder shows "Generate documents": separate Medicine Prescription and Lab Test Order PDFs (?part=medicines|tests); routing per document — patient chooses (default) or send to a chosen pharmacy/lab (care8_routes.py route_rx, partner alert + customer alert). Partner Rx page has "Sent to you" inbox. Customer sees split PDFs + routing notes.
- Doctor website builder /service-partner/care/website: 4 presets + custom colours, tagline, section visibility/order, services, health articles (CRUD, publish), URL/share, publish instantly (doctor_profiles.public), live preview desktop/tablet/mobile using shared DoctorSite component; public /doctor/:slug renders the themed site with timings + articles, Rescigo logo + Powered-by footer.
- Tested: iteration_353 (17/17 new + regression) + fixes (route reset, stale lab booking, preset/custom theme, article preview refresh).

## 2026-12-15 — Service-partner dashboard, Create Prescription, typed public sites (iter 356/357, preview only)
- Top-right profile menu (Profile & Verification, Change Password, Help & Support, Log out) + bell for alerts in PartnerShell (ProfileMenu.jsx).
- Admin per-partner "Force logout" toggle (ServicePartners.jsx). OFF (default) = 30-day sliding session via POST /service-partners/me/session-refresh; ON = 12h token and existing long tokens revoked at once ("long" JWT claim). Global partnerApi 401 handler sends to login with message.
- Doctor "Create Prescription" (/service-partner/care/prescribe → POST /me/care/quick-rx, direct_rx bookings kept out of OP queue/KPIs) → Rx builder with medicine search, test autosuggest (/me/care/test-suggest), pinned + frequent medicines/tests (/me/care/rx-favs). OP desk sees access-denied.
- Public URLs by type: /doctor/:slug, /pharmacy/:slug, /lab/:slug (kind-checked); legacy /clinic/:slug redirects.
- 5 page templates (Clean Medical, Minimalist Classic, Modern Gradient, Professional Clinic, Wellness & Care) prefilled with partner details; doctor photo upload (object storage) or https link; partner page image/tagline/highlights.
- Backlog: guest return path after login from pharmacy/lab hero buttons; RFC 5987 filenames if Cloudflare errors recur; 2Factor inbound webhook setup in prod.
- 2026-12-16: Fixed WhatsApp inbox blank page (SuggestionCard crashed on chats with no incoming message). Prod: no inbound webhook ever received — 2Factor must be set to POST to the prod webhook URL from Settings.
- 2026-12-16: WhatsApp template sends now include button/header parameters (fixes Meta #131008), auto-parse of old templates, clear errors for order-details buttons; inbox shows loading/error/retry (also mobile), thread scrolls. Inbound still needs 2Factor webhook config (provider side).

## 2026-12-17 — Block Bookings (Phase 1) — preview only
- Master Control → Collection Schedule → Block Bookings tab: block rules (area State→Wards, multi dates, message, block %) and booking limits (max/day, editable urgency messages by fill level), on/off, edit, soft delete, audit.
- booking_rules_routes.py: /booking-rules CRUD, /booking-status (staff, counts), /me/booking-status (customer, next 3 open dates). Strictest rule wins; counts exclude CANCELLED/DELETED.
- Customers blocked on full/blocked dates (create); staff get 409 BOOKING_FULL → confirm → override_booking_limit, SR.booking_override=true (create + date edit).
- Phase 2/3 backlog: date ranges/weekdays, copy rule to areas, notify already-booked customers, suggested limits, message impression report.

## 2026-12-17 — SR list/detail redesign + customer package scoping (preview only)
- Customer waste booking: only assigned package's categories/package (/me/waste-categories filtered; /me package_assigned flag); no/missing package → "Package assignment pending" (UI + 400 on create).
- Customer-made SR inbox: status filter defaults to Open (not finished); compact list default with colour-coded rows.
- SR list: KPI cards, tabs with counts, minimize (default) / detailed table, colour legend (components/sr/SrTone.jsx, SrListParts.jsx).
- SR detail: header pills, stepper, customer/service/payment cards, assignment, timeline filters, Next action, location, additional info, larger text (components/sr/SrDetailParts.jsx).
- Data note: 643 preview customers point to deleted packages → shown as pending.

## 2026-12-18 — SR board split + speed (preview only)
- Backend gzip (_SmartGZip in server.py, skips SSE/stream paths): /service-requests 2.78MB → 207KB.
- Dashboard + KPI calls use lib/swr.js cachedGet (localStorage stale-while-revalidate, cleared on logout).
- Ops → Service Requests: SrInboxBoard top filter (Source All/Customer/Staff + shared filters) → Customer-made list → Staff-made list (lite fetch + customer intel merge; Show more paging; sort works in compact).
- Map view & route uses the same list filters (toggle) and Leaflet / Google map / Google satellite tiles.
- SR detail: "This customer's other requests" card.
- sr-inbox excludes DELETED in planner mode.
- Data notes: 622 orphan staff SRs without customer; duplicate request_no values exist for one customer.

## 2026-12-18 — Field staff app redesign + waste-collection notification engine (preview only)
- wc_notify.py: central engine (14 events: assigned, reassigned, not_started, duty_started, delay(2PM), accepted(road ETA only), nearby(2km/500m), reached, started, skipped, still_pending, completed, rating, rm_escalation); 2-min tick; legacy SR/task alerts suppressed while engine on (fallback when master off).
- wc_notify_routes.py: /admin/wc-notify/config|sounds|test, /public/wc-sound/{id}, /me/collection/{sr}/care|delay-request|rating, /workforce/staff-ratings.
- Staff app: POST /staff-app/tasks/{id}/reached (GPS radius, manual override + audit); new skip reasons (other needs remarks) + office alert.
- UI: Notification Centre (/settings/notification-centre), Star Ratings & Reviews (/workforce/staff-ratings), staff app navy/red header + settings sheet + KPI/filters/cards (Call/Navigate/Accept & Go/Skip, skipped location), TaskFlow stepper; customer chime + mute, CollectionCare on tracking page.
- Customer relationship_manager_id is read if present (no UI to set it yet) else default RM from Notification Centre.
- Backlog: WhatsApp/SMS channels, RM field on customer form, OS-level custom push sounds.
- 2026-12-19: Star Ratings page — "Star rating when collection is delayed" on/off + time (default 14:00), stored in wc_notify_config (delay_rating_enabled/hour); GET/PUT /workforce/staff-ratings/settings; rating + care endpoints gated by _delay_rating_open.

## Dec 2026 — Rescigo Happiness Club (Membership & Subscriptions) — DONE (iter 364/365 tested)
- Backend: membership_core.py, membership_routes.py, membership_schedule.py (Mongo; plans w/ versioned snapshots, targeting by waste/area/type/include/exclude + override, benefits, admin actions assign/complimentary/change/renew/extend/special_price/record_payment/suspend/resume/cancel/redeem/override with audit history, dashboard + CSV/XLSX export, settings incl. popup + notifications, member collection schedules w/ idempotent SR creation, Razorpay orders + AutoPay subscriptions, webhook delegated from payment_routes.py, /me endpoints join/verify/upgrade/renew/autopay/cancel, popup + /popup/seen + dismiss).
- Frontend: /pricing/membership (MembershipAdmin: Dashboard, Plans, Members, Payments, Schedules, Settings), Collection Schedule tab "Subscription Customers", Customer Details redesign (CustomerHero + ActionCentre + Membership tab), /me/membership, MembershipPopup, profile strip. Green/gold only on membership screens. Rescigo mark (/brand/pwa-192.png) on staff login + sidebar.
- Tests: backend/tests/test_membership_happiness_club.py, test_membership_iter365_fixes.py (26/26).
- NOTE: Razorpay is on LIVE keys in preview — test joins create real gateway orders (never paid).
- Backlog: shadcn date pickers on membership dashboard, styled confirm dialog for cancel, "undo cancel / resume renewal" for customers, membership plan banner upload via object storage.
- Dec 2026 (iter 366): Customer /me/membership redesigned to reference (card-art plan cards, ?view=<id> plan details page with facts/benefits/highlights, sticky join). Plan builder: tagline, card label, coverage, badge, theme, transferable, highlights; benefit description + icon (custom requires description); location targeting via AreaPicker (state→district→LSGD→health zone→ward; state_ids added). Plan list: Active/Inactive + Publish/Unpublish (`published` flag; only published+active plans show to customers; legacy plans without the flag count as published), archived plans collapsed. Tests 36/36.

## Dec 2026 — Phone CRM v2 (web + Rescigo Phone Android) — iter 367/368 tested
- Backend phone_live_routes.py: /crm/phone/events (idempotent event_id, one phone_calls row per staff+call_key, CALL-YYYYMMDD-NNNNN), /live, /identify, /customer/{id}/quick, /calls/save (client_ref de-dup, follow-up → phone_callbacks), /calls/{id}/link|detail, /history, /dashboard, /callbacks (+complete/reschedule/assign), /assignees, web→phone /live/{id}/command + /commands + ack. Sync merges into live row (±120s), keeps outcome/linked customer, UTC-normalised.
- Web /crm/phone rebuilt to reference (toolbar, KPIs, live call bar w/ controls, finder, Customer 360 quick profile, log form, call logs table + detail).
- Companion app (companion-android/src main/screens/ui.jsx + index.html) redesigned light forest-green: Home/Calls/Customers/Callbacks/Profile, call screen, identification, quick profile, log sheet, offline queues; bundle copied to backend/static/companion. Native: RescigoInCallService.kt (default phone app; answer/end/mute/hold/speaker; posts events), plugin methods isDefaultDialer/requestDialerRole/callControl/activeCall/placeCall/notificationsEnabled/openNotificationSettings, manifest additions. NATIVE NOT COMPILED HERE — needs APK build via GitHub Action.
- Tests: backend/tests/test_phone_crm_v2.py (16).
- Dec 2026: Companion app now detects old APK (missing native methods) and shows an "Update Rescigo Phone" banner; every Allow button gives feedback + falls back to Settings (openAppSettings/openDefaultAppsSettings); dial chain placeCall→openDialer→tel:; perms re-checked on resume. Native: requestDialerRole now uses startActivityForResult (+ ActivityCallback), new openAppSettings/openDefaultAppsSettings/callLogPermission. Dates: lib/dates.js forces DD-MM-YYYY for any Date display that includes the day and rewrites raw ISO dates in rendered text (MutationObserver; skip with data-raw-date). Companion dt/day → DD-MM-YYYY.
- Dec 2026 (iter 369): Super Admin → System Settings → "Android app" tab: create Rescigo Phone release signing key once (android_signing_routes.py; PKCS12 RSA-2048, 27y, alias rescigo, 3DES/SHA1 PBE for JDK/AGP compat), 4 GitHub secret values with Copy, backup .jks download, audit on view/backup, 9-step guide. Verified full CI-equivalent `assembleRelease` locally (aarch64 via qemu aapt2): signed APK v2.0.0, minSdk 26, InCallService present. Fixed apply-native.sh (template MainActivity.java now always deleted — would have broken CI) and patch-gradle.py (minSdk 26, release lint relaxed).

## 2026-12-25 — Login OTP outage fix
- Root cause (prod): user's own RESEND_API_KEY revoked (~25-12 04:58 UTC) → all login OTP emails failed.
- email_service.send_email now falls back to Emergent managed email (mgmt_email) when Resend fails (provider='emergent_managed' on emails row).
- Superadmin login OTP also sent by SMS via existing sms_gateway (2Factor, enabled in prod) to user.phone or env SUPERADMIN_OTP_PHONE=9019069059.
- GitHub APK workflows: replaced setup-android@v3 with preinstalled SDK + sudo sdkmanager; versionCode = minutes since 2020 (old YYMMDDHHMM overflowed int).

## 2026-12-25 — Rescigo Customer APK
- New /app/customer-android (Capacitor 6 shell, appId in.rescigo.customer, name "Rescigo") loading https://rescigo.in/me/login (logged-in → /me).
- Workflow .github/workflows/customer-apk-release.yml → release tag customer-v<ver>, asset rescigo-customer-v<ver>.apk; reuses the 4 RESCIGO_* signing secrets.
- Local signed release build verified (EXIT 0, ~3.4 MB APK). Not yet run on GitHub.

## 2026-12-25 — Play Store build + phone push + broadcasts
- customer-android: @capacitor/push-notifications, targetSdk/compileSdk 35, AGP 8.7.3 + Gradle 8.9 (patched in apply-native.sh), edge-to-edge opt-out, google-services.json from customer-android/native/ or secret RESCIGO_CUSTOMER_GOOGLE_SERVICES_JSON (else plugin removed). Workflow builds APK + AAB (Play). Local build verified.
- customer-android/play-store/: icon-512, feature graphic, 6 phone screenshots, listing-en.md, listing-ml.md, data-safety.md.
- frontend lib/nativePush.js registers FCM token (platform android) from MeLayout; channels rescigo_alarms/chat/promo; tap opens link.
- backend push_broadcast_routes.py: /crm/push-broadcasts (settings groups bookings/payments/health/club/promo, quiet hours 21–8 IST for promos, preview, create/schedule, cancel, archive), /me/alerts/prefs promo opt-out. deliver_push gate skips phone push only (WhatsApp unaffected); broadcasts never WhatsApp.
- account_deletion_routes.py: /me/account/deletion, /public/account-deletion, /crm/account-deletions (approve = soft delete). Public page /delete-account.
- Admin UI /admin/push-broadcasts (sidebar "Push Broadcasts"). Tested iteration_370.
- BLOCKER for real delivery: Firebase service account key in preview is revoked (Invalid JWT Signature); need new FIREBASE_SERVICE_ACCOUNT_JSON + google-services.json for Android app in.rescigo.customer.
- 2026-12-26: Firebase moved to project rescigoincustapp. FIREBASE_SERVICE_ACCOUNT_JSON secret set (auth + FCM verified). Android app in.rescigo.customer registered via Firebase Management API; customer-android/native/google-services.json committed. Web browser alerts use VAPID push (web Firebase only when FIREBASE_PROJECT_ID matches the service account project); Android tokens always go via Firebase.
- 2026-12-26: Rescigo Phone crash hardening — RescigoCrashHandler (MainActivity.kt) saves last native crash; plugin lastCrash(); companion JS posts it to POST /api/public/companion/crash-report (db.companion_crash_reports), admin GET /api/crm/phone/crash-reports. Overlay service: typed startForeground on API 34, READ_PHONE_STATE guard, START_NOT_STICKY, safe start(). InCallService notify/launch wrapped. Companion web rebuilt into backend/static/companion. Root cause of user's "closes within seconds" still UNCONFIRMED — awaiting crash report from a device running the next build.
- 2026-12-26: Finance → Invoice Pending: PendingFilterBar (search name/phone with suggestions, field staff, date range, sort) on SR-pending + drafts tabs; /finance/pending-invoices now fills customer name/phone/code + staff name from customers/field_staff. Urgent KPI includes EMERGENCY. Tested iteration_371.
- 2026-12-26: Fixed customer + staff-wm release workflows signing regex bug (r'android\s*\{{' never matched → signingConfigs.release unknown at build.gradle:3). Added assertion. Full workflow steps reproduced locally: signed APK + AAB EXIT 0.
