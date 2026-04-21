# Rescigo Health — Admin + Customer + Staff Mobile (Multi-tenant SaaS)

## Stack
- Backend: FastAPI + MongoDB + reportlab + qrcode
- Frontend: React 19 + React Router v7 + Tailwind + shadcn/ui + Leaflet + Phosphor + Recharts
- Auth: JWT (Bearer) + bcrypt for admin; phone+OTP (type=customer) for `/me`; phone+OTP+device-binding (type=staff) for `/staff-app`

## Implemented

### Iter 1 — Foundation · Auth + RBAC + Modules 1-3 · 36/36 + 7/7
### Iter 2 — Modules 5-10 Ops & Field Ops · 41/41 + 6/6
### Iter 3 — Modules 11-12 Fraud + Finance · 29/29 + 5/5
### Iter 4 — Modules 4/13/14/15/16 CRM, Analytics, Certs, Settings, Franchise · 43/43 + full frontend
### Iter 5 — Customer Mobile App `/me` · 23/23 + full mobile flow
### Iter 6 (2026-04-21) — Field Staff Mobile App `/staff-app`
- **Phone+OTP login** with device-binding (first login binds, subsequent different device → 403)
- **Duty lifecycle**: start-duty (attendance + staff.status=on_duty + initial GPS ping) → periodic ping (60s) → end-duty (aggregate bags/kg + notes + staff.status=active)
- **Task flow**: list today's tasks grouped (In progress / Pending / Done) with customer snapshot · detail with tel: link + Google Maps directions · Start → Scan/Add bag (manual entry flag + fraud alert) → Complete/Miss
- **QR collect**: writes qr_bags.status=collected, collected_by, collected_weight_kg, task_id; auto-computes co2_kg from waste_type_id; auto-starts pending task on first collect; rejects cross-customer QR
- Separate `StaffAuthProvider` (coexists with admin/customer tokens); localStorage keys `rescigo_staff_token`, `rescigo_staff_device`
- **24/24 backend pytest + full frontend mobile flow verified (100%)**

## Core Rules Enforced
- Staff device binding is sticky; admin PUT /api/staff/{id} without device_id resets it
- Cannot start duty twice the same day; cannot end-duty without start; cannot collect on completed task
- QR status can only move forward on LIFECYCLE ordering; manual flag → alert row
- Staff token cannot access admin or customer APIs (verified)

## Backlog

### P0 — Next
- **Government Official public dashboard** (compliance map + public cert verify portal)

### P1
- Replace 60s polling with WebSocket live ping
- Real Razorpay/PhonePe/Zoho SDK calls (stubs in payment_providers.py, **MOCKED**)
- Twilio SMS for all OTP flows (currently dev-only — `dev_otp` returned in API response)
- Native QR camera scan (currently text entry; on mobile, user scans via OS and pastes)
- Online payment from `/me/dues` once gateway is live
- Reconcile end-duty bags against disposal center received-weight (flag mismatch)

### P2
- Gate `dev_otp` field behind `ENV != production`
- Add pagination to CRM list endpoints · encrypt api_keys at rest · cache analytics · PDF Unicode font

## Test Credentials
See `/app/memory/test_credentials.md`

## Key Endpoints (iter-6 delta)
- `POST /api/public/staff/login/otp` · `/login/verify`
- `GET /api/staff-app/me` · `GET /api/staff-app/summary`
- `POST /api/staff-app/start-duty` · `POST /api/staff-app/ping` · `POST /api/staff-app/end-duty`
- `GET /api/staff-app/tasks[/{id}]`
- `POST /api/staff-app/tasks/{id}/{start|collect|complete|miss}`
