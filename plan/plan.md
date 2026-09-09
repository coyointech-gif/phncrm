# AirQ Stakeholder Expansion — Plan v2 (mapped to existing dashboards)

The first pass proposed 8 brand-new stakeholder dashboards. Before agreeing to that, the user asked which stakeholder surfaces already exist in the app, and how AirQ features would fold into them rather than duplicating work.

This plan answers both questions and separates every AirQ feature into either **"extend an existing dashboard"** or **"needs a new surface"**.

---

## Stakeholder surfaces that already exist

| # | Surface | Route root | Auth | Who uses it today | Reuse potential for AirQ |
|---|---------|-----------|------|------------------|--------------------------|
| 1 | **Customer app (`/me`)** | `/me/*` | customer phone-OTP JWT | End-users. Already has `MeHealthLanding`, doctors, labs, **ambulance list + booking**, health bookings, vitals, **emergency contacts**, care, wallet, chat, customer-care, orders | Patient / Family AirQ view slots directly in — new `MeAirQSOS` + `MeAirQTracking` tabs |
| 2 | **Field-staff mobile (`/staff-app`)** | `/staff-app/*` | staff phone-OTP + device-bound JWT | Ground field-staff. Has StaffDuty, StaffTasks, StaffTaskDetail, StaffDeliveries, StaffPOS | Pilot / Crew view slots in — new `StaffPreflight`, `StaffFlightLog`, `StaffCrewDuty` tabs. Aviation crew get a role flag on their staff account |
| 3 | **Service-partner portal (`/service-partner`)** | `/service-partner/*` | partner JWT (retail / health / delivery) | External partners today: retailers, health service partners, delivery partners. Has PartnerLogin, PartnerDashboard, PartnerListings, PartnerOrders, PartnerDeliveries, PartnerHealth | Hospital, Builder, and Insurance company dashboards all fold in here — new partner "kind" values (`hospital`, `builder`, `insurance`) each with their own tabs |
| 4 | **Government portal (`/gov`)** | `/gov/*` | gov-user login | Regulators (read-only). Has GovDashboard, GovCustomers, GovComplianceMap, GovWasteReport, GovBMWReports, GovCompliance, GovAuditTrail, GovCertificateVerification, GovSustainability, GovComplaints, GovProfile | DGCA / Aviation Authority slots in as a new `/gov/airq` tab (flight clearances, crew registry, safety logs, pad compliance). CSR / Government partner slots in as `/gov/csr` |
| 5 | **Admin HQ (`/dashboard`, `/health-services/*`, `/ambulance/*`)** | many | JWT + RBAC | Ops HQ. Has AmbulanceDispatch, HealthServicesCommand, DailyCareAnalytics, Wave3Console, Wave4Console, FleetMgmt, LiveDashboard, EagleEye | AirQ Operations HQ already partly lives in Wave 4 tab. Extend Wave 4 with case-management, crew-assignment, compliance-centre, escalation, billing sub-tabs |
| 6 | **Emergency Dispatch (`/emdispatch`)** | `/emdispatch/*` | dedicated login | Emergency dispatch operators. Has EmDispatchLanding, EmDispatchLogin, EmDispatchConsole | Aeromedical missions can be raised from here in one click (bridge ground → air) |
| 7 | **Public marketing + investor pages** | `/investors`, `/for-healthcare`, `/csr-sustainability` | none | Public. Static marketing | Super-Admin / Founder view sits inside admin, not here — but a public "AirQ SOS" quick-link on the marketing home is worth adding |

**Existing collections that already back these surfaces:** `service_partners` (already has `arm` and `kind` fields — hygiene / health / happiness), `hospitals`, `customers`, `office_staff`, `gov_users`, `airq_pads`, `airq_aircraft`, `airq_missions` (Wave 4).

---

## Where each AirQ feature lands

Legend: 🔁 = extend existing surface · ✨ = new surface / route

