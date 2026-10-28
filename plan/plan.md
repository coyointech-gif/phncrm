# AI Service Analytics: Customer 360° Intelligence Tab

A new **AI Service Analytics** tab on Superadmin → Customer Management → Customer Details. It brings together one customer's service, billing, staff, complaint, health and app-usage history in one evidence-backed report.
An AI summary explains the numbers and suggests how to keep the customer happy. Every figure links back to the records it came from, and the report still works if AI is unavailable.

## Who it's for
- **Superadmin and Admin:** can see every customer.
- **Managers:** see only customers in their own zone or district. This is checked on the server for each request.
- All three roles can view and export reports. Each view and export is recorded in the audit log.

## Core features and experience

**1. AI Executive Summary (top of the tab)**
- A short plain-English overview of the customer: health score (Happy / Watch / At risk), key wins, problems, and 3–5 "how to make them happy" actions.
- Every statement shows the records behind it, for example "Last pickup 42 days ago (SR2600608)" with a link to that record.
- Generated when staff open the tab and saved for 24 hours. A **Refresh** button rebuilds it. If AI is unavailable, the numbers and sections below still load and a notice is shown.

**2. Service History & Frequency (all modules)**
- **One combined service list.** Service requests, field tasks, invoices, health bookings and orders are merged into one list without counting anything twice.
- **Three labels for each service:**
  - **Verified delivered:** there is proof it was done, such as a completed request, completed task or scanned bag.
  - **Billed only:** an invoice exists but there is no service request or proof of completion. As you asked, these still count as a service provided, but carry a "Billed only" label.
  - **Scheduled / Missed / Cancelled.**
