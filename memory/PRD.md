# Rescigo Health — Admin + Customer + Staff Mobile (Multi-tenant SaaS)

## Stack
- Backend: FastAPI + MongoDB + reportlab + qrcode + python-multipart
- Frontend: React 19 + React Router v7 + Tailwind + shadcn/ui + Leaflet + Phosphor + Recharts
- Auth: JWT+bcrypt (admin) · phone-OTP+customer-JWT (`/me`) · phone-OTP+device-bound-staff-JWT (`/staff-app`)

## Implemented

### Iter 1-3 — Foundation + Ops + Fraud/Finance (Modules 1-3, 5-12) — 100% tested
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

## Core Rules (iter-7 additions)
- Parent validation on every location create (district⊂state, lsgd⊂district, ward⊂lsgd) — invalid parent → 400
- `lsgd_type` whitelisted; `ward_no` kept as string to allow "12A" style
- CSV import re-upload is idempotent (match on name+parent)
- Public locations endpoint returns only hierarchy fields (no tenant metadata leakage)

## Backlog

### P0
- **Government Official public dashboard** (compliance map + public cert verify portal)

### P1
- Replace 60s staff polling with WebSocket live ping
- Real Razorpay/PhonePe/Zoho SDK calls (stubs in payment_providers.py, **MOCKED**)
- Twilio SMS for all OTPs (currently dev-only — `dev_otp` returned in API)
- Native QR camera scan in staff app
- Online payment from `/me/dues` once gateway is live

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
