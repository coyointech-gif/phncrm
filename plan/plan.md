# Health Services Operations — full plan (v2)

## The pitch
Rescigo's Health arm becomes a full on-demand healthcare marketplace: any citizen can book a doctor / lab / pharmacy / nurse / ambulance from the same customer app, we route it to the right partner, we bill, we settle, we track quality — and we surface the operational picture to the state health department and traffic police in real time. On top of that, the free Daily Care trackers become a growth engine that feeds paid service leads.

Superadmin gets a single **Health Services** command centre in the sidebar. Everything below is a tab inside it, unless flagged otherwise.

---

## Full sub-module map (grouped)

### A · Catalogue & supply-side
1. **Service Catalogue** — every service, subcategory, base price, commission model, home-visit vs partner-clinic, home / clinic / hybrid, whether it needs a licensed pro, active toggle. Seeded set: doctor (GP + specialist), home nursing, physio, home diagnostics, radiology, pharmacy delivery, equipment rental (wheelchair, oxygen concentrator, hospital bed, BiPAP, CPAP, nebuliser), ambulance (BLS + ALS + neonatal + hearse), home vaccination, elder care visits, postnatal, lactation, mental-health counselling, wellness (yoga, dietician), preventive checkup packages, corporate health camps, second-opinion.
2. **Service Providers** — clinics, labs, pharmacies, ambulance operators, individual doctors, nurses, physios, dieticians, ASHAs. KYC docs, licence numbers, live radius, working hours, ratings, commission %, cancellation SLA, escalation contact, bank/UPI for payouts. Blacklist / warning history.
3. **Care Plans / Subscriptions** — bundle multiple services into monthly/annual plans (Elder Care Plus, Pregnancy Journey, Diabetes Manage, Pet Wellness). Auto-billing via wallet or Razorpay recurring.
4. **Pricing Engine** — base price + surge windows + city / distance modifiers + partner-specific overrides + corporate contract rates. Preview any customer's final quote before booking.
5. **Discount & Promo Codes** — first-service, festive, ASHA-referral, corporate, loyalty. Usage caps, expiry, per-customer budget.

### B · Demand-side / customer flow
6. **Health Service Requests (HSR)** — the New → Triaged → Provider assigned → Confirmed → In progress → Completed → Cancelled pipeline. Filters: service, city, urgency, provider, SLA breach, payment status. Bulk actions: assign, reassign, escalate, cancel + refund.
7. **AI Triage / Symptom Router** — customer describes symptoms in chat, LLM classifies into service (self-care / consult / lab / ER / ambulance) using a pre-approved clinical rubric. Every triage decision is logged & auditable.
8. **Prescription → Pharmacy Auto-quote** — customer uploads Rx photo, OCR + drug-master matches into a pharmacy quote for review before dispatch.
9. **Family & Dependents** — one customer login holds profiles for spouse / parents / children / pets. Each profile carries its own history, allergies, chronic conditions, insurance.

### C · Live emergency operations (the flagship)
10. **Ambulance Dispatch Centre** — see the "Ambulance in depth" section below.
11. **Consult & Tele-health Console** — video consult queue per doctor, waiting room, no-show timer, prescription pad (Schedule H aware), lab / follow-up order-out, patient chat during consult.
12. **Diagnostics Fulfilment** — sample-collected → in-lab → report-ready → delivered, courier + phlebotomist tracking.
13. **Pharmacy Fulfilment** — Rx validation → stock check → picking → rider assignment → delivered / COD-reconciled.
14. **Home Nursing / Physio Scheduling** — nurse roster, shift booking, visit-note capture on completion.

### D · Money & compliance
15. **Billing & Invoices** — health-side numbering, GST-ready, wallet / cash / Razorpay / insurance split-tender. Refund & partial-refund flows.
16. **Provider Payouts & Settlements** — daily / weekly runs, commission split, TDS, GST reverse-charge, downloadable statement + Razorpay Route line-items.
17. **Insurance & TPA** — cashless pre-auth → claim submission → reimbursement tracking. Registered TPAs, corporate mediclaim, government scheme (KASP / Karunya) tie-ups.
18. **ABDM / ABHA Integration** — link customer's ABHA (health id), push consult notes / prescriptions / lab reports to their PHR with consent.
19. **Regulatory & Consent Vault** — every prescription, lab report, invoice, claim, imaging file kept per profile with retention rules + expiry alerts. Schedule H / H1 / X prescription drug logs. Patient e-consent capture (procedure, video-consult, data sharing).
20. **Revenue Leakage & Fraud** — matched-payments monitor, duplicate-service catcher, ghost-provider flag, unusual-refund flag, per-provider write-off dashboard.

### E · Quality & safety
21. **SLA & Escalation Matrix** — per service, target response / arrival / turnaround times. Auto-page L1 → L2 → L3 escalation if breached (WhatsApp + in-app + optional SMS).
22. **Adverse-Event Register** — provider-side reporting of any near-miss / harm event, root-cause note, corrective action, closure by medical officer.
23. **Reviews, Ratings & NPS** — post-service rating capture, low-rating auto-tickets, provider leaderboard, blacklist workflow, monthly NPS export.
24. **Training & Certification** — provider training modules, licence renewal calendar, refresher-course reminders, expired-cert auto-pause.
25. **Disaster / Surge Mode** — one-switch mode that widens supply radius, activates reserve providers, disables surge pricing, and pushes situation reports to state health desk (see hierarchy section).

### F · Growth
26. **Corporate & Institutional Accounts** — companies / apartments / co-ops with contract rates, monthly invoicing, employee roster upload.
27. **Referral & Commissions** — ASHAs, community-health-workers, physios and even retail partners earn per completed service. Wallet payout + monthly statement.
28. **Marketing & Funnel** — CAC per channel, service-page views → booking conversion, first-service → repeat funnel, Daily Care → paid-service conversion (see analytics tab).
29. **Notifications & Comms** — WhatsApp templates, in-app push, SMS fall-back. Template library keyed to lifecycle events (booked, provider en route, arrived, completed, receipt, follow-up nudge).

### G · Analytics
30. **Health Services Dashboard** — daily HSRs, revenue, avg response / fulfilment times, top services, top providers, cancellation & no-show rates, SLA breach heatmap, gross-margin per service, wallet-vs-online-vs-cash mix.
31. **Daily Care Usage Analytics** — full detail in its own section below.
32. **Executive KPIs (CEO tab)** — GMV, revenue, contribution margin, unit economics per service, LTV / CAC, MAU, DAU, ambulance response 90th-percentile, hospital-mile served, SLA-breach %, complaint rate, refund rate, growth by segment.

---

## Ambulance in depth (flagship module)

### 1. Fleet & operator setup
- Two ambulance modes coexist: **Rescigo-owned** and **partner-network**. Every ambulance record carries type (BLS / ALS / neonatal / hearse), reg number, driver + EMT-crew, live status, live GPS, current shift, insurance & fitness expiry.
- Hospital & partner hospital list with bed availability (green/amber/red per specialty), ER capability tags.

### 2. Live map
- Real-time map showing every ambulance colour-coded by status: **idle / dispatched / en route to pickup / at pickup / en route to hospital / at hospital / returning / offline**.
- Trip breadcrumbs with **start point** and **end point** clearly pinned; heat-lines show today's routes.
- Filters: city, LSGD, ambulance type, operator, only-active, historical replay for any date.

### 3. Dispatch flow
- Incoming SOS pings (from customer app, public portal, or partner hospital) land in a dispatch queue.
- Operator sees nearest 5 ambulances by ETA, selects one, confirms → driver gets FCM push + patient details + destination hospital.
- SLA clock starts. Any breach pings the on-call medical officer.
- Every state change writes to an immutable trip-log (for audits / insurance / court cases).