### Sheet 1 — Patient / Family Dashboard
| Feature | Landing |
|---------|---------|
| Emergency SOS registration | 🔁 New `MeAirQSOS` under `/me/health/airq-sos` |
| Real-time flight tracking | 🔁 New `MeAirQTracking` under `/me/health/airq/:missionId` — reuses ambulance public-portal live-map pattern |
| Medical / EHR / insurance upload | 🔁 Reuse existing `MeProfile` uploads + new AirQ mission attachment endpoint |
| Live chat / call with hospital + AirQ support | 🔁 Reuse existing `MeChat` and `MeCustomerCare` — add AirQ context tag |
| Hospital selection with nearest ICU beds | 🔁 New picker inside `MeAirQSOS`, fed by hospital bed-board (new endpoint) |
| Insurance policy validation | 🔁 Reuse Wave 3 `health-extras/insurance` bridge + new AirQ tie-in |
| Payment gateway | 🔁 Reuse existing Razorpay integration |
| Notifications | 🔁 Reuse existing FCM stack |

### Sheet 1 — Hospital Dashboard
| Feature | Landing |
|---------|---------|
| Patient admission request accept / reject | ✨ New `HospitalAdmissionsQueue` under `/service-partner/hospital/admissions` (partner kind = `hospital`) |
| Bed availability (ICU / ER / OT) | ✨ New `HospitalBedBoard` under `/service-partner/hospital/beds` with real-time counter posts |
| Helipad status (occupancy, ETA, readiness) | 🔁 New tab on same portal, reads `airq_pads` |
| EHR sync (view uploaded patient files) | 🔁 Reuse Wave 3 ABDM care-context viewer |
| Billing + insurance validation | 🔁 Reuse existing Razorpay + Wave 3 insurance |
| Mass-casualty alerts, high-priority routing | ✨ New broadcast endpoint + inbox on hospital portal |
| Shift management for incoming transfers | 🔁 Reuse existing staff shift patterns |
| Transfer logs + feedback + audit | 🔁 Reuse existing audit and reports |

### Sheet 1 — AirQ Operations HQ (Admin)
Everything here extends the existing Wave 4 admin console.
| Feature | Landing |
|---------|---------|
| Case management (view / assign / track cases) | 🔁 New `AirQ Cases` sub-tab in Wave 4 |
| Crew assignment | 🔁 New `AirQ Crew` sub-tab; picks from `office_staff` filtered by `role=pilot|paramedic` |
| Fleet GPS live tracking | 🔁 Extends existing `LiveDashboard` + `FleetMgmt` with aircraft layer |
| Compliance centre (DGCA files, certs, route clearances) | 🔁 New `AirQ Compliance` sub-tab |
| Insurance claim integration | 🔁 Reuse Wave 4 Schemes claims |
| Escalation engine (AI rerouting on delay) | 🔁 New service inside `airq_missions` — rules-first, LLM commentary optional |
| Billing (revenue / CSR claims / builder commissions) | 🔁 Reuse Wave 3 payouts + new builder-commission ledger |
| Audit trails | 🔁 Reuse existing audit_logs |

### Sheet 1 — Pilot / Crew Dashboard
Everything lands inside the existing staff-app. Aviation-crew accounts get a role flag.
| Feature | Landing |
|---------|---------|
| Flight assignment queue | 🔁 New `StaffAirQTasks` tab (visible only to `role=pilot` / `paramedic`) |
| Pre-flight checklist (DGCA) | ✨ New `StaffPreflight` screen bound to `airq_missions.id` |
| Patient profile brief | 🔁 Reuse existing customer / patient viewer |
| In-flight ePCR (Electronic Patient Care Report) | ✨ New `StaffEPCR` screen — structured vitals + interventions log |
| GPS location tracker | 🔁 Reuse existing staff geolocation ping loop |
| Safety compliance uploads | 🔁 Reuse existing staff-task photo pattern |
| Duty & fatigue log | 🔁 Reuse existing `StaffDuty` + new aviation fatigue rules |

