# RCA — rescigo-master-panel (www.rescigo.in): Finance/Customer lists timing out

## Symptom
Frontend errors "timeout of 20000ms exceeded" / "Network Error" on: Finance → Manual Invoice customer dropdown, Finance → Invoices list, Service Request customer search, Customer Management list.

## Root cause (proven)
The production backend pods are being **OOMKilled** at the tier_0 memory ceiling and restarting, so in-flight requests get 503 / time out. The memory blow-up is driven by the **invoice list endpoint**, which was never bounded the way the customers endpoint already was.

### Evidence
1. **Pods OOMKilled (get_pod_events, active run 8cff7eb3):**
   - `...-kl8xb` last terminated **OOMKilled (exit 137)**, restarts=3, finished 2026-10-15T06:20:16Z
   - `...-qlgjb` last terminated **OOMKilled (exit 137)**, restarts=1, finished 2026-10-15T06:12:29Z
   - Liveness probe failed HTTP 503 (count 109), Readiness probe failed HTTP 503 (count 114) across both pods, last seen 2026-10-15T06:45–06:46.
2. **Tier ceiling (get_tier):** tier_0 "Starter" — memory request 200Mi / **limit 512Mi**, CPU 50m / limit 250m, 2 replicas, HPA off. The OOMKills occur at this 512Mi limit.
3. **Unbounded invoice query (backend/finance_routes.py:962 `list_invoices`):**
   ```python
   limit: int = 100000
   rows = await db.invoices.find(q, {"_id": 0}).sort("created_at", -1).to_list(limit)
   ```
   Loads up to 100,000 FULL invoice documents into memory, with an unindexed filter and an in-memory sort.
4. **Search is an unindexed regex (finance_routes.py:911 `_build_invoice_filter_query`):** case-insensitive `$regex` on `invoice_no`, `customer.name`, `customer.phone`.
5. **No indexes on invoices/payments (mongo_query list_indexes):** `invoices` → only `_id_`; `payments` → only `_id_`. So every invoice list/summary is a full COLLSCAN + in-memory sort.
6. **Type-ahead amplifies it (fetch_app_logs):** the UI fires one request PER KEYSTROKE to BOTH endpoints, e.g. `GET /api/finance/invoices?search=krishnan`, `...krishn`, `...krish`, `...kris` and the matching `/api/finance/invoices/summary?search=...`. Each keystroke triggers a full unindexed scan + a 100k-capped full-doc load. Concurrent keystrokes on 512Mi → OOM.
7. **The team already fixed this exact pattern on customers (customer_routes.py:422):** comment reads `Iter 182 · Production RCA — the previous unlimited `.to_list(100000)``, now `.find(...).limit(5000).to_list(5000)`. `customers` also has 10 proper indexes. The invoice endpoint was never given the same treatment.
8. **Startup backfill (server.py:421):** `asyncio.create_task(backfill_all())` — runs as a background task, so it does NOT block the event loop at boot. However `backfill_all` (prepaid_sync.py) iterates all paid-upfront SRs / health bookings / transactions and does per-row `find_one` against the **unindexed** `payments`/`transactions`/`invoices` collections. It re-runs on every pod restart, so each OOM restart re-launches heavy unindexed scans that compete for the 50m CPU and 512Mi — accelerating the next OOM.

## Exact failing endpoints
- `GET /api/finance/invoices?search=...` — primary offender (unbounded 100k full-doc load + unindexed regex + unindexed sort).
- `GET /api/finance/invoices/summary?search=...` — unindexed `$match` COLLSCAN, fired on the same keystrokes.
- Collateral (same shared pod is OOMKilled / 503 while the above run): `GET /api/customers` (Customer Management list + Manual Invoice dropdown) and the service-request customer-search endpoints. `customers` and `service_requests` themselves are properly indexed; they fail only because the pod is down.

## Collection sizes (modest — this is NOT raw data volume)
invoices 2,413 · customers 2,948 · service_requests 1,019 · payments 907.

## Was the event loop blocked?
No. The prepaid/ledger backfill is launched via `create_task` and does not block startup. The failure is memory exhaustion (OOMKill), not an event-loop stall.

## Fixes
1. **Code (E1):** In `finance_routes.py::list_invoices`, stop loading up to 100,000 full documents — apply the same cap + pagination already used for customers (`.limit(5000)` / server-side paging), and/or a lightweight projection for the search/dropdown path. Apply the same bound to any other invoice list/export path sharing `_build_invoice_filter_query`.
2. **Code (E1) / DB indexes:** Add indexes so the invoice list/summary and the startup backfill stop doing COLLSCANs. Suggested (add to `create_indexes()`):
   - `invoices`: `{tenant_id:1, created_at:-1}` (list sort), plus fields used by backfill lookups (`id`, `service_request_id`, `prepaid_sr_id`, `source_sr_id`).
   - `payments`: `{tenant_id:1, razorpay_payment_id:1, purpose:1}` and `{tenant_id:1, service_request_id:1}`.
   Regex-on-name search won't use a btree index; consider a dedicated search field/text index or prefix-anchored match if search latency must drop further.
3. **User (interim):** Raise the tier in Deployment Panel → Resources. OOMKilled is occurring at the tier_0 512Mi limit; a higher tier buys headroom while the code fix lands. This is mitigation, not the cure — without fix #1 a large enough result set can still exhaust any tier.

## Verification notes
OOMKill + tier ceiling confirmed via get_pod_events + get_tier; the unbounded query, regex search, missing indexes, and startup backfill confirmed by reading the run's source and by list_indexes on the live DB. The OOM itself was NOT reproduced in the sandbox (eph pod has more memory and no live DB/secrets).
