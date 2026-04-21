# Rescigo Health — Admin Panel (Multi-tenant SaaS)

## Problem
Multi-tenant waste-management SaaS admin panel. 16 modules spec'd: master control, pricing engine, customer management, CRM/leads, operations, live ops, staff, fleet, QR/inventory, disposal, fraud/control, finance, analytics, certificates, notifications, settings + franchise, plus staff/customer mobile apps and government dashboard.

## Stack (adapted for Emergent)
- Backend: FastAPI (Python) + MongoDB (Motor)
- Frontend: React 19 + React Router v7 + Tailwind CSS + shadcn/ui + Leaflet + Phosphor Icons
- Auth: JWT (Bearer) with bcrypt password hashing; localStorage on frontend

## Architecture
- Multi-tenant: every MongoDB document carries `tenant_id`; every API filters by `current_user.tenant_id`
- Roles: `superadmin`, `admin`, `manager`, `office_staff`
- RBAC enforced via `require_roles()` FastAPI dependency
- Audit trail on every mutation (`audit_logs` collection)
- Pricing engine: server-side only, no manual override

## Personas
- **Admin** (`admin@rescigo.health` / `Admin@123`) — full CRUD, role management, verification
- **Manager** (`manager@rescigo.health` / `Manager@123`) — edit most master/pricing data, no delete
- **Office staff** (`office@rescigo.health` / `Office@123`) — read-only
- **Customer** (public) — self-register via OTP flow at `/register`

## Implemented (2026-04-21)
- [x] JWT auth + seed admin + role-gated middleware
- [x] Master Control: Locations (State→District→LSGD→Ward tree), Health Zones (ward grouping, 1-zone-per-ward rule), Collection Schedules, Drop Locations (Leaflet map picker)
- [x] Service & Pricing Engine: Service Types, Waste Types (rate_per_kg + CO₂), Distance Pricing, Extra Charges, Products, Calculator (`/api/calculate-price` — server-side)
- [x] Customer Management: CRUD, GPS validation, unique phone, auto-map ward→zone, verification workflow (approve/reject)
- [x] Public Customer Registration: OTP → GPS → Details → Review (4-step), pending-admin-approval
- [x] Dashboard with KPIs + charts (Recharts) + audit feed
- [x] Audit Logs viewer
- [x] Organic/earthy theme (Work Sans + IBM Plex Sans, primary #2D5A27, accent #C25D38)
- [x] Sidebar with 16 module groups; remaining modules show "coming next" stub with feature list

## Core Rules Enforced
- No manual pricing override — `/api/calculate-price` fetches all rates from DB
- Ward requires LSGD parent; state cannot have parent
- Cannot delete location if it has children or is linked to customers
- Ward can belong to only one zone (enforced on create & update)
- Collection schedule requires at least one day + zone OR ward
- Drop location requires valid GPS (-90..90, -180..180)
- Phone number unique per tenant on customers; no booking without approval
- All mutations logged to `audit_logs` with actor + IP
- Brute-force protection: 5 failed logins ⇒ 15-minute lockout

## Backlog (Prioritized)
### P1 — Next
- Module 5 Operations Engine: task generation from schedule + active customers, assignment, route stops
- Module 7 Staff Management: staff CRUD, attendance, device binding
- Module 14 Certificates: PDF generation with QR + verify endpoint
- Webhooks: SMS OTP via Twilio (currently returns dev_otp in response)

### P2 — Later
- Module 6 Live Dashboard with WebSockets
- Module 8 Fleet: vehicles, fuel, maintenance
- Module 9 QR generation + lifecycle
- Module 10 Disposal reconciliation
- Module 11 Fraud detection rules
- Module 12 Finance + Razorpay + manual invoice
- Module 13 Full analytics
- Module 15 System Settings (feature toggles, API keys)
- Module 16 Franchise with territory management
- Mobile web views for staff & customer

### Deferred
- Next.js migration (user requested Next.js; built on React/FastAPI per environment constraint)
- React Native apps (not supported in environment; mobile-responsive web pages planned instead)
- Government dashboard with jurisdictional filtering

## Test Credentials
See `/app/memory/test_credentials.md`

## Key Endpoints
- `POST /api/auth/login` · `GET /api/auth/me` · `POST /api/auth/logout` · `POST /api/auth/refresh`
- `GET /api/dashboard/kpis` · `GET /api/audit-logs`
- `GET/POST/PUT/DELETE /api/locations`, `/api/zones`, `/api/schedules`, `/api/drop-locations`
- `GET/POST/PUT/DELETE /api/services`, `/api/waste-types`, `/api/charges`, `/api/products`
- `GET/POST /api/pricing/distance` · `POST /api/calculate-price`
- `GET/POST/PUT/DELETE /api/customers` · `POST /api/customers/{id}/verify`
- Public: `POST /api/public/otp/request` · `/otp/verify` · `/register`
