# RCA — rescigo.in Operations/Service-Requests slow (>10s, "timeout of 20000ms exceeded")

**Deployment:** rescigo-master-panel  ·  **Active run:** cdbdbaac-7efe-498e-8674-0f7da63dd8d5 (redeploy, the one that added the service-delay enrichment)  ·  **DB:** rescigo-master-panel-test_database  ·  **Tier:** tier_1 "Launch" (CPU 250m req / 500m limit, mem 1Gi/2Gi, 2 replicas)

## Problem statement
After the latest deploy (which added `backend/service_delay.py` + its callers), the Operations → Service Requests page and the customer request inbox take >10s and the frontend errors with `timeout of 20000ms exceeded`. Affected endpoints: `GET /api/service-requests`, `GET /api/operations/sr-inbox`, and `GET /api/customers`. Preview is fast but has tiny data.

## What I verified (evidence)

### 1. The regression is the new `waste_last_dates` aggregation, fired on every list request
`service_delay.waste_last_dates(tid, cids)` runs this on `db.invoices` **once per request**:
```
$match {tenant_id, customer_id:{$in:[cids]}, status:{$nin:[cancelled,void,...]}, payment_status:{$nin:[draft,cancelled]}}
$group {_id:$customer_id, last:{$max:{$substrCP:[ <ifNull service_date/date> ,0,10]}}}
```
Confirmed call sites (grep):
- `service_requests_routes.py:737` (list_requests) — `GET /api/service-requests`
- `sr_inbox_routes.py:495` (sr_inbox) — `GET /api/operations/sr-inbox`
- `customer_routes.py:541` (list_customers) — `GET /api/customers`, called with **all customer ids of the page** (`cust_ids`), plus `health_last_dates` at :542.
All three slow endpoints share exactly this one new call → timing matches "started right after the latest deploy."

### 2. Production data volume (counts)
- `invoices`: **5583** total (all `tenant_rescigo_default`), spanning **1315 distinct customer_id**
- `service_requests`: **1884**
- `customers`: **3250** (all this tenant)
- `health_service_requests`: **0** for this tenant  ·  `health_bookings`: **0** total
  → `health_last_dates` operates on empty collections; it is NOT a contributor. The load is entirely the `invoices` aggregation.

### 3. The intended optimization index was NEVER created (silent conflict)
`ensure_delay_indexes()` (server.py:484, inside a `try/except … logger.warning`) requests:
```
db.invoices.create_index([("tenant_id",1),("customer_id",1)])            # intended key {tenant_id:1, customer_id:1}
db.health_service_requests.create_index([("tenant_id",1),("customer_id",1)])
db.health_bookings.create_index([("tenant_id",1),("customer_id",1)])
```
But production already has an index **named** `tenant_id_1_customer_id_1` whose **key order is reversed**: `{customer_id:1, tenant_id:1}` (listIndexes on all three collections). `create_index` auto-generates the name `tenant_id_1_customer_id_1`, which collides with the existing differently-keyed index → `IndexKeySpecsConflict`, swallowed by the `except … logger.warning`. 

Result: the tenant-leading index the new code assumes **does not exist**; only the pre-existing customer_id-leading index is present. For `list_customers`, where the `$in` carries up to ~thousands of customer ids (near the whole tenant), that index is non-selective — the aggregation effectively scans the tenant's full invoice set and groups it, computing a per-doc `$substrCP` string expression, on every request.
- Index build status: all listed indexes are **complete; no build is in progress** (no partial/in-progress markers in listIndexes). So this is not "index still building."

### 4. Operational symptom: pods saturated, health probes 503
`get_pod_events` on both replicas shows repeated **Liveness/Readiness probe failures with HTTP 503** between 04:18 and 07:59 (`kill_findings`). restart_count=0 (not OOM/not killed), pods Running — i.e. the single-threaded async event loop / CPU is being starved by concurrent heavy aggregations (BSON decode + Python grouping of thousands of docs) under the tier_1 **500m CPU limit** per pod, so even `/health` times out. The customer-search logs show `/api/customers?q=s`, `q=sa`, `q=saj` … firing on every keystroke — each triggers the full aggregation, amplifying the load.
- The 500-errors visible in logs are unrelated (Razorpay/wallet external `ConnectionError`), not part of this issue.

## Root cause
The new service-delay enrichment adds a per-request MongoDB aggregation over `db.invoices` to `/api/service-requests`, `/api/operations/sr-inbox` and `/api/customers`. Under real production volume (5583 invoices / 1315 customers) and with it being called with large, non-selective `customer_id:{$in:[…]}` arrays on every list/typeahead request, it dominates request time and saturates the CPU-limited pods (health probes 503), pushing responses past the 20s frontend timeout. The index intended to make it selective (`invoices {tenant_id:1, customer_id:1}`) was never created because `ensure_delay_indexes()` silently conflicts with a pre-existing index of the same auto-generated name but reversed key order — so the aggregation has no selective index to lean on.

## Limitations (what I could NOT capture)
- I could not retrieve the live query plan or exact per-query `millis`: the read-only mongo tool supports only find/count/distinct/list_*, not `aggregate`/`explain`, and the Mongo **profiler is OFF** (`system.profile` empty), so no slow-query log exists. The >10s figure is from the user report corroborated by the 503 probe failures and the code/index evidence above — the plan is inferred from index metadata, not observed via explain.
- The eph sandbox has no DB credentials, so the timing could not be reproduced there.

## Suggested fixes (for E1 / code)
1. **Bound the enrichment to the visible page.** Paginate/slice rows FIRST, then call `waste_last_dates`/`health_last_dates` with only that page's customer_ids — never pass the full (thousands-long) `cust_ids` in `customer_routes.list_customers`. Also skip / debounce the aggregation for typeahead search (`?q=` keystroke) requests, or gate it behind the existing `lite` flag.
2. **Fix the silent index conflict.** The intended `invoices {tenant_id:1, customer_id:1}` index is not being created. Either (a) drop the stale `tenant_id_1_customer_id_1` index (current key `{customer_id:1, tenant_id:1}`) and recreate in the intended order, or (b) call `create_index(..., name="inv_tenant_customer")` with an explicit non-colliding name, or (c) build an index that actually covers the `$match` ({tenant_id, customer_id, status, payment_status}). Note the current `except: logger.warning` hides this failure — surface it.
3. **Consider denormalizing / caching** the per-customer last-service-date (store on the customer or SR doc, updated on invoice write) instead of re-aggregating `invoices` on every list request — this removes the hot path entirely.
4. (Secondary, mitigation only — not the root cause) tier_1 caps each pod at 500m CPU; raising CPU would reduce the 503s but only masks the regression. Fixing #1–#3 is the real remedy.