### 4. Public / citizen registration & portal
- **Separate public sign-up** (no need to be a Rescigo Health customer). Sign up with phone OTP + basic emergency profile (blood group, allergies, existing conditions, ICE contacts).
- Once signed up, a citizen can:
  - See **nearby moving ambulances** on a live map (blurred to the nearest 300 m for privacy — see below).
  - See **trip start and end pins** for completed public trips near them (helps traffic movement awareness).
  - Raise an SOS in one tap → auto-shares location + emergency profile → nearest ambulance auto-suggested.
  - Save frequent addresses (home / parent's home / office).
  - View a "personal ambulance history" — every trip they raised or that arrived for their family.

### 5. Hierarchy of visibility (share with state health & traffic police)
Five permission tiers, each sees more than the last:
1. **Public citizen** — anonymised live density (heat-blob), no vehicle IDs, no patient info, only "N ambulances active nearby, average ETA X min".
2. **Registered public user** — precise nearby ambulance locations (rounded to 300 m), their own trip history, one-tap SOS.
3. **Partner hospital** — full ambulance list assigned to that hospital, incoming ETA, patient triage summary (age / vitals / chief complaint), bed-request status.
4. **District health officer** — every ambulance in the district with vehicle IDs, live status, all SLA breaches in the last 24 h, incident register, disaster-mode toggle for their district.
5. **State health department & traffic police** — statewide roll-up, cross-district movement, SLA-breach heatmap, response-time distribution by district, incident register (read-only for police + write for health), disaster-mode statewide, exports for court / audit / RTI.

Every tier is an entirely separate login flow with its own dashboard. Access is provisioned by superadmin. Audit log records every view.

### 6. Ambulance-specific analytics
- Response time distribution (target vs actual)
- Arrival-to-hospital handover time
- Vehicle-utilisation % per shift
- Driver / EMT performance leaderboard
- Corridor heatmap of most-used routes (for traffic-police coordination)
- Emergency category mix (cardiac / trauma / maternity / paediatric / other)
- Cost per trip, revenue per trip, contribution margin per trip

### 7. Privacy & safety
- Patient names / phone never leak past hospital tier.
- Public map coordinates rounded to 300 m grid; only the crew and dispatcher see exact GPS.
- All video / audio on-trip recording is opt-in and encrypted, wiped after 90 days.
- Every hierarchy escalation writes an audit row.

---

## Daily Care Usage Analytics (expanded)

### What we measure
- **Feature usage matrix** — 15+ trackers: period, PMS log, ovulation, pregnancy kick counter, mother mood, contractions timer, baby vaccine, baby feeding, baby milestone, elder medication, elder vitals (BP / sugar / SpO₂), elder fall-risk log, pet vaccine, pet weight, pet grooming, mood journal, voice journal, water reminder, sleep log, habit goals, community threads.
- Per feature: unique users last 1 / 7 / 30 / 90 days, sessions, avg session length, avg entries per user, longest streak, DAU/MAU, D1 / D7 / D30 retention.

### Slice-and-dice
- **Cohort explorer** by segment (woman / mother / senior / pet-parent / general), age band, LSGD, tenure, wallet tier, plan holder.
- **Feature-adoption matrix** — heatmap of "cohort × feature × usage intensity".
- **Time-of-day heatmap** — when in the day entries happen. Drives push-notification timing.
- **Drop-off funnel** — for multi-step trackers, where users abandon.
- **Retention curves** per feature.
- **Streak leaderboard** — most consistent users per feature (fuel for loyalty rewards).

### Conversion-signal panel (CEO's favourite)
Automatic surfacing of tracker-active users who are ripe for a paid service:
- Pregnancy kick-counter user → antenatal package + home midwife
- Elder on 3+ meds → weekly home nurse
- BP entries trending up → doctor consult
- Overdue baby vaccine → home-vaccine visit
- Overdue pet vaccine → home-vet visit
- 7-day mood-journal red streak → mental-health counselling
- Sleep < 5h for 5 nights → wellness / dietician

Each signal is a workflow — pick a template, one-click enrol into a WhatsApp campaign or drop a task on the CRM tray.

### Product-decision panel
Each tracker row carries: retention flag, complaint count, roadmap chip (e.g. "seniors want fall alert", "pet parents want groomer directory"). Editable, exports to product backlog.

### Exports
CSV for everything, plus a weekly executive PDF and a monthly board-deck slide auto-emailed.

---

## Extras worth calling out
- **PHR (Personal Health Record) exports** — customer can download their full record any time, ABHA-linked.
- **On-call rotation & rostering** — doctors / nurses / phlebotomists shift calendar with automatic auto-assignment respecting max-hours.
- **Inventory & consumables** — surgical bags, oxygen cylinders, kit stock levels per ambulance / clinic.
- **HIS / hospital-system integrations** — hooks for major HIS (eHospital, Insta, Halemind) so consult notes / lab orders push both ways.
- **Field-safety SOS for staff** — nurse on home-visit can hit an SOS button; supervisor pinged with GPS.
- **Green channel** — pre-cleared "high-priority" flag for VIPs / critical corporate clients — bypasses queue but still passes SLA & audit.
- **Data residency** — all Health data stored in India-region MongoDB with encryption-at-rest.

---

## Decisions the user needs to make

1. **First-ship slice.** Big module. Recommendation: **Catalogue + Providers + HSR list + Ambulance (private admin console) + Billing + Daily Care analytics** in wave 1. Public ambulance portal, hierarchy tiers, tele-consult, insurance, settlements, care plans, ABDM, AI triage as later waves. Confirm or reshape.
2. **Ambulance model.** Rescigo-owned fleet with our own drivers, partner-network only, or hybrid? Affects economics, licensing (state ambulance rules), and dispatch UX.
3. **Public ambulance portal & hierarchy tiers.** Confirmed as in scope. Ship in wave 1 or wave 2? MOU with health department needed before we can share their tier — is that already in motion?
4. **Insurance depth.** Full pre-auth / claim / reimbursement, or start with "attach claim ref + upload bill"?
5. **Provider payouts.** Manual for now, or wire **Razorpay Route / RazorpayX** (new merchant onboarding needed)?
6. **Tele-consult video.** Twilio Video / Daily.co / self-hosted Jitsi / WhatsApp-video handoff?
7. **ABDM / ABHA integration.** Ship now (needs Sandbox → M1 → M2 → production certification, several weeks) or later?
8. **AI Triage clinical rubric.** Who signs off the rubric — an internal MO or an external ethics board? Needed before we route customers based on symptoms.
9. **Family accounts.** Ship inside this module or keep as a later customer-app change?
10. **Corporate & Karunya / KASP scheme tie-ups.** In scope? These need onboarding paperwork we can't fully automate.
11. **Data residency.** Confirm MongoDB Atlas India region + encryption-at-rest are acceptable to state health department when we share their tier.

## Assumptions
- Same tenant model. New role-perm namespace `health.*` + separate `ambulance_public.*` for the public portal.
- Health invoices numbered in a separate series from Hygiene.
- Same Razorpay merchant for customer collection; provider payout channel TBD by decision 5.
- Daily Care features already write to a `daily_care_events` collection with (`user_id`, `feature`, `action`, `timestamp`, `meta`). If not, event backfill precedes the analytics tab.
- Live ambulance uses the existing tracking infra (`staff_tracking`) extended with an `ambulance_id`.
- Public map location precision capped to 300 m grid unless the viewer has hospital-tier or higher.
- Every hierarchy tier is audit-logged; audit rows cannot be deleted by anyone below superadmin.


---

# Addendum v3 — Service Partners reuse, OP booking, InstaOP skip-queue, and the Happiness arm

## 1 · How the existing Service Partners fits in
Administration → Service Partners already stores partners in three categories: **Retail / Health / Delivery**, each with logins, KYC, taxonomy, service radius, working hours, ratings.

Plan: **reuse it, don't fork it.** The new Health Services module simply presents the `health` slice of that same collection with a couple of health-specific extras layered on:

- Adds fields: medical council reg no, PAN of doctor-in-charge, clinic accreditation (NABH / NABL), Schedule H drug licence, ambulance permit if applicable, empanelled TPAs, empanelment with government schemes (KASP / Karunya).
- Adds catalogue mapping: each health partner declares which entries from the Service Catalogue they can fulfil, at what price, in what radius.
- Adds queue-config: OP-doctor list, available slots, avg service time, max walk-ins / hour (drives OP booking + InstaOP).
- Adds ratings-history tab that pulls from the new Reviews & NPS module.

No new collection. `service_partners` gets `health_profile` and `catalogue_bindings` sub-docs. Retail / Delivery partners stay untouched.

## 2 · OP Appointment Booking (hospital / clinic / doctor)
Yes — add as sub-module **A.6 · OP Appointments** (fits under Catalogue & supply-side).

Scope:
- Each health partner can publish a **schedule**: doctors, chambers, days, slot length (5 / 10 / 15 min), max concurrent slots, buffer time, holiday overrides.
- Customer app shows: doctor cards → next-available-slot → 3 upcoming days → book. Filters by specialty, gender, language, distance, price, rating.
- Booking creates an HSR of type `op_appointment` with slot & doctor pinned. Rescheduling and cancellation windows configurable per partner.
- Physical queue: partner desk can check-in the patient on arrival (mobile web / kiosk), which starts a live queue counter visible in the customer app ("You are 3rd, ~14 min away").
- On completion the doctor issues an e-Rx (Schedule H aware) that flows into the Prescription vault + optional pharmacy auto-quote.
- Analytics: booking-to-arrival ratio, no-show rate, avg consult time, patient-per-hour, revenue per doctor / clinic, repeat-consult rate.

## 3 · InstaOP — priority skip-the-queue ticket
Great idea — add as **A.7 · InstaOP Priority Booking**. Ethical + revenue-friendly if we design it carefully.

Product design:
- On the OP booking screen, next to the normal free slot list, a **⚡ InstaOP** option: fixed **priority fee** (say ₹99 / ₹149 / ₹249 tiered by specialty / hospital) that guarantees:
  - Next available slot within a hard cap (e.g. 20 min from arrival)
  - **Position 1** in the live queue on arrival check-in
  - SMS + push when the patient before you is called
  - Optional dedicated seat area at the clinic if the partner has one
- Per-clinic **daily InstaOP cap** (e.g. max 3 slots / hour / doctor) so we don't starve regular bookings — protects goodwill and avoids regulatory backlash.
- Auto **surge lock**: InstaOP disabled after N slots sold in a window so revenue-hungry clinics can't flip every slot to priority.
- **Refund SLA**: if we can't fit the patient inside the cap, InstaOP fee is auto-refunded to wallet + a ₹50 apology credit.
- **Rev-share**: split the priority fee 60/40 or 50/50 with the clinic — configurable per partner. Statement lands in the settlement module.
- **Ethical framing**: the customer app labels it *"Priority appointment · fastest slot"*, never *"Skip the queue"*. Doctors love this because we surface a revenue lever without them having to run their own tiered pricing.
- **Emergency exception**: any patient at the same clinic flagged as `emergency` by the desk automatically leapfrogs InstaOP — the moral high ground is protected.
- **Corporate & VIP variant**: corporate health accounts can pre-buy an InstaOP allowance for their employees. Ties into module 26 (Corporate accounts).
- **Governance**: super-admin sees an "InstaOP fairness dashboard" — average wait for free-tier vs priority patients, refund count, complaint count. If a clinic's fairness score drops below a threshold, InstaOP is auto-paused for them.

Risks to raise now:
- Medical Council of India frowns on advertisements of "paid priority". We must present it as **service premium**, not medical premium — reception & seating and app slot, never medical care itself.
- Insurance-cashless customers cannot be pushed into a paid priority tier per most TPA contracts — needs explicit exclusion when the visit is being billed to insurance.

## 4 · Happiness — future customer-app arm (heads-up)
Great strategic move. Plan the architecture now so we don't paint ourselves into a corner.

Vision: **Rescigo becomes the one-stop app for a household — Hygiene, Health, and Happiness.** Same login, same wallet, same partners collection, three lifestyle destinations.

Happiness catalogue seed (for later):
- Kids events (birthdays, first-birthday, baby-shower, kids-party planning)
- Cakes & desserts (partner bakeries with slot delivery)
- Baby-sitting & short-term child care (background-verified sitters)
- Home celebrations (anniversaries, house-warming, festival kits)
- Photography (family / newborn / event)
- Party rentals (bouncy castles, decorators)
- Adventure experiences for kids (art class, karate trial, robotics)
- Elder happiness (birthdays, get-togethers, day-outs)

What today's plan should already reflect so the future Happiness arm plugs in cleanly:
- **Catalogue & Providers are ARM-tagged from day one.** Add an `arm` field (`hygiene | health | happiness`) to `service_partners` and to a shared `services_catalogue` collection. Same reason we already separate `health.*` role-perms — repeat with `happiness.*`.
- **Sidebar architecture** — build a "Business Line" switcher at the top of superadmin (Hygiene · Health · Happiness · Wallet · CRM) so each arm is its own top-level command centre, sharing customers, wallet, partners, notifications underneath.
- **Customer app bottom-nav rework** — plan today for three primary tabs (**Home · Hygiene · Health**) with **Happiness** added later as a fourth or slotted inside the Home dashboard as a big card row. Design a colour system per arm now: Hygiene teal, Health red, Happiness sunshine yellow.
- **Wallet & billing** — no per-arm silos. One wallet, one invoice series *per arm*, one customer profile. Reports slice by arm.
- **Shared modules** — Wallet, Chat/CRM, Reviews, Referrals, Family & Dependents, Corporate accounts, Notifications, AI Triage / Concierge, InstaOP-like priority tickets (rename to **InstaBook** so it works for a hospital OP or a birthday-cake same-day rush) — all three arms use them.
- **Verification & compliance** — Happiness partners need background checks (especially baby-sitters — ID, police clearance, references). We add a **Trust & Verification vault** module now that covers Health licences + future Happiness sitter checks + Hygiene worker IDs.
- **Analytics roll-up** — Executive KPIs tab already planned; extend it later to slice by arm (GMV per arm, cross-arm customers, share-of-wallet).

Net effect: **almost nothing extra today, huge time saved later.** Only cost is adding an `arm` field on Catalogue + Partners + Invoice-series, and drafting the Business-Line switcher pattern in the superadmin shell.

## Updated decisions (append)

12. **Service Partners reuse.** Confirmed: extend the existing `service_partners` with `health_profile` + `catalogue_bindings`. No forked collection. Retail / Delivery untouched.
13. **OP Appointments in scope.** Wave 1 or wave 2? Recommend wave 1 (large volume driver + feeds InstaOP).
14. **InstaOP.**
    - Priority-fee tiers (₹99 / ₹149 / ₹249) — sign off?
    - Daily cap per doctor / hour — 3 slots ok as default?
    - Rev-share split with clinic (60/40 or 50/50)?
    - Public label: *"Priority appointment"* vs *"InstaOP"* — pick one.
    - Confirm insurance-cashless visits are excluded.
    - Confirm fairness auto-pause threshold (e.g. free-tier wait > 3× priority wait for 7 days).
15. **Happiness arm heads-up.** Confirm: we ARM-tag catalogue + partners from day one, add the Business-Line switcher, draft colour system. No Happiness features shipped now — just architecture readiness.
16. **Trust & Verification vault.** Green-light the shared module now (Health licences today, Happiness sitters tomorrow, Hygiene IDs already scattered).
17. **InstaBook (renamed InstaOP that also works for future arms).** Ship the primitive as a generic "priority booking" system rather than a health-only feature? Recommended yes — very small extra effort.

## Additional assumptions (append)
- `service_partners` gains an `arm` enum (`hygiene | health | happiness`), defaulting `retail / delivery` slice to `hygiene` for existing rows during a one-time backfill.
- Services catalogue is a single new `services_catalogue` collection also arm-tagged, superseding scattered health/hygiene service constants over time.
- Invoice series: one prefix per arm — `INV-HY-…`, `INV-HL-…`, `INV-HP-…`.
- InstaOP fee is captured up-front (Razorpay / wallet) at booking; if refunded, goes back to the same instrument.
- OP-appointment slot booking is optimistic-locked at the partner-slot level so two customers can't double-book the same slot.

---

# Addendum v4 — AirQ · Air Rescue (Uber-for-air-ambulance + drones + pad infrastructure)

## The vision
**AirQ** = Rescigo's aerial arm. Same operating model as our ground Ambulance module, one layer up in the air:
- Anyone (customer, hospital, district health officer, corporate) requests aerial evacuation or aerial pharmacy delivery.
- We route it to the nearest certified helicopter / fixed-wing / seaplane / medical drone / pharma drone.
- We orchestrate the pickup pad, destination pad, weather / no-fly checks, ATC coordination, hospital handshake, billing, insurance claim, and post-flight audit.
- We share live status with civil aviation, DGCA, disaster-management and defence liaison tiers.
- Long-term moat: we **own the pad-and-corridor infrastructure** — inspected helipads, certified dronepads, weather stations, air-corridor SLAs. Whoever owns the pads owns the network.

If ground-ambulance is our 10 km moat, **AirQ is our 500 km moat.**

---

## AirQ sub-modules (mirror of Ambulance, aerial-flavoured)

### 1. Air Fleet & Operators
- **Aircraft types**: rotorcraft (single/twin-engine helicopter, air-ambulance-configured), fixed-wing (King Air, Pilatus, Beech), amphibious/seaplane (for backwaters + islands + Lakshadweep + island evacuations), **medical drones** (patient sample / organ / small-payload heavy-lift), **pharma drones** (last-mile Rx delivery).
- Operators: enrolled with **DGCA operating permit**, non-scheduled operator permit (NSOP), medevac configuration certificate, medical crew (flight-nurse + flight-doctor + paramedic), aircraft health & maintenance logs, insurance cover, last-flight-hour meter.
- Live status per aircraft: **Idle · Dispatched · Loading · Airborne (outbound) · At destination · Airborne (return) · Grounded (weather / MX / crew-rest)**.
- Crew roster with duty-time limits (FDTL rules) auto-enforced — an over-hours crew is locked out of assignment.

### 2. Pad Infrastructure Registry
This is the moat. Two tiers:

**A · Helipads**
- Hospital-top helipads, ground helipads, temporary event helipads, private-owner helipads, forest/mountain LZs (landing zones).
- Each pad carries: geo, elevation, obstacle map, load capacity, night-lighting, refuel availability, on-call fire crew, ambulance access to hospital, owner + operator, permit copy, last inspection date, expiry, live weather station id.
- Rescigo runs an **inspection & certification workflow** — assign a certified inspector, checklist, photo evidence, sign-off, expiry, renewal reminders.

**B · Dronepads**
- Certified take-off/landing pads for medical / pharma drones. Typically hospital rooftops, PHC / CHC rooftops, pharmacy hubs, corporate campuses, apartment societies with a rooftop lease.
- Each dronepad: geo, size class (S/M/L for payload), power for battery-swap or charging station, secure box for handoff, camera for evidence, wind sensor, Rescigo Trust Score.
- Rescigo goes further: **partner-with-us to install a dronepad kit** (rooftop mat + battery-swap cube + camera + wind-sensor) — recurring lease + per-flight fee for the pad-owner. This is where the infrastructure moat is built.
- **Corridor licensing** — Rescigo can pre-file green corridors between frequently used pad pairs (hub → hospital) with DGCA / Digital Sky, so any AirQ mission on that corridor gets fast ATC clearance.

### 3. Air Dispatch Centre
- Incoming missions: **Medical evacuation** (patient), **Organ / sample / blood transport** (time-critical cargo), **Pharma delivery** (routine last-mile Rx), **Disaster / relief** (state-declared).
- Operator picks nearest suitable aircraft based on payload, range, weather, crew availability, and destination-pad availability.
- **Pre-flight auto-checks**: weather window (rain, wind, gusts, cloud ceiling), NOTAMs, no-fly zones (Digital Sky), fuel/battery range vs distance, crew FDTL, aircraft airworthiness. Any red-flag halts dispatch pending manual override.
- **ATC handoff card** — auto-generated flight plan with call-sign, corridor, pickup + drop pad, ETA — pushed to the operator's flight-ops for filing.
- Every state change writes to an immutable mission-log (evidence for insurance, DGCA, court).

### 4. Live Sky Map
- Real-time map showing every AirQ asset colour-coded by status: idle · dispatched · airborne · landed · grounded.
- **Trip breadcrumbs** with take-off pad + landing pad clearly pinned; heat-lines show today's routes.
- **Overlays**: no-fly zones, restricted airspace, active NOTAMs, weather cells, air corridors, other AirQ traffic, ground ambulance rendezvous points.
- Historical replay (any date), 3-D altitude view, dot-per-second telemetry.

### 5. Public / citizen access (AirQ)
Same registration flow as the ground ambulance public portal, extended:
- Nearby AirQ activity visible on the customer map (anonymised).
- Citizens (or their family) can raise an **AirQ evacuation request** from the customer app for out-of-reach / islands / hill / accident sites. Goes into the same dispatch queue with an urgency flag.
- Post-flight, citizen sees their own mission history and downloadable receipt + insurance-ready invoice.

### 6. Aviation-hierarchy tier (share with civil aviation, DGCA, disaster mgmt, defence liaison)
Adds three tiers on top of the ground-ambulance hierarchy (which stops at state health + traffic police):

6. **Airport / ATC / Digital Sky operator** — read-only view of live AirQ flights in their FIR, with call-signs, corridors, ETAs, transponder codes.
7. **DGCA / civil aviation ministry** — same statewide/nationwide view + operator compliance dashboard (permit validity, incidents, FDTL breaches, airworthiness).
8. **State Disaster Management Authority / SDRF / NDRF / defence liaison** — mission-log stream + one-click "enlist AirQ for a state-declared disaster" that widens supply, waives commissions, and pushes situation reports to a shared war-room view.

Every tier audit-logged, immutable, RTI-ready.

### 7. Drone-first Pharmacy Delivery
- **Mode**: BVLOS (Beyond Visual Line of Sight) for hub → dronepad; VLOS + winch-drop or ground-bot last-mile in dense urban.
- **Norms & guard-rails** (India-specific, current):
  - **Drone Rules 2021** compliance (green / yellow / red zones on Digital Sky).
  - **Type-certified drone** (DGCA-approved).
  - **Remote Pilot Certificate** for the pilot; multi-drone-per-pilot allowed under new BVLOS norms.
  - Payload cap per class (S ≤ 2 kg, M ≤ 25 kg, L ≤ 150 kg — set by DGCA class).
  - **Scheduled drug rules**: Schedule H / H1 / X still need a valid Rx + a licensed pharmacist to dispatch — pharmacy attestation is captured in the mission-log.
  - **Cold-chain box** for insulin / vaccines with in-transit temperature log.
- **Use cases we open up**: ultra-fast Rx to remote / hill areas, tele-consult → drone-drop of first-dose Rx, blood/organ transport between hospitals, PHC-to-district-hospital sample runs, disaster kits.
- **Ultra-fast delivery pivot**: same primitives (dronepads + hub + BVLOS corridor) can be re-used for corporate courier, retail e-com, food. Rescigo becomes an aerial-logistics network **whose day job is life-saving** — the ethical foundation makes regulator conversations easier.

### 8. Insurance Bridge & Insurer Dashboard
- **Insurer tier login** (analogous to hospital tier): a dashboard for each insurer that lists AirQ missions billable to them — mission summary, cost breakdown, clinical justification, hospital destination, itemised invoice, supporting documents (pre-auth, mission-log, patient consent, doctor's note).
- **Cashless pre-auth workflow** — hospital raises a request, AirQ + destination-hospital cost estimate goes to insurer, insurer approves / partials / declines within an SLA clock.
- **Auto-claim submission** — after mission completion, we bundle the mission-log + invoice + medical justification + pilot & aircraft credentials into the claim packet and submit through the insurer's API / portal / email.
- **Claim status tracker** — sync-back status per claim (submitted / queried / approved / rejected / paid). Analytics: avg claim-cycle time, rejection reasons, insurer scorecard.
- **Reinsurance / catastrophe cover** — an aggregate cover for AirQ operators, monthly premium calc dashboard.

### 9. AirQ Billing
- Cost model: base call-out + per-nautical-mile + per-minute-on-ground + medical-team + oxygen/consumables + destination-pad landing fee + weather surcharge.
- Split-tender: insurance + patient co-pay + wallet + Razorpay + corporate account + state-declared-disaster waiver.
- Automatic itemised invoice at mission-close; a copy pushed to the insurer tier.

### 10. AirQ SLA, Safety & Compliance
- SLA clocks: request → wheels-up, wheels-up → pickup, pickup → destination.
- **Safety-of-flight** register: every incident, near-miss, hard-landing, mechanical, weather-abort — logged with root cause + corrective action.
- **Compliance vault**: DGCA permits, insurance covers, airworthiness certificates, FDTL logs, medical crew licences — all with expiry alerts.
- **Auto-grounding rule**: any red-flag on compliance → aircraft is auto-locked-out of the dispatch pool until re-cleared.

### 11. AirQ Analytics
- Response-time distribution (request → wheels-up), on-ground-to-hospital handover time, mission utilisation %.
- Corridor heat-map of most-used air routes (basis for pre-filed corridor licensing).
- Missions-by-category mix (medical evac / organ / pharma / disaster / other).
- Payload utilisation for drones (grams per battery-cycle → key for unit economics).
- Cost per mission, revenue per mission, contribution margin per mission, insurer-mix per mission.
- **Pad-network health**: pad uptime, weather-station uptime, inspection compliance, per-pad revenue.

---

## Long-term strategic moves

- **Own the pad grid, not the aircraft.** Rescigo can rent aircraft time; the winner in aerial logistics owns the certified pad grid + weather + power + legal-corridor bundle. Every hospital rooftop and PHC rooftop we onboard is a **long-lived asset** — competitors can't overnight-replicate 5,000 certified pads.
- **Green-corridor land-grab.** Pre-file corridor licences NOW between hub pairs; even if we don't fly them daily, having the DGCA licence is a soft-monopoly on that lane.
- **State-partnership play.** Offer states a **subsidised AirQ + PHC dronepad kit** in exchange for exclusive medical-drone rights in their airspace for X years. State gets modern emergency response; we get a locked-in operating theatre.
- **Insurer stickiness.** Insurers who plug into our claim-bridge don't just settle claims — they get a data pipe on aerial-medical utilisation which no one else has. We become their **default AirQ provider** for their cashless network.
- **Ultra-fast delivery arm.** Once the pad + corridor + drone-fleet is in place for medical, retail and food delivery become a keystroke away. Rescigo pivots from "on-demand family care" to "on-demand aerial network for anything up to N kg" — and the medical foundation gives us permission-to-operate no plain courier has.

---

## Risks and hard realities (to raise now, not later)
- **Regulator sensitivity** — a live public map of aircraft locations may touch security laws; must be built with a **selective-declassification model** (public sees anonymised; hospital tier sees corridor + ETA; only DGCA + defence tier sees exact live). Legal opinion needed before public launch.
- **Insurance risk** — one air-ambulance crash can financially wipe out a young company. We must be a **marketplace, not an operator** in early years — insurance rides on the operator's cover, not ours; our exposure is capped to platform-liability.
- **Drone airspace politics** — most Indian metros are in red / yellow Digital Sky zones. First wave of drone pharma delivery will be **tier-2/3 cities + rural PHCs + hospital-campus intra-flights** — commercially attractive **and** regulator-friendly.
- **Pilot & FDTL supply** — flight nurses + flight doctors are a scarce resource. We may need to run **AirQ Academy** (training arm) later to solve supply.
- **Weather is a real product killer** — planned uptime for monsoon-months in Kerala / coastal India will be low. Cost-model must assume 60-70% weather-availability, not 95%+.
- **Cross-border / interstate ATC** — different FIRs, different clearances, longer flight-plan filing. Interstate transfers need a state-transfer add-on flow in the mission planner.

---

## What today's Health plan must already reflect (so AirQ plugs in later)
- The **hierarchy-of-visibility framework** planned for ground ambulance is extended by three tiers (ATC / DGCA / SDMA). Build the tiering as **data-driven** (permission matrix rows), not hard-coded, so adding tiers is config, not code.
- **Service Catalogue's `arm` enum** stays, but a new **modality field** is added on the Ambulance catalogue: `ground | air`. Same collection, one extra field.
- **Provider registry (`service_partners`)** gains an **aviation profile** sub-doc for AirQ operators (permits, aircraft, crew, FDTL).
- **Pad registry** is a new collection `pads` (helipads + dronepads) — but structured similarly to `service_partners` with inspection-workflow and geo indexing.
- **Trust & Verification vault** already planned is extended to hold DGCA permits, FDTL logs, airworthiness certs, pilot licences.
- **Ultra-fast delivery module** — build ground InstaBook now as a generic priority-booking primitive; when AirQ opens, the same primitive powers priority drone delivery.

---

## Decisions to add (18–25)

18. **AirQ in roadmap.** Recommend positioning as **Wave 3** (after Health wave 1 + Public ambulance portal wave 2). Confirm or move earlier.
19. **Marketplace vs operator.** Marketplace-only in year 1 (recommended, caps liability), or own-fleet from day one?
20. **Pad ownership model.** Rescigo-financed dronepad kits leased back to pad-owners, revenue-share on flights, or pure enrollment?
21. **Corridor licensing.** File pre-emptive corridor licences with DGCA now for top 20 predicted hub pairs?
22. **Drone pharma priority zones.** Confirm first-wave zones — tier-2/3 cities + rural PHCs + hospital-campus intra-flights first (regulator-friendly). Metros later.
23. **State partnership pursuit.** Which state first? (Kerala's LSGD network + island geography make it a natural start.)
24. **Insurer bridge scope.** Cashless pre-auth + auto-claim submission in the first AirQ ship, or start with mission-log + itemised invoice PDF and let insurers file manually?
25. **AirQ Academy.** Green-light a training vertical from day one (a moat + a P&L line), or wait until fleet + pilot supply becomes a bottleneck?

## Assumptions to add
- New `pads` collection (helipads + dronepads) with inspection-workflow, expiry alerts, and geo index.
- `service_partners.aviation_profile` sub-doc for AirQ operators.
- Ambulance catalogue row gains a `modality` field (`ground | air`) and a `sub_modality` (rotorcraft / fixed-wing / seaplane / medical-drone / pharma-drone).
- Hierarchy tier model is data-driven (`visibility_tiers` collection), so adding ATC / DGCA / SDMA / defence tiers later is config-only.
- Live-map location precision defaults to anonymised for public, corridor + ETA for hospital, exact for DGCA / defence — same 300 m grid pattern extended to aerial.
- AirQ invoices reuse Health invoice-series `INV-HL-…` with an **AirQ prefix suffix** `INV-HL-AQ-…` to keep P&L clean.
- InstaBook primitive (built for OP + cakes) is reused as the priority-lane for drone pharma delivery.

---

# Addendum v5 — Compliance stack (ISO 27001 · HIPAA · CDSCO · DPDP) and the "is this too big?" question

## Short answer to the size question
**No, it is not too big. It is deliberately deep.** The app already has:
- multi-tenant / multi-role backend, a wallet ledger, notification system, staff tracking, an AI-triage CRM, in-app + WhatsApp + FCM comms, Razorpay-integrated payments, and Capacitor mobile builds.

Everything discussed after that — Health module, AirQ, InstaOP, Happiness — is a **catalogue-and-operations expansion**, not a rebuild. The moat comes from *depth per module*, not from module count. The right guard-rail is not to shrink the vision; it is to **ship in tight waves**, and to **carry compliance from wave 1** so we never have to unwind the data model to fit a regulation later.

The single biggest risk of a big app is not size — it is **retrofitting compliance after launch**. So we bake it in now.

---

## Applicable compliance regimes

| Regime | Who says so | What it governs | Where it bites Rescigo |
|---|---|---|---|
| **DPDP Act 2023 (India)** | MeitY | Personal data of Indian residents — consent, notice, rights, breach notification, DPO for Significant Data Fiduciary | Every module — customers, staff, providers, dependents, children, elders, pets (owner) |
| **CDSCO** | Central Drugs Standard Control Organisation, MoHFW | Drugs & cosmetics, e-pharmacy, Schedule H/H1/X, cold chain, medical devices, drug recall | Pharmacy Fulfilment, Prescription Vault, Rx OCR, Cold-chain drone box, Equipment rental (medical devices) |
| **HIPAA** | US HHS | US-person Protected Health Information (PHI): privacy, security, breach notification, BAAs | Only if we serve US patients / partner with US insurers / operate cross-border. Aspirational for **signalling to global insurers and corporate clients**. |
| **ISO/IEC 27001:2022** | International (BIS-aligned in India) | Information Security Management System — 93 Annex A controls, risk register, ISMS scope, internal audit, management review, certification audit | Whole company; certification takes ~6-9 months and unlocks enterprise deals |

**Rescigo-relevant "cousin" standards to earmark for later:**
- **ISO/IEC 27701** — Privacy Information Management System, adds DPDP-friendly controls on top of 27001.
- **SOC 2 Type II** — service-org controls; often required by US enterprise customers.
- **NABH digital-health information standards** — hospital tie-up prerequisite in India.
- **ABDM Milestones** — Sandbox → M1 → M2 → M3 for ABHA / EHR interoperability (already flagged in Health plan).
- **CERT-In directives** — 6-hour breach reporting, VPN logs, ledger of activity for 180 days.
- **RBI PA-PG rules** — if we ever hold customer wallet balance in escrow-like ways.

---

## New Superadmin sub-module: **Compliance & Governance Centre**

One dedicated command centre for the risk / privacy / drug-compliance officer. Sits alongside Wallet and CRM.

Tabs:

### 1. ISMS Cockpit (ISO 27001)
- Scope statement, Statement of Applicability (93 Annex A controls), asset register, risk register with treatment plan, evidence library, internal-audit calendar, management-review minutes, non-conformity tracker, corrective-action log.
- Auto-collected evidence hooks: user access reviews, backup-restore drill logs, VPN + admin-console access logs, change-management PRs, incident postmortems.
- Certification-readiness score.

### 2. Privacy Console (DPDP + 27701 + HIPAA-ready)
- **Consent register** — every consent (service, marketing, data-share with insurer, child assent, video-consult recording, cold-chain drone footage) captured, versioned, revocable, exportable.
- **Data Principal Rights portal** — self-service page for a customer to raise: access, correction, erasure, portability, grievance. 30-day SLA clock per DPDP; auto-routing to DPO.
- **DPIA (Data Protection Impact Assessment) template** — one per new module before launch.
- **RoPA (Record of Processing Activities)** — auto-populated from module catalogue.
- **Data-subject notice pack** — versioned privacy notice, T&Cs, cookie policy, child consent flow (age-gate + parental consent for <18).
- **Cross-border transfer log** — every third-party (Razorpay, WhatsApp, Emergent LLM, Twilio, Daily.co, HIS partners, insurers).
- **Breach register + notification workflow** — 72 h to Data Protection Board (DPDP) + 60 days to affected principals (HIPAA-aligned); pre-drafted templates.
- **DPO desk** — assignment, escalation SLAs, correspondence log.

### 3. Drug Compliance (CDSCO)
- Drug licence vault (Form 20 / 20A / 20B / 21B) per pharmacy partner with expiry alerts and auto-pause if expired.
- **Registered pharmacist attestation** per dispatch — pharmacist ID captured on every Rx approval (matches CDSCO e-pharmacy draft rules).
- **Prescription retention** — 2 years online + immutable archive; original prescription image, dispatch note, pharmacist ID.
- **Schedule H / H1 / X handler** — H1 requires a physical Rx with prescriber details; register auto-flags missing fields, blocks dispatch until complete.
- **Cold-chain temperature log** — for vaccines, insulin, biologicals; sensor stream stored with the shipment record; excursion alert triggers auto-quarantine.
- **Drug recall SOP** — one-click bulk-recall by batch/lot; auto-notify affected customers + return-and-refund workflow.
- **Adverse drug event** — customer or clinician report → routes to medical officer → files with CDSCO / IPC PvPI as needed.
- **Medical device rentals** — device registration under CDSCO Medical Devices Rules 2017, maintenance & calibration log, expiry.

### 4. HIPAA (if / when we court US business)
- Not needed for India-only ops. **When we go for US insurer bridges, US corporate wellness deals, or US telehealth**, this tab flips on.
- **Business Associate Agreements (BAAs)** repository (with Emergent LLM, Twilio, etc.). Any third-party without a BAA is blocked from touching PHI when HIPAA mode is on.
- **PHI encryption evidence** — TLS 1.2+, AES-256-at-rest, key rotation, KMS attestations.
- **Access log 6-year retention** — audit trail every read of any PHI record.
- **Breach notification pack** — 60-day rule, HHS + affected individuals + press if > 500 records.

### 5. Audit & Evidence Lake
- Every user action on customer, prescription, wallet, insurance-claim, ambulance-dispatch, drone-mission — append-only audit log with signed hash (tamper-evident).
- Retention rules per data class (Rx 2 y, mission-log 7 y, invoice 8 y, EHR 3 y, wallet ledger 8 y, HIPAA 6 y).
- One-click evidence pack for any auditor / inspector / DPO request.

### 6. Compliance Scorecard
- Rolls up: ISMS readiness %, DPDP obligations met, DPO SLA compliance, CDSCO licence-expiry health, breach count, BAA coverage, encryption coverage, backup-restore drill freshness.
- Board-ready one-page monthly.

---

## What we bake into Wave 1 so we do not retrofit later

Even if certification comes later, the **data model + logging** must be right from day one.

### Data-model requirements from now on
- Every collection storing personal / health data has: `owner_user_id`, `data_class` (personal | sensitive | health | financial | special-category), `retention_days`, `deleted_at` (soft-delete), `consent_ref` (foreign key to consent register).
- Every access to a `data_class in (sensitive, health, financial)` document goes through a helper that writes an **immutable access-log row** (viewer_id, purpose, timestamp, hash).
- All prescription / Rx / lab-report / imaging blobs live in an **encrypted object store** (per-object AES-256 with KMS key), never in Mongo Base64.
- **Hard delete workflow** — DPDP erasure request purges the record from primary + object store + backups (backup-tag rewrite), and writes a tombstone.
- **Consent versioning** — every new privacy-notice version has a version id; the consent row stores which version was accepted; migration flow re-prompts on version bump.

### Infra requirements from now on
- **India data residency** — MongoDB Atlas Mumbai / GCP Mumbai (or a State-cloud where required for gov-tier data). No storage of Indian PII outside India.
- **Encryption in transit & at rest** — TLS 1.2+ everywhere, AES-256 at rest, KMS-backed keys.
- **Secrets management** — no secrets in env files at rest; central vault (Emergent secret store or AWS/GCP KMS). Rotation policy per class.
- **Backup & DR** — daily encrypted backup, weekly restore drill, RPO ≤ 24 h, RTO ≤ 4 h for critical services (ambulance, wallet, Rx).
- **Access control** — RBAC (already present) + **Attribute-Based Access Control** on data-class + purpose. Everyone who touches health data has a documented **least-privilege** justification.
- **Logging** — CERT-In compliant retention (180 days of system logs, VPN, admin actions).
- **SDLC** — every PR gets: dep-scan (SCA), static analysis (SAST), secrets scan, container scan; release gate blocks on high-severity CVEs.
- **Third-party register** — every SaaS / API we integrate is logged with data-fields shared, purpose, DPA / BAA copy, residency, breach history.

### Product surfaces we must ship
- Customer-app **consent screens** at every data-collection touchpoint (registration, service booking, video-consult, lab test, ambulance, drone drop-off with camera).
- Customer-app **Privacy Hub** page: view consents, revoke, download my data, delete my account, raise grievance.
- Age gate at signup; **parental consent flow** for < 18 dependents (child profile creation forces guardian OTP).
- Partner-side **BAA / DPA acceptance** step during onboarding (already partly in place — extend it).

---

## Recommended compliance ladder (aligned to product waves)

| Wave | Product | Compliance target |
|---|---|---|
| **W1 (now)** | Health MVP (Catalogue + Providers + HSR + Billing + Daily Care analytics + baseline OP) | Data model, encryption, consent register, audit log, India residency, DPDP obligations, CDSCO documentation vault. **No certifications yet, but everything logged is audit-ready.** |
| **W2** | Public Ambulance Portal + Hierarchy tiers + InstaOP | Formal **DPO appointment** + Privacy Hub live + Breach playbook rehearsed + first **DPIA** for the public map. |
| **W3** | Tele-consult + Pharmacy fulfilment + Insurance bridge | Full **CDSCO e-pharmacy compliance** (pharmacist attestation, Rx retention, Schedule H/H1/X). |
| **W4** | AirQ + Drone Pharma | Aviation-security + CDSCO cold-chain + a **fresh DPIA** for aerial surveillance / camera-on-dronepad footage. |
| **W5** | Corporate + Karunya/KASP + Insurer dashboards | Kick off **ISO 27001** certification (target 9 months) + **ISO 27701** overlay. |
| **W6** | US insurer bridge / cross-border corporate wellness | **HIPAA** readiness + **SOC 2 Type I** for signalling. |
| **W7+** | Full enterprise + hospital-grade | **SOC 2 Type II** + **NABH** interop + ABDM M3. |

Certification bodies (India): **BSI, TÜV, DNV, BureauVeritas, Intertek**. Budget ~₹6-15 L per year across audits — set expectations early.

---

## The honest CEO conversation

**"Is our app too big?"**

- **Scope-wise?** No — you are building a healthcare + hygiene + happiness marketplace with aerial ops and government tie-ups. Big scope is the moat. Instagram, Uber, Practo all looked "too big" mid-build.
- **Team-wise?** Maybe. This roadmap needs a **medical officer** (clinical rubric, adverse events, CDSCO desk), a **DPO + compliance lead** (DPDP + ISO), an **aviation-ops lead** (AirQ, DGCA), and a **partnership lead** (state health, LSGD, insurers). Software engineering is only one of five hats.
- **Runway-wise?** Only if we sequence waves and get to positive contribution margin on **Health wave 1** before opening AirQ CAPEX (pads + drone kits). Waves 1-3 fund waves 4+.
- **Regulator-wise?** The upside of stacking DPDP + CDSCO + ISO 27001 now is that state health departments and insurers **cannot say no** later — you become the compliant default in a category that has few compliant players. That is the real moat.

Suggested guard-rails so it doesn't feel too big:
1. **Never launch a module without a DPIA + logging in place.** Every new feature gets a compliance stamp before code review.
2. **Cap concurrent open modules to 3.** Anything else is on the backlog.
3. **Freeze the customer-app UI shell.** Bottom-nav is 4 tabs forever (Home · Hygiene · Health · Happiness). Everything new fits under one of these — no new top-level real estate.
4. **Every arm must reach positive unit economics before the next arm's build starts** (or has separate funding cover).

---

## Decisions to add (26–34)

26. **Compliance target order.** Recommend DPDP + CDSCO first, ISO 27001 by W5, HIPAA / SOC 2 later. Confirm or reshape.
27. **DPO / compliance officer.** Appoint internally or engage a virtual DPO (Big4 / boutique) for the first year?
28. **India data residency provider.** MongoDB Atlas Mumbai + GCP Mumbai (or AWS ap-south-1)? Any state-cloud requirement to lock in?
29. **Encryption & KMS.** Cloud-native KMS (GCP KMS / AWS KMS) or self-managed HashiCorp Vault?
30. **BAA / DPA re-papering.** Green-light re-signing DPAs with every existing integration (Razorpay, WhatsApp, Emergent LLM, Twilio, Daily.co) with DPDP language?
31. **Age-gate & child consent flow.** Enforce parental OTP for dependent profiles < 18? (Currently unrestricted.)
32. **Consent versioning re-prompt.** On version bumps, force re-consent on next login, or soft-prompt with a 30-day tolerance?
33. **Audit-log tamper evidence.** Simple append-only Mongo + hash chain, or push to a WORM object-store bucket for hard evidence?
34. **Compliance & Governance Centre timing.** Build the skeleton (ISMS + Privacy + Drug + Audit tabs) in Wave 1, or wait until Wave 2? Recommend Wave 1 — even empty tabs are cheap; retrofitting is not.

## Assumptions to add
- All personal / health / financial data has `data_class`, `retention_days`, `consent_ref`, `deleted_at`.
- All access to sensitive documents flows through a helper that writes an immutable access-log entry.
- All prescriptions / reports / images move to encrypted object storage; no Base64-in-Mongo for these.
- India residency is a non-negotiable for personal data; only aggregated/anonymised metrics may cross borders (and only with a DPA in place).
- Every new module must publish a DPIA before launch; the DPIA lives in the Privacy Console tab.
- The Compliance & Governance Centre is treated as a **shipping product**, not paperwork — the DPO uses it every day, and every module writes to it automatically.

---

# Addendum v6 — DGCA / Digital Sky compliance baked into AirQ (no retrofits, faster approvals)

## Guiding principle
Build the DGCA rulebook **into the data model, the dispatch flow, and the evidence lake** — not as a checklist a compliance officer runs manually before every flight. If our system won't let a non-compliant mission leave the pad, DGCA inspections become a walk-through, not a scramble.

Two design shifts we lock in now:
1. **"Compliance is a schema, not a policy."** Every operator / pilot / aircraft / drone / pad / mission is a record with typed compliance fields. Missing or expired fields hard-block dispatch. Auto-alerts fire before expiry.
2. **"Digital Sky is a first-class integration."** We treat DGCA's Digital Sky portal like Razorpay: real-time API calls (or scheduled sync + manual submit where API is not yet public), stored responses, retry queue, evidence artefacts saved.

---

## New sub-module — DGCA & Digital Sky Cockpit
Sits inside the Compliance & Governance Centre, but has its own console because aerial ops touch a different set of regulators (DGCA, AAI/ATC, MoCA, local police).

### Tab 1 · Operator Compliance (manned aviation)
Per operator, all in one record:
- **AOC / NSOP** number + validity, scanned certificate, expiry alert (T-90 / T-30 / T-7).
- **Medevac operational approval** — mission-type endorsement, scanned copy, expiry.
- **Certificate of Airworthiness** per aircraft, plus current CofR (registration).
- **Insurance policy** — hull + third-party + passenger + medical-crew; auto-expiry tracker, real-time upload to Digital Sky where applicable.
- **AME (Aircraft Maintenance Engineer)** licences, per-aircraft assignment.
- **Flight-crew licences** — ATPL/CPL, medical fitness class 1, instrument rating, night rating.
- **Ops manual + SOP** current version, revision history, DGCA-approval reference.
- **DGCA audit findings register** — every observation from CAP-3100 audits, target closure date, current status.

### Tab 2 · Drone Compliance (unmanned)
Per drone, all in one record:
- **UIN (Unique Identification Number)** — mandatory for every drone > 250 g / any commercial drone. Nano non-commercial exempted, but we still register them for internal tracking.
- **Type Certificate** — DGCA-approved make/model reference stored; drones without a valid TC cannot be added to the fleet.
- **Class** (Nano / Micro / Small / Medium / Large) — drives payload cap + zone rules automatically.
- **Insurance policy** — third-party liability + payload cover, expiry tracker.
- **Airworthiness self-declaration** — pre-flight checklist digitally signed by pilot before every dispatch.
- **Maintenance & flight-hour log** — auto-populated from mission log; alerts when hours crossed for service.

### Tab 3 · Remote Pilot & Flight Crew
- **Remote Pilot Certificate (RPC)** — issuing DGCS-approved school, class rating (Small/Medium/Large), issue + expiry, biometric photo, background verification.
- **Medical fitness** — annual, tracked separately.
- **Training refresh** — every 24 months per DGCA. Auto-lock-out if lapsed.
- **Pilot-to-aircraft/drone binding** — a pilot can only dispatch a class they are rated on; the dispatch UI won't even show them non-compliant aircraft.
- **Duty-time / FDTL log** — the schema already tracks hours; auto-block on breach.

### Tab 4 · Airspace & Zone Service
Backbone: a live map of India tiled into **Green / Yellow / Red** cells with source data pulled from Digital Sky's zone dataset and cached locally with daily refresh.
- Every pad candidate, pickup coordinate, and drop coordinate is **geo-classified** before we allow it into the catalogue:
  - **Green (< 400 ft AGL)** — no permission needed; auto-approved.
  - **Yellow** — permission required from concerned ATC / AAI; system opens a **Digital Sky permission request** with the mission profile, tracks status, and hard-blocks dispatch until "GRANTED".
  - **Red** — permanent block, no bypass in the UI. Any attempt writes an audit alert.
- **NPNT (No Permission, No Take-off)** — every drone flight-plan is submitted to Digital Sky before take-off; the drone's onboard software must consume the permission-artefact. Our system stores the artefact + logs the take-off timestamp for post-flight audit.
- **Overlays**: airports (buffer radii per DGCA), military installations, vital installations (nuclear, oil, national parks), temporary NOTAMs, weather cells.
- **Dynamic re-check**: if a pad's zone reclassifies (green → yellow due to a temp NOTAM), all future missions on that pad are auto-paused and the pad owner is notified.

### Tab 5 · Pad & Facility Compliance
- **Helipads** — DGCA site approval where applicable (public-use helipad), fire-fighting cover, obstacle-limit surface data, lighting for night ops, refuel authorisation. Inspection workflow already planned in v4.
- **Dronepads** — no DGCA-issued certificate today, but we run our own **Rescigo Dronepad Certification** with a public scoring rubric (size, obstacles, line-of-sight, wind, power, secure box). This standard is submission-ready when DGCA formalises dronepad rules; we get to shape the norm.

### Tab 6 · Mission Pre-flight Gate
A single gate every mission must pass before "wheels-up / rotor-up" is enabled. If any red-flag, the dispatch button is disabled and reason surfaced to the operator.
- Aircraft/drone airworthiness + insurance not expired
- Pilot RPC + medical + training current + rated for this class
- Pilot FDTL headroom > required mission duration + reserve
- Pickup + drop pad status = active + inspection valid
- Pickup + drop zone = green, or yellow with granted permission artefact attached
- No red-zone segment in the planned corridor
- Weather within limits (wind, gusts, cloud ceiling, visibility)
- NOTAMs and airspace closures checked
- Payload weight ≤ class limit + fuel/battery reserve after mission
- **Digital Sky permission artefact** stored (drone missions)
- Medical crew (for evac) on-board and licensed
- Patient consent captured (for evac)
- Cold-chain sensor active (if medical-cargo mission)

**Every gate step writes to the mission-log with a signed hash.** In a DGCA audit we present a mission-log and every ask is already answered.

### Tab 7 · Digital Sky Sync
- Per-operator, per-drone, per-pilot Digital Sky account linkage.
- Auto-upload of new insurance certificate on renewal → Digital Sky.
- Auto-file of flight plan for BVLOS / Yellow-zone missions.
- Auto-fetch of permission status; retry queue on transient errors.
- Post-flight report auto-submission where required.
- Fallback: where Digital Sky API is not open for a workflow, the system prepares a pre-filled PDF + evidence pack and creates a **"Submit at Digital Sky portal"** task on the compliance officer's tray with a screen-recorded playbook.

### Tab 8 · Approval Accelerator
The point of this tab is to make DGCA / MoCA / state-DGP approvals **repeatable and quick**, not one-off panics.
- **Operator Onboarding Packet** template — an exportable ZIP containing everything a regulator asks for (AOC, insurance, ops manual, crew list, aircraft list, sample missions, incident register). We generate it in one click from the operator's compliance record.
- **Corridor-Approval Packet** — for pre-filing a green corridor with DGCA, a template with route map, expected mission volume, safety case, contingency plan.
- **Standing NOC repository** — hospital-top helipad approvals, urban airspace NOCs, forest-department LZ NOCs, local-police coordination letters.
- **Regulator Contact CRM** — DGCA regional officers, AAI counterparts, MoCA desk, state health, state disaster management — with escalation history and response times.
- **Public-benefit dossier** — a curated pack (lives saved, response times, disaster missions served) auto-updated monthly. This is the political asset that unlocks state-level approvals faster than paperwork alone.

### Tab 9 · Audit-Ready Evidence Lake (aerial)
- Every mission-log (immutable, hash-chained) with attached Digital Sky permission artefacts, pilot & aircraft credentials snapshot at time of flight, insurance certificate snapshot, cold-chain sensor stream, on-board telemetry, radio-comm transcript summary.
- One-click **"Audit Pack for date range X to Y"** — DGCA CAP-3100 auditors get a ready folder.

---

## Data-model extensions (locked in now)

- **`aviation_operators`** — AOC/NSOP, medevac approval, insurance policy, ops manual version, DGCA-audit findings.
- **`aircraft`** — CofR, CofA, insurance, AME assignment, last major check, hours-since-inspection.
- **`drones`** — UIN, TC ref, class, insurance, hours, model, serial.
- **`aviation_crew`** — licence type, class rating, medical class, training refresh, FDTL log link, biometric photo.
- **`pads`** — extended with zone classification (green/yellow/red), NOC references, dronepad Trust Score, weather-station id.
- **`airspace_zones`** — cached tiles from Digital Sky (green / yellow / red), NOTAM overlays, effective from/to.
- **`digital_sky_events`** — every API call and its response (idempotent, replayable).
- **`aerial_missions`** — mission-log rows with the full pre-flight gate result + hash chain.
- **`compliance_expiry_watch`** — cross-object watchlist that emits alerts and dispatch-blocks on any expiry — permits, insurance, licences, RPC, TC, medical, ops-manual.

All fields typed. All expiry alerts driven off a single `expires_on` scanner.

---

## Rule-engine, not if-else

The pre-flight gate is a **declarative rule set** stored in a `compliance_rules` collection. Each rule:
```
{ id, name, applies_to: mission_type, expression, severity: block|warn, source: DGCA|internal|state }
```
Reason: **rules change every year**. Storing them as data means adding a new DGCA circular = one row insert, not a code deploy. Auditors love this; developers save weeks.

Every rule change is versioned; every mission stores which rule-set version it was evaluated against. Historical audits stay consistent.

---

## Ops behaviours we bake in on day one of AirQ

- **Pad + Pilot + Drone are onboarded via a wizard** whose steps are the exact fields DGCA asks for. No free-form profile pages.
- **Nothing is dispatched from the UI without the pre-flight gate passing.** No "manager override" button. If we need an exception, it's a dedicated `regulator_liaison_override` action that requires two-person approval and is filed to the audit trail.
- **Insurance & permit reminders are automatic.** T-90 / T-30 / T-7 emails + in-app + SMS. On the day of expiry, the object auto-parks (aircraft grounded, pad paused, pilot benched) until re-uploaded.
- **Green-corridor bank** — once a hub → hospital corridor sees 20 routine missions, the system auto-drafts a pre-file DGCA corridor packet and tosses it into the compliance tray.
- **VLOS discipline** — the dispatch UI classifies each mission as VLOS or BVLOS; a VLOS mission requiring pilot to keep visual will not accept a leg beyond the visual radius the pilot's class covers. BVLOS enables only if the drone + pilot + zone all support it and the corridor artefact is in place.
- **Height enforcement** — every dispatched drone plan is capped at 400 ft AGL unless a yellow-zone permission with higher AGL clearance is attached.

---

## Approval-acceleration playbook (how we get quick govt yeses)

1. **Regulator-Ready Ops** — every operator packet, corridor packet, and NOC dossier is generated from live data, never hand-crafted. Regulators trust systems more than PDFs stitched together the night before.
2. **Compliance-first pilot programmes** — start with **hospital-campus intra-flights** (Rescigo pads on both ends, no airspace crossing) and **state-declared disaster missions** (fast-track approvals baked into state MoUs). Both give us live data and photos before we approach DGCA for BVLOS across public airspace.
3. **State-first MoUs** — pre-negotiated with State Disaster Management + Health Dept, so DGCA sees a state government asking on our behalf; approval time collapses.
4. **Data-share offer to DGCA / MoCA** — offer them a read-only regulator tier on Rescigo (mission-log view + safety-of-flight register + FDTL health). Regulators love this because they get real-time visibility without an inspector visit. In exchange, we ask for a **regulatory sandbox status** and priority approval track.
5. **Insurance underwriters as allies** — pick one insurer (ICICI Lombard / Bajaj / New India) to be our **default aviation cover partner**. Their underwriter's endorsement of our SOPs weighs heavily in DGCA files.
6. **Public-benefit narrative** — every quarterly board update includes an updated "lives-touched / response-times / regions-served" one-pager. This is what unlocks Aviation-Minister-level speed when needed.
7. **Regular non-medical drone flights first** — pharmacy delivery in tier-2/3 cities to build a track record. DGCA gives medevac approvals faster to operators with a clean commercial-drone history.

---

## Decisions to add (35–42)

35. **Digital Sky integration model.** Direct API where public, task-tray fallback where not — confirm. Do we invest engineering to be an early Digital Sky API partner (needs MoCA outreach)?
36. **Rule engine as data.** Approve storing DGCA rules as versioned records in `compliance_rules`? (Recommended — no code deploys for circulars.)
37. **Manager override.** Keep the "no manual override" hard-line policy? Or allow a two-person `regulator_liaison_override` with audit + monthly board review?
38. **First BVLOS corridor.** Which pilot corridor to file first? (Rec: a hospital-campus intra-flight + a rural PHC → district-hospital pair.)
39. **Aviation insurance partner.** Confirm the shortlist to onboard as default underwriter (ICICI Lombard / Bajaj / New India / Tata AIG).
40. **Regulator read-only tier.** Green-light building a DGCA / MoCA read-only login tier as a sandbox pitch?
41. **Onboarding wizards.** Approve wizard-only onboarding for operators / pilots / drones / pads (no free-form profile edits after onboarding)?
42. **Dronepad Trust Score.** Publish it publicly on the customer app (like a food-hygiene rating for dronepads)? Turns pad owners into evangelists for higher standards.

## Assumptions to add
- `compliance_rules` collection stores every DGCA / MoCA / state rule as versioned records; missions pin to a rule-set version.
- `airspace_zones` is refreshed daily from Digital Sky's public dataset (or manually synced where API isn't available).
- Every mission stores a signed hash of the pre-flight gate outcome; a subsequent audit can replay the check with the exact rule-set version.
- Expiry watchers are a single service reading `expires_on` across all aviation-compliance objects; T-90 / T-30 / T-7 alerts + day-of auto-park.
- No manual override for pre-flight gate; the `regulator_liaison_override` action requires two named approvers and is board-reviewed monthly.
- Digital Sky permission artefacts are persisted as binary + parsed JSON in the evidence lake, with the mission-id and take-off timestamp.
- Dronepad Trust Score is a public number; helipad DGCA site approvals remain internal.