- **Numbers shown:** services per month and per module, last service date, last invoice date, days since each, average gap between services, delayed and missed services, average and longest delay, on-time %, and cancellation and reschedule rates.
- **How delay is measured:** days from the scheduled date (or the zone's collection day) to completion. When there is no service request, it is days since the last invoice, as you asked.

**3. Hygiene Collection Analytics**
- Collection frequency against the zone's collection days.
- Waste weights and types, QR bag scans, and bags requested vs delivered.
- Package or subscription details, missed collections and collection proof.
- Unusual gaps or sudden changes in volume are flagged.

**4. Health Service Analytics**
- Pharmacy orders, lab bookings, doctor appointments, ambulance trips, and equipment rentals or sales.
- Shows counts, dates, status and service names (e.g. doctor specialty, lab test names).
- Never shows test results, prescriptions or clinical notes, in the screen, the AI summary or exports.

**5. Daily Care Analytics**
- Medicine reminders set vs taken, family members added, and Daily Care features used.

**6. Invoice, Wallet & Spending**
- Lifetime spend, monthly spend chart, average invoice value, and spend per module.
- Outstanding dues with ageing (0–30, 31–60, 61–90, 90+ days).
- Payments by method, wallet top-ups, wallet use, refunds, discounts and prepaid amounts.
- Totals are cross-checked so a wallet top-up and the payment made from it are not counted twice.

**7. Staff Interaction**
- Staff assigned vs staff who actually did the service, visits per staff member, reassignments, and punctuality (on-time visits).

**8. Tickets, Complaints & Resolution**
- Open and closed tickets, complaint reasons grouped by theme, time to resolve, reopened tickets and escalations.
- Chat conversations count as contact points.

**9. App Engagement & Customer Journey**
- Days active, last opened, screens visited, time per screen and the most-used features.
- Today the app only records partial usage data, such as logins and orders. From launch, the customer app records screen views and time on screen, so this section fills up from that day on.
- Older periods are clearly marked "Not tracked before <date>".

**10. Satisfaction & Retention**
- Ratings and feedback where they exist, a churn-risk signal, and a loyalty or rewards summary.

**11. Upcoming Services & Predictions**
- Confirmed upcoming services (booked requests and the zone's next collection days).
- A separate "Predicted next service" based on past gaps, always labelled "Predicted" and never shown as confirmed.

**12. AI Recommendations & Action Tracking**
- Suggested actions, for example "Call about 2 missed pickups" or "Offer a bag bundle".
- Staff can mark each one Done or Dismissed, add a note and assign a staff member. The history is kept.

**Across all sections**
- Each section shows its main numbers, a trend over time, a "View records" list and a **data-quality badge** (how complete the data is, and what is missing).

**Reports and exports**
- Time periods: 30 days, 90 days, 1 year, lifetime, or a custom date range. These apply to every section.
- **Download PDF** (full report) and **Download CSV/Excel** (the combined service list and each section's records).
- Every report includes when it was generated, how fresh the data is, which sources it covers, what was left out, and how each number was calculated.

## User flow
1. A Superadmin, Admin or Manager opens a customer → **AI Service Analytics** tab.
2. The numbers load straight away. The AI summary appears from the 24-hour saved copy, or is generated with a short "Analysing…" state.
3. Staff change the period (30d / 90d / 1y / lifetime / custom). All sections update.
4. Staff open any figure's **View records** to see the underlying requests, invoices or tickets, and jump to them.
5. Staff act on recommendations (assign, mark done) and export the report as PDF or CSV.

## UI/UX feel
- Matches the current Customer Details style: white cards, red accents, compact numbers in large type, small trend charts.
- Summary card on top, then a sticky row of section links and period filter, then collapsible section cards.
- "Verified", "Billed only", "Predicted" and "Data gap" each have a clear coloured badge so they are never confused.
- Desktop-first, and still readable on a tablet.

## Implementation phases

**Phase 1: MVP (built now)**
- The new tab, with server-side access rules for Superadmin, Admin and Managers (zone- or district-scoped).
- The combined service list: requests, tasks, invoices, health bookings and orders, with no double counting and Verified / Billed only / Scheduled / Missed labels.
- These sections:
  - Executive Summary (AI, evidence-linked, saved 24 hours, Refresh)
  - Service History & Frequency
  - Hygiene
  - Health (service names, no clinical details)
  - Invoice, Wallet & Spending
  - Staff Interaction
  - Tickets & Complaints
  - Upcoming Services (confirmed vs predicted)
  - AI Recommendations with Done / Dismiss tracking
- App usage recording starts in the customer app. The Engagement section shows what has been collected so far and marks earlier gaps.
- Period filters, "View records" lists, data-quality badges, PDF and CSV export, and audit logging of views and exports.

**Phase 2**
- Fuller Daily Care, Satisfaction and Retention analytics.
- Customer journey charts: first screen → booking → payment.
- Period-to-period comparisons, and merging linked or family accounts and multiple service addresses where those links exist.

**Phase 3**
- A management view of portfolio trends across all customers: at-risk lists, overdue customers and top spenders.
- Scheduled report emails, and overnight pre-built summaries for active customers.

## Assumptions
- **Service counting:** an invoice with no service request counts as a service provided but is always labelled "Billed only". It never counts as verified.
- **Delay:** scheduled date (or zone collection day) to completion. Billed-only services use days since the last invoice. Calendar days are used, because no business-day contracts are recorded.
- **On-time:** a service done on or before its scheduled date (or zone collection day).
- **Predictions:** the next expected service is based on the customer's average gap between services, and is always marked as a prediction.
- **Health happiness score:** a 0–100 score from recency, missed or delayed services, unpaid dues, open complaints and app activity. The formula is shown in the report.
- **AI:** the same AI already used for CRM chat suggestions, with no new account or key. It only sees summarised counts, dates and names, never phone numbers, addresses or clinical content.
- **App engagement:** customer app usage is recorded from launch onwards. It isn't created for earlier dates.
- **No changes to existing records:** no existing invoice, booking, payment or request logic or data is changed. Reporting only reads them.
- **Exports:** exports are limited to the same roles and scope as viewing. Health exports carry service names only.
- **Managers:** a manager's scope comes from their assigned zone or district. A manager with no scope set sees no customers in this tab.
