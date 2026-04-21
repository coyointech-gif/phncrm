# Rescigo Health — Admin Panel + Customer Mobile App (Multi-tenant SaaS)

## Stack (adapted for Emergent)
- Backend: FastAPI + MongoDB + reportlab + qrcode
- Frontend: React 19 + React Router v7 + Tailwind + shadcn/ui + Leaflet + Phosphor + Recharts
- Auth: JWT (Bearer), bcrypt, X-Forwarded-For-aware brute-force (admin); separate phone+OTP + customer JWT for /me

## Implemented

### Iter 1 — Foundation
- Auth + RBAC + audit + brute-force
- Module 1: Master Control · Module 2: Pricing Engine · Module 3: Customer Mgmt
- Public OTP self-registration · Dashboard + charts

### Iter 2 — Operations & Field Ops
- Modules 5-10 (Ops Engine, Live Dashboard, Staff, Fleet, QR & Inventory, Disposal)

### Iter 3 (2026-04-21) — Risk & Finance
- Module 11 Fraud (60s background loop, 4 rules, 1h dedup)
- Module 12 Finance (manual invoices, provider abstraction, PDF + QR verify, revenue dashboard)

### Iter 4 (2026-04-21) — CRM + Insights + Admin
- Module 4 CRM (Leads kanban, Tickets)
- Module 13 Analytics (6 dashboards + CSV export, manager+ only)
- Module 14 Certificates (CO₂ PDFs + public verify)
- Module 15 System Settings (6 tabs: tenant/features/security/api-keys/roles/backup)
- Module 16 Franchise (onboarding, territory, revenue-share payouts)

### Iter 5 (2026-04-21) — Customer Mobile App Dashboard `/me`
- **Phone + OTP login** (re-uses OTP infra, separate customer JWT with `type=customer`, 30-day TTL). Endpoints: `/api/public/customer/login/otp` + `/login/verify`
- **Public catalog** `/api/public/catalog` (waste types for pickup form, no auth)
- **Dashboard hero** — CO₂ impact, dues alert, next pickup card, stats grid, quick actions
- **Bookings** — upcoming scheduled (14-day projection from collection_schedules) + on-demand pickup requests with slot chips, waste-type pills, notes; cancel pending requests
- **Tracking** — task list + detail with 3-step progress, assigned staff card with tel: link, haversine distance + ETA computed from staff_tracking pings, 20-second auto-refresh
- **Dues** — own invoices with red/green total-due banner, per-invoice PDF download
- **Certificates** — own certs with CO₂ hero, kg/CO₂/bags stats, PDF download + native/clipboard share
- **Tickets (customer-side)** — POST /api/me/tickets creates with `TKT-YYYY-NNNNNN` and source=customer_app
- Mobile-first shell with 5-tab bottom nav, separate CustomerAuthProvider (coexists with admin session), token key `rescigo_cust_token`

## Core Rules Enforced (iter-5 additions)
- Customer token (type=customer) rejected on admin endpoints; admin token (type=access) rejected on /api/me
- Login OTP only for customers with `status=approved`
- `/api/me/*` endpoints enforce `customer_id = cust.id AND tenant_id = cust.tenant_id` on every query
- Pickup requests cancel only allowed on `pending`/`accepted`
- Cross-customer invoice/certificate PDF access returns 404 (verified)

## Test Coverage
- Iter 1: 36/36 backend + 7/7 frontend
- Iter 2: 41/41 + 6/6
- Iter 3: 29/29 + 5/5
- Iter 4: 43/43 + full frontend + RBAC
- Iter 5: 23/23 backend (100%) + full mobile flow + cross-customer isolation

## Backlog (Prioritized)

### P0 — Next
- **Collection Staff Mobile App**: responsive/PWA for start-duty → QR collect → end-duty flows
- **Government Official Dashboard**: read-only compliance map + public cert verify portal

### P1
- Wire real Razorpay/PhonePe/Zoho SDK calls (stubs in payment_providers.py)
- Twilio SMS for OTP (currently dev-only — OTP returned in API response)
- WebSocket live GPS ping (replace 20s polling)
- Online payment from customer app (`/me/dues`)

### P2 — Code-review follow-ups
- Gate `dev_otp` field behind `ENV != production`
- Add pagination to CRM list endpoints
- Encrypt `api_keys.value` at rest (Fernet)
- Cache analytics aggregations (30-60s TTL)
- Replace Helvetica with DejaVuSans in PDFs (CO₂ subscript)

## Test Credentials
See `/app/memory/test_credentials.md`

## Key Endpoints (iter-5 delta)
- `POST /api/public/customer/login/otp` · `POST /api/public/customer/login/verify` · `GET /api/public/catalog`
- `GET /api/me` · `GET /api/me/summary` · `GET /api/me/schedule`
- `POST/GET/DELETE /api/me/pickup-requests[/{id}]`
- `GET /api/me/tasks` · `GET /api/me/tasks/{id}/tracking`
- `GET /api/me/invoices` · `GET /api/me/invoices/{id}/pdf`
- `GET /api/me/certificates` · `GET /api/me/certificates/{id}/pdf`
- `POST/GET /api/me/tickets`
