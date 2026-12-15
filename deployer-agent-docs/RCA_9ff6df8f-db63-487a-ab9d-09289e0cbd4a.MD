# RCA — WhatsApp inbox "No chats yet" on https://rescigo.in (prod)

Deployment: rescigo-master-panel · active run 9ff6df8f-db63-487a-ab9d-09289e0cbd4a · frontend=cloudflare · DB=rescigo-master-panel-test_database

## Problem statement
User reports WhatsApp "not connected": /crm/whatsapp inbox shows "No chats yet" after deploy. Incoming chats only appear after 2Factor POSTs to the app's public webhook. Suspected: webhook never registered with 2Factor, or prod keys/settings missing.

## Verdict
The production app is healthy and the webhook endpoint is live. **No inbound WhatsApp webhook has EVER reached production — 2Factor is not delivering (POSTing) to the production webhook URL.** This is an external-provider configuration issue, not an app outage. A secondary finding: the prod `wa_settings` document is barely configured (only a webhook_token), so the WhatsApp provider settings were never fully saved in production.

## Evidence

### 1) Backend env (present/absent only — values never read)
- TWOFACTOR_WA_API_KEY — PRESENT, non-empty
- TWOFACTOR_WA_WABA_ID — PRESENT, non-empty
- TWOFACTOR_WA_PHONE_NUMBER_ID — PRESENT, non-empty
- PUBLIC_APP_URL — PRESENT, non-empty. Value equals `https://rescigo.in` (apex, NO www). Does NOT equal `https://www.rescigo.in`. Both domains are verified, so both route; but the app builds its webhook URL from the apex host.
- WEBHOOK_CRON_SECRET — PRESENT, non-empty

### 2) Mongo `wa_settings` (count=1, tenant_rescigo_default)
Document contains ONLY: `_id`, `tenant_id`, `webhook_token` = `w1cafBYgBCY6inaaRoKzrLgS5yVeSIt4`.
- mode — ABSENT
- cloud_base — ABSENT
- sender — ABSENT
- webhook_token — PRESENT (value above)
- last_webhook_at — ABSENT (app has never recorded an inbound webhook)
- first_inbound_at — ABSENT (no inbound ever)
- auto.master — ABSENT

### 3) Volume collections
- wa_webhook_events — COLLECTION DOES NOT EXIST (never created ⇒ not a single webhook event ever stored). Latest 'at': N/A.
- wa_conversations — exists, count = 0
- wa_messages — exists, count = 0 (no last-5 statuses/errors to report)

### 4) Backend logs (last 24h, filtered whatsapp|webhook|2factor)
Many `GET /api/crm/whatsapp/...` (conversations, unread-count, dashboard, settings, templates, auto, log, broadcasts) — all HTTP 200. The app UI is polling fine.
**ZERO `POST /api/public/whatsapp/webhook/...` requests.** No 'whatsapp' error lines. ⇒ 2Factor is not calling the webhook.

### 5) Live 2Factor verified_name probe from inside the prod pod — NOT PERFORMED
I have no capability to exec shell commands inside the production pod, and the throwaway sandbox has neither the real secret values nor curl/wget. So I could not reproduce the `GET https://api.2factor.in/<TWOFACTOR_WA_PHONE_NUMBER_ID>` (apikey header) → 200 verified_name check. The relevant keys ARE present and non-empty in prod (see §1), but whether they're VALID / point at the live WABA is UNVERIFIED from my side. The user confirmed this returned "Rescigo Health +91 99956 56290 VERIFIED" in PREVIEW.

### Webhook endpoint reachability (positive control)
`GET https://rescigo-master-panel.emergent.host/api/public/whatsapp/webhook/w1cafBYgBCY6inaaRoKzrLgS5yVeSIt4` → **200 `{"ok":true}`** in 541ms. The route is wired, deployed, and internet-reachable. If 2Factor were POSTing, it would land here and be recorded.

## Root cause
Inbound delivery from 2Factor to the production webhook has never occurred: webhook route is live (200) but there are zero webhook POSTs in logs, the `wa_webhook_events` collection doesn't exist, `wa_conversations`/`wa_messages` are empty, and `wa_settings` has no `last_webhook_at`/`first_inbound_at`. The 2Factor webhook is almost certainly not registered against the production URL (or is pointed at the old preview URL). Compounding it, prod `wa_settings` is missing `mode`, `cloud_base`, `sender`, `auto.master` — the WhatsApp connection was never fully configured/saved in production.

## Fixes
1. (User → 2Factor dashboard/API) Register/point the WhatsApp inbound webhook to the production URL using the prod token:
   `https://rescigo.in/api/public/whatsapp/webhook/w1cafBYgBCY6inaaRoKzrLgS5yVeSIt4`
   (The app's PUBLIC_APP_URL is the apex `https://rescigo.in`; `www.rescigo.in` also works. Use whichever the app displays in its WhatsApp settings so they match.) Then send a test inbound message and re-check the inbox.
2. (User → 2Factor + app) The prod `wa_settings` is only partly populated. Re-open the CRM WhatsApp settings and save the full configuration (mode, sender/phone, cloud_base) so the production record is complete — these likely did not migrate (redeploys don't copy preview data).
3. (User → verify keys) Run the `api.2factor.in/<PHONE_NUMBER_ID>` verified_name check against the PRODUCTION key values (I couldn't). If prod uses a different 2Factor key than preview, the webhook registration must be done under the account that owns the production key.

Note: PUBLIC_APP_URL = apex (no www) vs the www URL referenced in the report — both custom domains are verified and route, so this is not the blocker, but keep the registered webhook host consistent with it.
