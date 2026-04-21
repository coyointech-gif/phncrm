# Rescigo Health — Admin Panel (Multi-tenant SaaS)

## Problem
Multi-tenant waste-management SaaS admin panel. 16 modules spec'd + staff/customer mobile apps + government dashboard.

## Stack (adapted for Emergent)
- Backend: FastAPI + MongoDB (Motor)
- Frontend: React 19 + React Router v7 + Tailwind + shadcn/ui + Leaflet + Phosphor Icons
- Auth: JWT (Bearer), bcrypt, X-Forwarded-For-aware brute-force

## Architecture
- Multi-tenant: `tenant_id` on every document; every API filtered by JWT tenant
- Roles: superadmin / admin / manager / office_staff
- Audit trail on every mutation
- Pricing engine: server-side only

## Implemented

### Iter 1 (2026-04-21) — Foundation
- Auth + RBAC + audit + brute-force (XFF-aware)
- Module 1: Master Control (locations tree, zones, schedules, drop locations with Leaflet)
- Module 2: Pricing Engine (services, waste types, distance, charges, products, server-side calculator)
- Module 3: Customer Management (CRUD, GPS, verification, public OTP self-register)
- Dashboard + charts + audit log viewer

### Iter 2 (2026-04-21) — Operations & Field Ops
- **Module 5 Operations Engine**: `POST /ops/plan` generates tasks from schedules × approved customers (idempotent, weekday-matched); task assignment with sequence; status FSM (pending→in_progress→completed; pending→missed); routes with lock
- **Module 6 Live Dashboard**: `/live/kpis` (task breakdown, on-duty, alerts); staff-locations map with auto-refresh (15s); alerts panel with ack/close
- **Module 7 Staff Management**: field staff CRUD; unique phone + unique device_id; performance counts (completed/pending)
- **Module 8 Fleet Management**: vehicles (unique vehicle_no, one-staff-per-vehicle, monotonic odometer); trips (auto-updates vehicle odometer); fuel & maintenance logs
- **Module 9 QR & Inventory**: batch generation (format `RSG-{label}-{seq}`); unique codes; strict lifecycle (generated → assigned → collected → received → processed); scan with manual flagging + alert; inventory dashboard with estimated_missing
- **Module 10 Disposal Center**: vehicle check-in (single-open per vehicle); QR re-scan receive; reconciliation with mismatch detection (>1kg AND >3% diff → `disposal.mismatch` alert severity=high)

## Core Rules Enforced (verified by 41 pytest + 7 playwright flows)
- No manual pricing override · Ward requires LSGD parent · Ward belongs to one zone only
- Cannot delete location with children or linked customers · Unique phone per tenant on customers
- No task status skipping (enforced FSM) · Cannot reassign completed tasks
- Odometer cannot decrease · One staff per vehicle · One device per staff · Unique vehicle_no per tenant
- QR codes globally unique per tenant; lifecycle strictly monotonic
- Disposal: cannot re-checkin while open; cannot receive with closed checkin; mismatch >3% raises alert
- All mutations → `audit_logs` with actor+IP; brute-force 5/15min; X-Forwarded-For-aware

## Backlog (Prioritized)

### P1 — Next
- **Module 14 Certificates**: server-side PDF generation + unique number format + QR + public verification endpoint
- **Module 12 Finance**: transactions, invoices, manual billing (role-gated), Razorpay integration, revenue dashboard
- **Module 11 Fraud & Control**: GPS deviation detection, idle monitoring cron, compliance audit rules (some alert plumbing already in place)

### P2 — Later
- Module 4 CRM & Lead Management (Kanban pipeline, follow-ups, tickets)
- Module 13 Analytics dashboards (waste trends, CO₂, staff, finance reports with export)
- Module 15 System Settings (feature toggles, API keys, backup)
- Module 16 Franchise & Partner Management (territory, revenue share)
- Mobile-responsive staff & customer views
- Government official dashboard with jurisdictional filtering
- Twilio SMS for OTP (currently returns dev_otp)
- WebSocket live ping (currently 15s polling)

### Deferred (environment constraints)
- Next.js migration (stack is React/FastAPI)
- React Native apps (not supported; use mobile-responsive web)

## Test Credentials
See `/app/memory/test_credentials.md`

## Key Endpoints (delta)
- `POST /api/ops/plan` · `GET /api/tasks` · `POST /api/tasks/assign` · `POST /api/tasks/{id}/status`
- `GET/POST /api/routes` · `POST /api/routes/{id}/lock`
- `GET /api/live/kpis` · `GET /api/live/staff-locations` · `POST /api/live/ping`
- `GET /api/alerts` · `POST /api/alerts/{id}/ack`
- `GET/POST/PUT/DELETE /api/staff` · `GET /api/attendance`
- `GET/POST/PUT/DELETE /api/vehicles` · `POST/GET /api/trips` · `POST/GET /api/fuel` · `POST/GET /api/maintenance`
- `POST /api/qr/generate` · `GET /api/qr` · `GET /api/qr/batches` · `POST /api/qr/assign` · `POST /api/qr/scan` · `GET /api/qr/inventory`
- `POST /api/disposal/checkin` · `POST /api/disposal/receive` · `POST /api/disposal/reconcile` · `GET /api/disposal/checkins` · `GET /api/disposal/receipts`
