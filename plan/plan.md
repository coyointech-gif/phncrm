# Prepaid-First Service Requests + Service Partner Marketplace

A gig-partner (part-time field staff) network layered on top of the existing in-house field staff, so prepaid service requests can be auto-dispatched to the nearest available partner — monitored and controllable end-to-end, with a customer experience designed to feel reassuring and premium at every step.

## Who it's for
- **Operations and superadmins** — need a single pane to see every prepaid SR surface at the top of the queue, watch dispatches land on partners, intervene when needed, reconcile earnings and payouts, and never miss a paid customer.
- **In-house field staff** — unchanged flow; they still own non-partner SRs and remain the fallback (in a later phase) when no partner accepts.
- **New: service partners (part-timers)** — a Swiggy/Uber-style audience that goes on-duty, receives nearby job offers, accepts or declines, navigates to the customer, performs the service, submits the bill, and tracks their own earnings.
- **Customers** — the big winners of this plan. The experience gains live tracking, transparent pricing, arrival-OTP verification at the door, favourites, priority-urgent flag, hassle-free rescheduling, and bilingual rating. Nothing about the current flow gets harder.

## Core features and experience

### 1. Prepaid SRs always surface first
- `/operations/service-requests` adds a new default sort rule: prepaid SRs first, by payment time (oldest paid at top). Everything else keeps the current order below.
- Each prepaid SR row shows a bright **PREPAID** badge, the time since payment, and (if under dispatch) a small live status chip — "Finding partner · 00:42", "Partner accepted", "En route".
- A one-click toggle lets ops switch back to the old flat chronological view.
- **Never-miss safeguard:** if a prepaid SR sits in "Awaiting partner" longer than 5 minutes, a loud banner + email + WhatsApp alert goes to the superadmin, and the SR is pinned to the top of the queue regardless of sort.

