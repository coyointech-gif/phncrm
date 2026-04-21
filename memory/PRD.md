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
- **Module 11 Fraud & Control**: background detection loop (60s) + on-demand `/fraud/run`; 4 rules (GPS deviation, idle, missed-task, manual-entry-ratio); configurable thresholds; 1-hour alert de-duplication
- **Module 12 Finance & Payments**:
  - Manual invoice builder with server-side pricing (no manual override), live GST preview
  - Per-tenant settings: GST %, invoice prefix, providers enabled/default
  - **Payment provider abstraction** for Razorpay + PhonePe + Zoho Payments (currently DEMO mode — stubs return `/pay/demo` URLs; swap stubs for SDK calls to go live)
  - Admin can toggle providers on/off + set default per tenant
  - Server-side PDF generation (reportlab) with Rescigo-branded template + GST breakdown + QR code for verification
  - Public invoice verification endpoint (`/api/finance/verify/{invoice_no}`, no auth)
  - Transactions, refunds, customer dues, revenue dashboard (daily + by-provider split)

## Core Rules Enforced (iter-3 additions)
- Finance: no manual price editing in invoices (rates from pricing DB); invoice numbers monotonic per tenant (`RSG-INV-YYYY-NNNNNN`); refund rejects non-paid or over-amount; provider must be enabled before use; `default_provider` must be in `providers_enabled`
- Fraud: alerts dedup in 1-hour window; background loop auto-runs every 60s; RBAC: office_staff cannot change rules
- PDF: includes `MANUAL INVOICE` stamp for manual_flag=true; QR code links to public verify URL

## Test Coverage
- Iter 1: 36/36 backend + 7/7 frontend
- Iter 2: 41/41 + 6/6
- Iter 3: 29/29 + 5/5 (all 100%)

## Backlog (Prioritized)

### P1 — Next
- **Wire real payment gateways**: replace stubs in `payment_providers.py` with Razorpay/PhonePe/Zoho SDK calls; add webhook signature verification; user will provide keys
- **Module 14 Certificates**: reuse PDF + QR stack for CO₂-saved customer certificates
- **Module 4 CRM & Leads**: lead pipeline, follow-ups, complaint tickets

### P2
- Module 13 Analytics dashboards with export
- Module 15 System Settings (feature toggles, API keys vault, backup)
- Module 16 Franchise (territory + revenue share)
- Twilio SMS for OTP · WebSocket live ping · Government jurisdictional dashboard
- Mobile-responsive staff/customer views

## Test Credentials
`/app/memory/test_credentials.md`

## Key Endpoints (iter-3 delta)
- `GET/PUT /api/fraud/rules` · `POST /api/fraud/run` · `GET /api/fraud/audit`
- `GET/PUT /api/finance/settings` · `GET /api/finance/providers`
- `POST/GET /api/finance/invoices` · `GET /api/finance/invoices/{id}/pdf` · `GET /api/finance/verify/{no}` *(public)*
- `POST /api/finance/orders` · `POST /api/finance/orders/{id}/confirm-demo`
- `GET /api/finance/transactions` · `POST /api/finance/transactions/{id}/refund`
- `GET /api/finance/dues` · `GET /api/finance/revenue`