### Sheet 1 — Builder / Property Partner Dashboard
Lives inside the existing service-partner portal (partner kind = `builder`).
| Feature | Landing |
|---------|---------|
| Helipad registration + approval workflow | ✨ New `BuilderPads` route with the new `helipad_approvals` state machine |
| MoU & exclusivity (digital contract upload) | ✨ New `BuilderMoU` route (URL uploads for now) |
| Revenue per landing / usage summary | 🔁 Reuse Wave 3 partner payout patterns |
| Maintenance checklist + readiness alerts | ✨ New `BuilderMaintenance` route |
| CSR collaboration (mark pad public-use) | ✨ Toggle on `BuilderPads` |
| Request safety-training | 🔁 Reuse existing Training Academy `/training` |

### Sheet 1 — Insurance Company Dashboard
Also inside the service-partner portal (partner kind = `insurance`).
| Feature | Landing |
|---------|---------|
| Policy sync (auto-eligibility API) | ✨ New `InsurancePolicies` route |
| Real-time claim approve / reject | ✨ New `InsuranceClaimQueue` route, reads Wave 4 `scheme_claims` |
| Fraud detection (geo / time anomalies) | ✨ New `InsuranceFraudFlags` route — rule engine on mission distance vs. claim |
| Claim history (per patient / hospital / case) | 🔁 Reuse Wave 4 claims list |
| Smart reimbursements (air-miles + codes + tier) | ✨ Rule sheet on claim create |
| CSR tie-up module | 🔁 Cross-link into CSR dashboard |

### Sheet 1 — DGCA / Aviation Authority Dashboard
Lives inside `/gov` (existing regulator portal).
| Feature | Landing |
|---------|---------|
| Flight clearance approve / reject | ✨ New `GovAirQClearances` route |
| Flight logs inspection | 🔁 Read-only view over Wave 4 `airq_missions.flight_log` |
| Crew & vehicle registry (certs, licenses) | ✨ New `GovAirQRegistry` route |
| Safety incident logs | ✨ New `GovAirQIncidents` route |
| Infrastructure status (builder-pad compliance) | 🔁 Read-only over `airq_pads` + `helipad_approvals` |
| API sync (ATC + weather) | 🔒 Stubbed for now (real feeds later) |

### Sheet 1 — CSR / Government Partner Dashboard
Also inside `/gov`.
| Feature | Landing |
|---------|---------|
| Fund allocation (per patient / region) | ✨ New `GovCSRFunds` route with a ledger |
| Impact reports (lives saved, cost / life) | ✨ New `GovCSRImpact` route |
| Beneficiary logs | 🔁 Read-only view of missions where funding flag is set |
| Hospital / builder view of where money went | 🔁 Same list, filtered |
| Brand visibility (co-branded impact stories) | ✨ New `GovCSRStories` route (draft press releases) |
| Compliance reports (FCRA / 80G / CSR-2) | ✨ New PDF exports (stubbed template if user chooses) |

### Super-Admin / Founder view
Lives inside admin (role-gated to `superadmin`).
| Feature | Landing |
|---------|---------|
| Live ops heatmap | 🔁 Extends existing `LiveDashboard` with AirQ layer |
| Revenue analytics (source / city / partner-wise) | 🔁 Extends existing `finance/revenue` and `finance/rollup` |
| Stakeholder performance KPIs | ✨ New `AirQSuperAdmin` route |
| Expansion tools (add city, invite builder) | 🔁 Reuse `Franchise` module |
| Tamper-proof audit | 🔁 Reuse `audit-logs` |
| Cross-group broadcast messaging | ✨ New broadcast endpoint (email / push / WhatsApp fan-out) |

### Sheet 2 — Data-model uplift
| Change | Where |
|--------|-------|
| Pad fields: District, LSGD, Ward, Helipad Id, Surface, Ownership, Licence no, plus `hybrid` and `runway/airport` kinds | 🔁 Extend `airq_pads` |
| Aircraft taxonomy: `category`, `sub_category`, `ambulance_type` (`Level A/B/C/D/Neonatal` for ground), Manufacturer, Model | 🔁 Extend `airq_aircraft` (existing rows keep working) |
| Builder-submitted pad approval flow | ✨ New `helipad_approvals` collection |

