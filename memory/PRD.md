# Rescigo Health — Admin Panel (Multi-tenant SaaS)

## Stack (adapted for Emergent)
- Backend: FastAPI + MongoDB + reportlab + qrcode
- Frontend: React 19 + React Router v7 + Tailwind + shadcn/ui + Leaflet + Phosphor + Recharts
- Auth: JWT (Bearer), bcrypt, X-Forwarded-For-aware brute-force

## Implemented

### Iter 1 — Foundation
- Auth + RBAC + audit + brute-force
- Module 1: Master Control · Module 2: Pricing Engine · Module 3: Customer Mgmt
- Public OTP self-registration · Dashboard + charts

### Iter 2 — Operations & Field Ops
- Modules 5 (Ops Engine), 6 (Live Dashboard), 7 (Staff), 8 (Fleet), 9 (QR & Inventory), 10 (Disposal Center)

### Iter 3 (2026-04-21) — Risk & Finance
- Module 11 Fraud & Control: background 60s loop, 4 rules, 1h alert dedup
- Module 12 Finance: manual invoices, payment provider abstraction (Razorpay/PhonePe/Zoho DEMO), PDF + QR verify, revenue dashboard

### Iter 4 (2026-04-21) — CRM + Insights + Admin
- **Module 4 CRM & Leads**: 5-stage kanban (new→contacted→interested→converted→lost), lead CRUD, follow-ups, complaint tickets with priority + status transitions, role-gated action buttons for office_staff
- **Module 13 Analytics**: 6 dashboards (overview, ops trend 30d, staff performance, customer breakdown, waste/CO₂, compliance) + CSV export for customers/invoices/tasks (manager+ only)
- **Module 14 Certificates**: server-side CO₂-saved certificates from QR bag data, reportlab PDF with Rescigo branding + QR verify link, public verification endpoint `/api/certificates/verify/{cert_no}`
- **Module 15 System Settings**: 6 tabs (tenant, features, security, api-keys vault with masking, roles matrix, backup snapshots). Feature flags whitelist-validated against DEFAULT_FEATURES
- **Module 16 Franchise**: onboarding with ward territory multi-select (no overlap), activate/suspend, revenue-share payout compute from invoices per period, training records

## Core Rules Enforced (iter-4 additions)
- CRM: Lead status must be one of the 5 defined; tickets require issue description; UI hides create/edit buttons for office_staff
- Analytics: CSV export restricted to manager+; all aggregations tenant-scoped
- Certificates: idempotent per (customer_id, period_start, period_end); computed from QR bags only (no manual override); PDF + QR for public verify
- Settings: feature flag writes reject unknown keys; API keys masked in list responses; only admin/superadmin can edit settings
- Franchise: territory wards validated as unique across active franchises; payout = gross × revenue_share_pct; dates filter invoices by YYYY-MM-DD

## Test Coverage
- Iter 1: 36/36 backend + 7/7 frontend
- Iter 2: 41/41 + 6/6
- Iter 3: 29/29 + 5/5
- Iter 4: 43/43 backend + full frontend route + RBAC (100%)

## Backlog (Prioritized)

### P0 — Next
- **Collection Staff Mobile App**: responsive/PWA views for start-duty → collect (QR scan) → end-duty flows (backend endpoints already live)
- **Customer Mobile App Dashboard**: bookings, live tracking, dues, download own certificate
- **Government Official Dashboard**: read-only compliance map + public certificate verify portal

### P1
- **Wire real payment gateways**: replace stubs in `payment_providers.py` with Razorpay/PhonePe/Zoho SDK calls + webhook signature verification (awaiting user keys)
- Twilio SMS for OTP · WebSocket live GPS ping

### P2 — Code-review follow-ups from iter-4
- Add pagination to CRM list endpoints (currently capped 500–2000)
- Encrypt `api_keys.value` at rest (Fernet)
- Cache analytics aggregations (30-60s TTL)
- Replace Helvetica with DejaVuSans in PDFs for guaranteed Unicode (CO₂ subscript)
- Add $lookup for franchise customer_count (avoid N+1)

## Test Credentials
`/app/memory/test_credentials.md`

## Key Endpoints (iter-4 delta)
- `POST/GET/PUT/DELETE /api/leads` · `/api/leads/pipeline` · `/api/leads/{id}/status`
- `POST/GET/PUT /api/tickets` · `POST/GET/POST-done /api/followups`
- `GET /api/analytics/{overview,operations,staff,customer,waste,compliance}` · `GET /api/analytics/export?report=` (manager+)
- `POST /api/certificates/generate` · `GET /api/certificates` · `GET /api/certificates/{id}/pdf` · `GET /api/certificates/verify/{cert_no}` *(public)*
- `GET/PUT /api/settings/{tenant,features,security}` · `POST/GET/DELETE /api/settings/api-keys` · `POST/GET /api/settings/backup/snapshot[s]` · `GET /api/settings/roles`
- `POST/GET/PUT /api/franchise` · `POST /api/franchise/{id}/status` · `POST /api/franchise/{id}/payout/compute` · `GET /api/franchise/{id}/payouts`