### 2. SR form — "Open this job to our partners"
- A single checkbox on the SR creation form: **"Also allow authorised service partners to accept this job."**
- Default state is tenant-configurable (either ON or OFF per the admin's choice).
- When ON and the SR is prepaid, dispatch kicks in automatically the moment payment lands.
- When OFF, the SR stays in-house exactly as today.
- A second small field — **Priority: Normal / Urgent (medical)** — lets ops push a job to the top of the dispatch ring with a sharper TTL and a special "URGENT" ribbon on the partner's offer card.
- No extra fields are shown to the customer — it stays simple.

### 3. The partner app (new audience)
A mobile-first portal at `/partner-app` with phone + OTP login (mirrors the current field-staff pattern). Core screens:
- **Duty switch** — big On-Duty / Off-Duty button. On going on-duty, the partner picks today's **active drop location(s)** from the list admin assigned to them, their vehicle, and (optionally) a shift window. Changeable mid-shift.
- **Offer card** — Swiggy-style stacked card showing area + distance + estimated earning in a large number + accept-timer ring. Decline has a short reason picker (traffic, break, out of area, unsafe) so admin can tune dispatch.
- **Active job** — full-bleed map with navigation, the customer's pin, an **Arrival OTP** entry at the door, Start / Pause / Submit Bill / Complete.
- **Earnings** — today / this week / this month / lifetime, with a filterable list and a weekly progress bar toward the soft target.
- **Profile** — rating, strikes, suspensions, compliance notices, and bank/UPI details.
- **Help & SOS** — one tap pulls in the admin control desk; emergency triggers an alert into the superadmin FindGPS alerts strip.
- Only on-duty partners with location permission appear in dispatch (the platform-wide location gate already shipped).

### 4. Dispatch engine (admin-switchable mode)
Three modes, admin picks one at tenant level and can switch any time:
- **Broadcast (default)** — the moment a prepaid, partner-enabled SR fires, every on-duty partner within 5 km gets the offer card simultaneously. First to tap Accept wins; the card vanishes for everyone else.
- **Nearest ring** — the single closest on-duty partner gets the offer (30 s to accept). If declined or ignored, next closest. If the whole 5 km ring is exhausted, the ring expands to 10 km, then 20 km, then 100 km.
- **Fairness round-robin** — within 10 km, the partner with the fewest orders accepted today gets first dibs (60 s per partner). Ties broken by distance. This is the lever for the "every partner ≈ 30 orders a day" target.
- **Smart trip-chaining (automatic)** — if a partner is 90% done with an active job and a new SR comes in within 2 km of their predicted end-point, that partner gets a soft pre-offer so the next trip can start cleanly. Overrides the chosen mode for one chain.

### 5. Pricing, drop locations and partner earnings
- **Multiple drop locations per partner.** Admin assigns a list when onboarding. The partner selects one (or more) at duty start, and can switch mid-shift from the duty screen.
- Nearest-drop logic uses the partner's **currently active drop(s)** — the system picks the closest active drop for distance maths, so a partner never gets routed across the city.
- Admin configures per service type:
  - **Flat base per order** (default ₹100)
  - **Free-included kilometres** (default 5 km)
  - **Per-km rate beyond** (default ₹30/km)
  - **Minimum charge** (default ₹100)
  - **Partner-exclusive extras** (optional: % of package cost added to partner earning for certain services)
- The customer sees a **transparent price breakup** before confirming: service + distance beyond free km + any surcharge − any promo = total. No surprises.

### 6. Service area and part-time staff onboarding
- Admin creates partners with: name, phone, Aadhaar/PAN, bank/UPI, vehicle info, assigned **LSGD(s)**, assigned **drop locations**, and a **serviceable radius** chosen from 5 / 10 / 20 / 50 / 100 km.
- The LSGD + radius combo is a hard filter; offers never reach a partner outside their declared coverage.
- Phase 1 is **admin-invite only** (safer). Phase 2 opens a public `/become-a-partner` self-signup that still routes through admin approval.
- Admin can expire documents (Aadhaar / licence / insurance) with reminders N days before expiry.

### 7. Ratings — both sides, both audiences
- The moment an SR is marked **Completed**, the customer sees a one-tap "How was the service?" screen (1–5 stars + optional one-line comment).
- At the same moment, the partner (or in-house field staff) sees a mirror screen rating the customer (useful for safety / flagging difficult visits).
- Rolling averages are stored on both profiles and shown to admin and to the partner (own profile). Phase 2 opens the rating up to the customer when a partner is proposed.
- A partner rating under 3.5 over the last 20 orders auto-suspends them for admin review.
- Rating applies to **both** in-house field staff and service partners, so the operator has one consistent quality signal across the whole workforce.
- Rating is **mandatory for the customer** to proceed to any next booking (soft-block, dismissible once), and non-blocking but prompted for the partner.

### 8. Customer-friendly extras (the "best UX" layer)
These are small on paper, big in perception:
- **Live ETA that updates** every GPS ping, with a text status: "Partner is 1.3 km away, 4 min". Shown as a sticky bar in the customer app.
- **Arrival OTP at the door.** When the partner reaches the pin, the customer app shows a 4-digit OTP. The partner must type it in to mark "At customer location". This blocks imposters, confirms right-address arrival, and gives both sides a crisp "started" moment.
- **Reschedule instead of cancel.** The cancel sheet always offers "Move to another time" as the first option. Rescheduling keeps the prepayment in the system and skips the fee entirely.
- **Favourite this partner.** After a great service, the customer can tap a heart; the next booking's dispatch gives that partner a 90-second head-start before broadcasting.
- **Priority (Medical/Urgent)** flag — set by ops or by the customer for certain service types. Pushes the SR to the top of the ring with a sharper TTL and a visible URGENT ribbon to partners.
- **Share this trip** — one-tap share link ("my service person is on the way, track them here") valid until the job is marked Complete, no login needed by the recipient.
- **In-app chat (text-only, masked phone)** between the customer and the accepted partner. Full phone-number masking lands in Phase 2 (requires a telephony masking service); Phase 1 uses the existing chat module.
- **Before/after photos** at job completion so the customer always has evidence of what was done (image hosting arrives when the parked Emergent Object Storage task is unblocked; until then photos stay admin-only).
- **Bilingual** rating + status copy (Malayalam + English).

### 9. Partner compliance and abuse controls
A set of automatic reactions so bad behaviour doesn't require a human watching the dashboard:
- **Decline chain** — three rapid declines in a row triggers a 30-minute cooldown where no offers reach that partner. Ten declines in a day triggers a 24-hour suspension; admin can override.
- **Partner cancels after accepting** — one strike, SR instantly re-dispatched to the next eligible partner. Three strikes in 7 days triggers auto-suspension pending admin review.
- **"Phantom accept"** (partner accepts but doesn't move) — if the partner's GPS doesn't make meaningful progress toward the customer within 10 minutes, the SR auto-cancels on them and re-dispatches. Logged as a strike.
- **Low rating** — rolling average under 3.5 over 20 orders → auto-suspend.
- **Phone-dead / signal lost** — admin dashboard shows a "ping stale" chip; one click reassigns the open SR to another partner. The affected partner is auto-set to off-duty, not strike-ed.
- **Admin override** — every suspension is visible in a Partner Compliance tab with a one-click "lift suspension" and a reason log.

### 10. Cancellation handling (admin-configurable, with a 2-minute free window)
- Admin sets, in Settings:
  - **Grace window** (default **120 seconds** from partner's Accept tap)
  - **Acceptance fee** (default **₹20**, paid to the partner on customer cancel after grace)
  - **Cancellation fee** (default **₹100**, retained from refund when customer cancels after partner is en route or on site)
- **Within the grace window:** customer cancel is free; partner cancel is free. No strikes, no fees, full refund (prepaid).
- **After the grace window, customer cancels before the partner starts moving:** acceptance fee goes to partner; rest refunded.
- **After the grace window, partner is en route or on site:** cancellation fee retained; partner is credited the full acceptance + travel component; customer gets the remainder.
- **Partner cancels after grace:** one strike + instant re-dispatch to the next eligible partner.
- **No-show on the customer side** (partner reached, waited the configured wait-time, customer not reachable): a configurable no-show fee goes to the partner; refund processed for the rest.
- Refunds in Phase 1 are **marked as pending in admin** and processed manually (same flow as current Finance reconciliation). Auto-refund rails are a Phase 2 add-on via Razorpay-X.

### 11. If no partner accepts after full escalation (Phase 1)
- The SR goes into an "Awaiting partner" state with a loud alert in `/operations`, on the superadmin FindGPS alerts strip, and (after 5 minutes) via email + WhatsApp to the superadmin.
- Admin can manually assign it to in-house field staff or extend the dispatch radius with one click.
- The customer app offers two options after 2 minutes of searching: **"Wait a bit more"** or **"Refund and reschedule for later"** — both are hassle-free.
- A tenant-level toggle **"Auto-fallback to in-house field staff when partner dispatch fails"** is added but **defaults OFF** per the operator's request — switched on in Phase 2 once part-time rules are stable.

### 12. Earnings, payouts and admin dashboard
- Every completed SR writes a **PartnerEarning** row with base, distance, extras, strike adjustments, and a status (`pending → payable → paid`).
- Partner app's Earnings tab = today / this week / this month / lifetime, with a filterable list and a soft weekly target progress bar.
- Admin dashboard (**/finance/partner-payouts**) has:
  - Totals card: total earned today, outstanding payable, paid this month, average per partner
  - Per-partner table: completed orders, pending earnings, selectable rows, one-click **Mark as Paid** (with mandatory reference note — UPI UTR, cheque number, etc.)
  - Export CSV of any date range
- Phase 1 is **manual payout** (admin processes outside the system and marks paid). Phase 2 adds a weekly auto-UPI payout batch via Razorpay-X (requires the operator's API key at that point).

### 13. Monitoring and control
- `/findgps` already shows every logged-in actor — partners are added as a fully-fledged fourth role with their own colour.
- A new **Dispatch Live** tab in operations shows every in-flight dispatch: SR, offer status (sent / accepted / in progress / completed), partners involved, elapsed time, priority. Admin can force-reassign any SR to a different partner or back in-house with one click.
- **Supply/demand snapshot** (small widget on `/operations`): "You have 12 on-duty partners in LSGD X and 3 open SRs — healthy." Red if demand > supply.
- **Operator daily digest email** at end of day: orders fulfilled, prepaid missed count (goal: 0), average time-to-accept, average time-to-complete, top 3 partners, bottom 3 partners, suspensions in the day.
- All dispatch events, strikes, suspensions, ratings, cancellations and payouts write to the superadmin audit log with reasons.

## User flow

### Customer places a prepaid SR
1. Picks service, (optionally) ticks Urgent, selects a slot (or Instant), sees a **transparent price breakup**, pays.
2. "Finding a service partner near you…" with a bounded 2-minute searcher. After 2 minutes the customer sees **Wait a bit more** or **Refund and reschedule**.
3. Partner accepts → customer sees partner name, photo, rating, masked phone, vehicle, favourite-heart, live ETA, and **Share this trip**.
4. Partner reaches pin → customer app surfaces a 4-digit **Arrival OTP**; partner enters it → status flips to "At your location".
5. Partner starts job → performs → **before/after photos** (when storage lands) → submits bill → marks complete.
6. Customer sees a bilingual 1–5 star rating screen with an optional comment, a heart to favourite the partner, and (Phase 2) a tip option.

### Partner on duty
1. Opens `/partner-app`, grants location (platform-wide gate), picks today's **active drop location(s)** and vehicle, taps **Go on-duty**.
2. Receives an offer card: distance, area, estimated earning, 30/60 s timer, Accept / Decline (with reason).
3. On accept → map opens with navigation to the customer.
4. On arrival → enters the customer's **Arrival OTP** → **Start job** → performs service → **Submit bill** → **Complete**.
5. Rates the customer → earning posts to the Earnings tab with `pending` → `payable` after 24 h grace → `paid` once admin reconciles.
6. Can switch active drop or go off-duty any time (current job finishes first).

### Admin monitoring
1. Opens `/operations/service-requests` — prepaid SRs sit at the top with a PREPAID badge and a live status chip.
2. Clicks a dispatched SR → sees the entire dispatch timeline, partner trail, strikes if any, and a one-click reassign.
3. Opens `/finance/partner-payouts` to review this week's payable, bulk-mark paid with a UTR note.
4. Opens the Partner Compliance tab to see any auto-suspended partners and lift suspensions.
5. `/findgps` shows every on-duty partner, field staff, active customer, and office user on one map.

## UI/UX feel
- **Operations surfaces** stay in the current calm, dense, mission-control aesthetic — the same palette and typography as `/live` and `/findgps`. Prepaid rows get a single warm accent stripe on the left so they read instantly without screaming at the operator.
- **Customer app** adds reassurance surfaces: live-ETA sticky bar in a soft gradient, big partner card with photo + rating + "track" button, a share-trip toast that feels friendly not scary, OTP shown as four large tappable digits a child could read.
- **Partner app** is a mobile-first, high-contrast, driver-partner surface: dark base, bold yellow-green accent for "earning" numbers, big thumb-sized Accept/Decline, a single primary action on each screen, bilingual labels, minimal chrome.
- **Offer cards** are a stacked card: pickup area, distance, estimated earning in a large number, URGENT ribbon when applicable, accept bar at the bottom with a thinning timer ring.
- **Rating screens** are a single sentence and five large tappable stars. Comment optional, single-line. 2-second interaction, not a form.
- **Admin payout and compliance tables** reuse the existing finance-table conventions — dense rows, sticky header, search, CSV export in the top right.

## Implementation phases

### Phase 1 — MVP (built now)
- Prepaid-first sorting + PREPAID badge + live-status chip in operations SR list.
- SR-form "allow partners" checkbox + tenant default + Urgent/Normal priority.
- Partner data model, admin partner CRUD with LSGD, 5/10/20/50/100 km radius, Aadhaar/PAN/bank/UPI/vehicle, document-expiry reminders, approval + suspension status.
- **Multiple drop locations per partner, selected at duty start, switchable mid-shift.**
- `/partner-app` login (phone + OTP), on-duty/off-duty, duty-start chooser (drop + vehicle), offer card with decline reasons, navigation, Arrival OTP, start/complete/bill, earnings view, help/SOS button.
- Dispatch engine with the three modes (Broadcast default; admin can switch), plus automatic trip-chaining.
- Earning formula: flat base + free-km + per-km + minimum + optional package-cost %, admin-configurable per service type.
- **Live ETA to customer, Arrival OTP at the door, Favourite partner, Share this trip, Reschedule instead of cancel, bilingual rating.**
- Transparent price breakup pre-booking.
- Ratings both ways after Completed (field staff included).
- Compliance rules (decline cooldown, strike-on-cancel, phantom-accept auto-cancel, rating floor, stale-ping auto-off-duty), admin-overridable.
- **Admin-configurable cancellation handling** with default 2-minute free grace, ₹20 acceptance fee, ₹100 cancellation fee, no-show fee.
- "Awaiting partner" state → alerts after 5 min; customer gets Wait-or-Refund-and-Reschedule at 2 min. No auto-fallback yet.
- Admin partner-payouts dashboard with manual **Mark as Paid** and CSV export.
- Dispatch Live tab, supply/demand snapshot, operator daily digest email, full audit logging, partners as first-class role on `/findgps`.

### Phase 2 — Automation and openness
- Auto-fallback toggle to in-house field staff when partner dispatch fails.
- Public `/become-a-partner` self-signup page (still admin-approved).
- Weekly auto-UPI payout batch via Razorpay-X (requires Razorpay-X API key).
- Auto-refund rails via Razorpay-X.
- **Phone-number masking** between customer and partner (telephony masking service).
- **WhatsApp notifications** for partner on-the-way + arrival (requires WhatsApp Business API).
- **Woman-safety preference**: customer can request a woman partner (gender tag on partner profile).
- Promo codes + customer-wallet credits for repeat bookings.
- Customer sees proposed partner's rating + photo before accept.
- Partner incentives: bonus brackets for crossing N orders/day, surge pricing in congested zones.
- Partner leave / shift scheduling + planned on-duty windows.
- Demand/supply heatmap for ops.

### Phase 3 — Scale, trust and intelligence
- **SOS button with live-call** to a safety line (telephony integration).
- Trip-share link with emergency contact (customer-facing).
- Fraud detection on dispatches (suspicious decline patterns, GPS spoofing checks, overlapping orders).
- Partner tiering (Bronze/Silver/Gold) driven by rating, orders, reliability — unlocks better dispatch priority and higher per-km rates.
- Customer-facing partner selection ("Choose from these 3 nearby") for premium services.
- **Tipping** at rating time (routed through Razorpay-X).
- **Loyalty points / Rescigo credits** for repeat customers.
- **Micro-insurance per order** for partners (per-trip accident cover).
- Native mobile wrappers for the partner app with background GPS and push notifications.
- Multi-stop / multi-service in one visit.
- Insurance claim exports and regulator compliance reports for the partner workforce.

## Assumptions
- "Partners" is the user-facing name for part-time field staff. Internally they live in a new partner collection distinct from both the office-user table and the in-house field-staff table so audit, pay rules and dispatch rules don't entangle.
- Partner login is phone + OTP at `/partner-app`, same mechanics as the current staff login. No password mode in Phase 1.
- Service area is enforced as **LSGD list + radius band**. Any ping outside the declared coverage is dropped from dispatch (not from the map). Trivandrum LSGDs are the default seeded for Phase 1 testing.
- Dispatch escalation uses the partner's **last known GPS ping** (max 2 minutes old). Partners with stale pings are treated as off-duty for the purpose of that dispatch.
- Only **prepaid** SRs flow through the partner dispatch engine. COD / post-paid SRs stay in the current in-house flow unless the operator later chooses to extend partner dispatch to them.
- The partner earning formula is **per service type**, configured by admin. When unset, a sensible default is applied (base ₹100, 5 free km, ₹30/km beyond, minimum charge ₹100).
- Cancellation grace window, acceptance fee, cancellation fee, and no-show fee are **all admin-configurable** with the defaults listed above; the grace window applies to both customer and partner cancels symmetrically.
- Drop locations are **assigned by admin per partner** (an N-list) and the partner picks the active one(s) at duty start, with the ability to switch mid-shift. Earning distance maths uses the currently active drop(s).
- "30 orders a day per partner" is a soft target used only in the Fairness Round-Robin mode and in the earnings progress bar — not a hard cap.
- Admin can override any auto-suspension, lift any strike, reassign any dispatch, and manually mark any earning as paid, with a mandatory reason/note that lands in audit logs.
- Payouts in Phase 1 are **100% manual** — no API-level money movement is introduced yet. Earnings become `payable` once the SR is Completed and 24 hours of grace have passed (to allow customer disputes); admin then settles outside the system and marks paid with a reference note.
- The Arrival OTP is a 4-digit code generated by the backend on partner-accept, visible only to the customer, consumed by the partner on arrival. Mismatch after three tries prompts a call to admin.
- Favourite partner is a soft dispatch preference (a 90-second head-start on the next booking) — not a hard guarantee, so a sleeping or busy favourite doesn't block the customer.
- Phase 1 chat between customer and partner uses the existing chat module without phone masking. Full masking requires a telephony service (Phase 2).
- Before/after photos at job completion are collected but held admin-only in Phase 1; they become visible to the customer in-app when the parked Emergent Object Storage task is unblocked.
- Rating is mandatory for the customer to proceed to any next booking (soft-block, dismissible once), and non-blocking but prompted for the partner.
- Refunds are flagged in Finance in Phase 1; they are processed in the existing manual refund workflow until Razorpay-X auto-dispersal arrives in Phase 2.
- The existing platform-wide location gate (already shipped) is reused for the partner app — no partner can go on-duty without granting location.
- No new third-party integrations are introduced in Phase 1; everything runs on the existing OTP/SMS, email, and manual-finance rails. Razorpay-X, telephony masking, WhatsApp Business API, and the SOS safety line all enter in later phases, each only after the operator confirms the credentials are in hand.
