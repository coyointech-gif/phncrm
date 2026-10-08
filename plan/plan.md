# Finance → Invoice Analytics

A new report section in the Finance module. It shows, in one place, how many service requests are created and completed, how many invoices are generated and paid, and how much money is collected or still due, broken down by day, week or month.
It also ranks customers by activity, payments and dues. Every customer opens a full statement, and the whole report can be exported as CSV or PDF.

## Who it's for
- **Management and founders:** overall service and finance health at a glance.
- **Finance team:** reconciliation, collections and follow-up on dues.
- **Operations managers:** service volume and completion trends.
- Access is limited to superadmin, admin, manager and finance roles.

## Core features and experience

**1. Filters (apply to the whole page)**
- Date range picker with quick presets: Today, Yesterday, This week, Last week, This month, Last month, This quarter, Custom.
- Grouping: **Daily / Weekly / Monthly**.
- Source filter: All · Service Requests (waste/hygiene) · Health Service Requests · Health Bookings (doctor / lab / ambulance).
- Further filters: service category, SR status, payment state (Prepaid / Paid / Unpaid / Refunded), payment source (Wallet / Razorpay / UPI / Cash / Manual), and customer search.

**2. Summary cards (totals for the selected range)**
- SRs created · SRs completed · completion rate.
- Invoices generated (count and ₹) · invoices paid (count and ₹).
- Total billed ₹ · total collected ₹ · total outstanding ₹ · prepaid ₹.
- Health bookings created / completed and ₹ collected.
- Average invoice value, and average days from invoice to payment.
- Each card shows the change against the previous period of the same length (for example, this month vs last month).

**3. Trend charts**
- Daily, weekly or monthly lines/bars for SRs created vs completed.
- Invoices generated vs paid (count and ₹).
- Collected vs outstanding ₹.
- Payment source split (wallet, Razorpay, UPI, cash, manual) as a donut chart.

**4. Period table (one row per day, week or month)**
- Columns: period, SRs created, SRs completed, invoices generated (# and ₹), invoices paid (# and ₹), collected ₹, outstanding ₹, health bookings and health ₹.
- A totals row at the bottom.
- Sort by any column; ascending or descending.

**5. Customer analysis**
- Ranked leaderboards (top 10 each) for:
  - most SRs created
  - most SRs completed
  - most invoices generated
  - highest paid ₹
  - highest due ₹
  - most prepaid ₹
- Full customer table with search, sort on every column, and filters (paid only, has dues, prepaid customers, no activity).
  - Columns: customer, code, phone, SRs created, SRs completed, invoices generated, invoices paid, unpaid invoices, billed ₹, paid ₹, due ₹, last payment date, oldest unpaid invoice age (days).
- Paid vs unpaid split: number of fully paid customers, number with dues, and total due.
- Dues ageing buckets: 0–30, 31–60, 61–90 and 90+ days. Each bucket shows its customer count and amount.

**6. Customer statement (click any customer)**
- Header: name, code, phone, wallet balance, and lifetime billed / paid / due.
- Tabs: Service requests · Invoices · Payments · Health bookings.
  - Each row shows its date, number, status, amount and payment details (date, payment ID, source).
- Export this customer's statement as CSV or PDF.

**7. Exports**
- **CSV**: separate downloads for the period table, the customer table and the raw rows behind the summary (SRs, invoices, payments, health bookings). All follow the current filters.
- **PDF**: the user picks one of two styles at export time.
  - **Branded management report:** Rescigo header, date range and filters used, summary cards, chart snapshots, period table, top-customer leaderboards and dues ageing.
  - **Plain data table:** a printable version of the period table or customer table.

## User flow
1. Finance → **Invoice Analytics** in the sidebar.
2. The page opens on **This month, Daily** with all sources included.
3. The user adjusts the date range, grouping and filters; cards, charts and tables update together.
4. The user switches to the **Customers** tab to see leaderboards, dues ageing and the full customer table.
5. Clicking a customer opens their statement.
6. **Export** (top right) → CSV or PDF → for PDF, choose Branded report or Plain table → the file downloads.

## UI/UX feel
- Matches the existing Finance module: clean admin layout with white cards on the warm off-white background and the red/green/amber status colours already used for paid/unpaid.
- Two tabs at the top: **Overview** (cards, charts, period table) and **Customers** (leaderboards, ageing, table, drill-down).
- A sticky filter bar so filters stay visible while scrolling.
- Positive/negative change arrows on cards; money always shown in ₹ with Indian number formatting.
- Works on laptop and tablet; on phones the tables scroll sideways and the cards stack.

## Implementation phases
**Phase 1 — MVP (built now)**
- Everything listed above: filters, daily/weekly/monthly grouping, summary cards, previous-period comparison, charts, sortable period table, customer leaderboards, dues ageing, full customer table, customer statement drill-down, and CSV + both PDF styles.
- Covers waste/hygiene SRs and invoices, health service requests and health bookings.

**Phase 2**
- Saved report views (for example "Monthly dues review").
- Scheduled email/WhatsApp delivery of the branded PDF (daily or monthly) to chosen managers.
- Zone, staff and service-category breakdowns.

**Phase 3**
- Collection forecasting and dues-risk scoring per customer.
- One-click "send reminder / pay link" to customers with dues, straight from the report.
- Year-over-year comparisons and GST summaries.

## Assumptions
- All dates use India time (IST). Weeks run Monday to Sunday.
- **SR created** is counted by the SR's creation date. **SR completed** is counted by the date the SR was marked completed.
- **Invoice generated** is counted by the invoice issue date. **Invoice paid** is counted by its payment date. Prepaid SRs count as paid on the date they were paid.
- **Outstanding/due** means invoices (and health bookings or HSRs with an amount) that are not paid. Cancelled, rejected and deleted records are excluded.
- Refunded health bookings are shown separately and not counted as collected.
- Health service requests and health bookings have no invoices. Their booking amount and recorded payment are treated as billed and paid.
- Health records are matched to customers by customer account. If there is no account, they are matched by phone number.
- Amounts are shown as invoiced, including GST.
- Default view is This month, Daily, all sources. Leaderboards show the top 10.
- The PDF style is chosen at the moment of export.
- PDF charts are snapshots of what is on screen; PDFs are not editable.
- No new external services are needed; the report uses data already in the system.
