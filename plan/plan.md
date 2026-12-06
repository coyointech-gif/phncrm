# Customers List: Fast, Reliable Loading on rescigo.in

The Customers list in Customer Management stops opening on rescigo.in and keeps waiting for minutes. This plan finds the exact cause in the live server logs, then makes the list open in a few seconds without losing any of the recent features.

## Who it's for
- Admins, office staff and customer managers who open the Customers list many times a day to find customers, check dues and delays, send payment links and schedule services.

## Core features and experience
- **Cause confirmed from the live site first**
  - Before any change, the live logs, the database and server memory/CPU are checked. The check covers how long the customer list request takes, whether it times out, its size, and whether the servers restart or run out of memory.
  - The result is reported in plain words, including whether a bigger server plan (more memory) is actually needed. The working assumption is that it is not, and that the cause is how much work one list request does.
- **List opens fast, page by page**
  - The list shows 50 customers per page, with page controls at the bottom (first, previous, next, last, and "page X of Y").
  - The total count, stat cards (Total, With GPS, Without GPS, Without package, Delayed), search, every filter and every sort still cover all customers, not only the visible page.
  - New sorts (highest due, newest due, new/old customers, VIP first, wallet) and delay sorts give the same order as today across all customers.
- **Lighter work per request**
  - Due amounts, service delays and wallet balances are worked out once and reused for a short time, not recalculated for every customer on every load.
  - Search waits until typing pauses, so each keystroke does not reload the list.
  - Stat cards load separately, so the table can appear before the numbers.
- **Map view and CSV still cover everyone**
  - The map loads its own light list (location, status, vehicle access, name, due) for all customers that match the filters, only when "Map view" is opened.
  - "Only ticked customers" still narrows the map to ticked rows.
  - Export CSV downloads every matching customer, not just the visible page, with all current columns (delays, total due, wallet).
- **Clear loading and error states**
  - A loading indicator shows while the page loads.
  - If the server does not answer within 20 seconds, a clear message with a "Retry" button appears instead of an endless wait.

## User flow
1. Staff open Customer Management → Customer List; the first 50 customers appear within a few seconds.
2. They search, filter or sort; results update for all customers and show page 1 of the new result.
3. They move between pages, open Map view or Export CSV, which cover all matching customers.
4. Pay link / QR, the schedule icon, View and the other row actions work exactly as today.

## UI/UX feel
- Same Rescigo customer list look; only page controls and a loading or retry state are added.
- Stat cards and the "results" count stay at the top.

## Implementation phases
- **Phase 1 (MVP, built now):**
  - Live-site root cause check (logs, timings, memory/CPU, restarts), reported in plain words with a memory upgrade recommendation (yes/no).
  - Fix for the confirmed cause.
  - 50-per-page list with all filters, sorts and totals covering every customer.
  - Cached dues, delays and wallet values, a search that waits for typing to pause, and separate stat loading.
  - Map and CSV covering all matching customers, plus loading, timeout and retry states.
- **Phase 2:** remember each staff member's last filters, sort and page; a "rows per page" choice (25/50/100).
- **Phase 3:** a speed monitor for the slowest pages, with an alert to admins when a page takes longer than 10 seconds on the live site.

## Assumptions
- The questions about other slow pages and page-by-page loading were not answered, so the recommended choices apply. Only the Customers list is affected, and page-by-page loading (50 per page) is accepted.
- The slowness comes from the work done for each list request (thousands of customers, each with dues, delays and wallet). Lack of memory is not assumed to be the cause. If the live check shows memory is the real limit, the plan will say so before anything else is changed.
- The figures shown (dues, delays, wallet) may lag new payments or bills by up to 2 minutes, the same as on the Service Requests pages.
- Ticking customers works within the visible page, and ticks are kept while moving between pages.
- No customer data is changed by this fix.
