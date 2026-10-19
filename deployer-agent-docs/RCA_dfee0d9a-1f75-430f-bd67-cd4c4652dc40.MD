# RCA — rescigo-master-panel: Customer Details tabs show "no data"

## Reported problem
On www.rescigo.in, Customer Management → open any customer → Customer Details: all tabs (Overview, Smart Data, Activity Timeline, Service History, Waste Analytics, Payment Behaviour, QR Bag Tracking, Complaints, Risk & Compliance, Rewards) show no data. These tabs are fed by `GET /api/customers/{cid}/profile` plus `/special-zones`, `/special-collection-dates`, `/api/crm/customers/{id}/wallet`, `/api/customers/{id}/bag-summary`, `/api/customers/{id}/rewards`, `/api/auth/users`. In preview `/profile` returns 200 in 0.08–0.3s.

## Which build is live
Active run `dfee0d9a-1f75-430f-bd67-cd4c4652dc40`, image `...customers-app@sha256:fd9231079d17...`. Type = **secret_reuse** (trigger: secret_change, 2026-10-16). It REUSED the image built by redeploy `b87cfe5b` (2026-10-15 23:28). No deploy is currently in progress. So the freshest CODE actually built/shipped is from `b87cfe5b`; the last event was only a secret change that reused that image.

## Evidence from prod logs (run dfee0d9a)
- **Every listed endpoint returns HTTP 200 in prod.** Over the last 180 min: 256× 200, 0× 500. Repeated successful entries for:
  - `GET /api/customers/{id}/profile` → 200
  - `GET /api/customers/{id}/special-zones` → 200
  - `GET /api/customers/{id}/special-collection-dates` → 200
  - `GET /api/crm/customers/{id}/wallet` → 200
  - `GET /api/customers/{id}/bag-summary` → 200
  - `GET /api/customers/{id}/rewards` → 200
  - `GET /api/auth/users` → 200
  - (also `GET /api/crm/customers/{id}/smart-profile` → 200)
- **No 500, no 403, no timeout, and no traceback tied to `/profile` or any of the listed endpoints.**
- The only non-200s are: `GET /health` → 404 (internal probe; this app does not serve /health — benign) and `GET /api/me/special-collection-dates` → 401 (unauthenticated **customer-app** polling, a different `/api/me/*` endpoint family — unrelated to the CRM Customer Details page).
- Over the last 1440 min the ONLY ERROR-level logs / tracebacks (144 of them) are a background job: `payment_providers - ERROR - Razorpay order.payments failed for order_TpFbJ3Is5YN1bP`, firing ~every 30 min. This is a Razorpay payment-reconciliation task and is **completely unrelated** to the customer profile endpoints.
- Note: uvicorn access logs do not record per-request latency, but there is no timeout signature — requests complete with 200 interleaved normally.

## Data check (prod DB `rescigo-master-panel-test_database`)
- `customers` count = 2961.
- The exact customer the UI requested (`dc04e4ef-0375-42e0-bdc9-79c50ac7ea0c`) exists with real data: name "Shaji J Ptp Nagar Vattiyoorkavu", phone 9846117117, tenant_rescigo_default. So the 200 responses are backed by real data, not an empty DB.

## Root cause
**The backend is NOT the cause.** `/api/customers/{cid}/profile` and all the other listed endpoints are healthy in production — they return HTTP 200 and the underlying data exists. The reported "no data in all tabs" is therefore **not** a 500 / 403 / timeout / traceback. The failure is client-side: the deployed frontend is rendering the 200 responses as empty. The two candidate explanations (both outside the backend) are:
1. A frontend response-shape/parse mismatch in the Customer Details tabs (the component expects a shape the 200 body doesn't match), or
2. The frontend consuming these endpoints was never actually shipped — the live image is a secret_reuse of `fd923107` (built 2026-10-15 by `b87cfe5b`); if a fix was authored after that build, it has NOT gone live (no code redeploy since).

## Suggested fixes
- **Code (E1):** Compare the Customer Details tab components against the actual 200 `/profile` (and `/smart-profile`, `/wallet`, `/bag-summary`, `/rewards`) response shapes — the backend returns 200 with data, so the gap is in how the frontend reads/renders it. Also confirm the latest frontend+backend code was actually deployed; the live image is a secret_reuse of a 2026-10-15 build, so trigger a fresh code redeploy if a fix postdates that.
- **User (test & verify):** On the live site, open DevTools → Network on the Customer Details page, capture the `/api/customers/{id}/profile` 200 response body and any Console error, and hard-refresh / open in incognito to rule out a stale cached frontend bundle.