---

## Reworked tranching

**Tranche 1 — Core plumbing + Ops-side (fits inside existing admin console)**
- Data-model uplift (Sheet 2 fields on pads + aircraft, plus `helipad_approvals`)
- Wave 4 admin: AirQ Cases, AirQ Crew, AirQ Compliance sub-tabs
- Escalation / rerouting engine (rules first)
- Super-Admin / Founder AirQ view (heatmap + KPIs)

**Tranche 2 — Regulator + Partner surfaces (extend existing portals, no new logins)**
- `/gov/airq/*` DGCA views: clearances, registry, incidents, pad compliance
- `/gov/csr/*` CSR views: funds, impact, beneficiaries, PDF exports
- `/service-partner/hospital/*`: admissions queue, bed board, helipad status
- `/service-partner/builder/*`: pads + approvals, MoU, revenue, maintenance
- `/service-partner/insurance/*`: policies, claim queue, fraud flags
- `/staff-app` aviation-crew tabs: airq tasks, pre-flight, ePCR, duty

**Tranche 3 — Public / patient surface**
- `/me/health/airq-sos`, `/me/health/airq/:missionId` live tracking
- Marketing home CTA for "Air ambulance SOS"

---

## Decisions the user is asked to confirm

1. **Tranche scope for this iteration**
   a. Tranche 1 only
   b. Tranche 1 + Tranche 2 (regulator + partner portals)
   c. All three tranches
   d. Full ecosystem in one wave, no phasing

2. **Partner-kind expansion approach** — extend the existing `/service-partner` portal to host Hospital, Builder, Insurance dashboards under the same login (each kind sees its own tabs), instead of building three new logins. Confirm this direction?
   a. Yes — one partner portal, new tabs by partner kind
   b. No — build separate portals under new URLs

3. **DGCA & CSR views inside the existing `/gov` portal** — confirm folding both under the existing gov-user login rather than creating new authority-user roles?
   a. Yes — reuse `/gov` with new tabs
   b. No — separate authority portal with its own login

4. **Pilot / crew accounts** — flag existing `office_staff` records with a `role=pilot|paramedic` and let them sign into `/staff-app`, versus creating a brand-new "crew" account type?
   a. Reuse `office_staff` + role flag
   b. New crew account type

5. **AI rerouting depth**
   a. Rules-only (nearest alternate hospital / pad, weather block)
   b. Rules + LLM commentary (uses Emergent LLM key)
   c. Skip for this pass

6. **CSR compliance PDFs (FCRA / 80G / CSR-2)**
   a. Ship as PDF exports now (draft templates)
   b. Stub the endpoints now, template later

7. **DGCA + ATC + weather feeds** — stub for now, revisit when real credentials arrive? (Y / N)

---

## Assumptions carried into the build (unless overridden)

- Every AirQ feature that has an obvious existing surface goes into that surface. Only features with no matching surface get a new route.
- All new endpoints continue to live under `/api/wave4/*` and inherit existing tenant + audit patterns.
- `service_partners` gets `hospital`, `builder`, `insurance` as valid `kind` values so the partner portal can key tabs off it.
- `office_staff` gets `pilot` and `paramedic` as valid `role` values so the staff-app can key aviation tabs off it.
- `gov_users` gets `dgca` and `csr` as valid sub-types so the gov portal can key AirQ / CSR tabs off it.
- No new third-party paid integrations are added in this pass. Photos / documents remain URL-based until the parked Object Storage task lands.

---

## Out of scope for this plan

- Object Storage swap-in for AE / safety photos
- Standalone `/partner-app` login screen (parked task from Iter 229)
- Iter 229 test coverage for injected Zip Email Helper + AE Cluster Alerts
- Happiness Arm / Schemes / ABDM enhancements beyond what already ships in Wave 4
