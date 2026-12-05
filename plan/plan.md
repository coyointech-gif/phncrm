# Google Sheet Sync: Clear, Readable Tabs with Confirmed Payments

The nightly "Rescigo Daily Operations" Google Sheet is rebuilt so every tab is easy to read. Clear, named columns come first, with names in place of internal codes and plain dates and amounts. Payment status matches what Razorpay has actually received.

## Who it's for
- The owner and managers who read the sheet each day, or use it through ChatGPT, to check operations and money.
- Office and finance staff who look up a customer, a request or a bill without opening the app.

## Core features and experience
- **Readable columns first on every tab**
  - Each tab starts with a fixed set of clear columns in a sensible order, with plain headings such as "Request no", "Customer", "Phone", "Service date", "Assigned staff", "Amount", "Payment status".
  - Every other field the app holds follows after these columns, under a divider heading "More details". Nothing is lost.
- **Names instead of codes**
  - Staff, customers, packages, vehicles, districts, LSGDs, wards and health zones show their names, not long internal IDs. The same applies to linked bills, requests and tasks.
  - Linked records show their number, for example "RSG-INV-2026-005809" or "SR2601595", in place of their internal ID.
  - Internal IDs are kept only in the "More details" section, at the far end.
- **Plain values**
  - Dates use DD-MM-YYYY, and date-and-time fields use DD-MM-YYYY HH:MM in India time.
  - Amounts are in rupees with two decimals, and yes/no fields read "Yes" or "No".
  - Lists, such as several staff or items, are joined into one readable line, never raw code-like text.
  - Long text such as addresses and notes stays in one cell and is not cut off. Column widths are set so headings and values can be read.
- **Clear first columns for each main tab**
  - **Service Requests:** Request no, Created on, Source (Customer app / Office / Auto-schedule), Status, Priority, Customer, Customer code, Phone, District, LSGD, Ward, Health zone, Package, Preferred date, Scheduled date, Slot, Assigned staff, Vehicle, Completed on, Bill no, Bill amount, Payment status, Service delay (days), Customer due.
  - **Tasks / Field Tasks:** Date, Task no, Customer, Phone, Address, Staff, Vehicle, Status, Started at, Completed at, Request no, Bill no.
  - **Invoices:** Bill no, Bill date, Service date, Customer, Customer code, Phone, Package, Items summary, Subtotal, GST, Total, Paid, Balance due, Payment status, Paid on, Payment method, Razorpay payment ID, Served by, Request no.
  - **Payments / Transactions:** Date and time, Bill no, Customer, Phone, Amount, Method, Status, Razorpay payment ID, Recorded by / source.
  - **Customers:** Name, Customer code, Phone, Type, Status, Package, District, LSGD, Ward, Health zone, Responsible staff, Waste service delay, Health service delay, Amount due, Joined on.
  - **Field Staff / Office Staff:** Name, Role, Phone, Base location, Status, Vehicle.
  - **Tickets, Chats and the other existing tabs:** the same rules apply, with their own key columns such as number, date, customer, status and staff first.
- **Payments confirmed before each sync**
  - Before writing the sheet, the app first asks Razorpay about recent unpaid bills that have a payment link, and records any payments that were missed.
  - Bills such as sameera joseph's RSG-INV-2026-005809 then show "Paid" in both the app and the sheet.
  - The sheet shows only payments the app has recorded, so it always matches the Finance screens.
- **Rebuild every tab fresh**
  - On the first sync after this change, every existing tab is cleared and rewritten in the new layout. The sheet keeps the same link and tab names.
  - A "Read me" tab explains each tab, its key columns and when it was last updated.
- **Admin sync panel**
  - "Sync now" runs the payment check and then rebuilds the sheet.
  - The last run shows rows written per tab, the number of missed payments recovered and any errors in plain words.

## User flow
1. At 11:30 PM India time each night, or when an admin presses "Sync now", the app first checks Razorpay for missed payments.
2. It then rewrites each tab with clear columns first, names instead of codes and plain dates and amounts.
3. Staff open the sheet and read the first columns directly. If they need more, they scroll to "More details".
4. The sync panel shows when the sheet was last updated and how many payments were recovered.

## UI/UX feel
- Bold, frozen header row and a frozen first column on each tab.
- A shaded "More details" divider column so the raw section is visibly separate.
- Payment status cells coloured: green for Paid, amber for Partial, red for Unpaid.
- Neat column widths, wrapped long text and no truncated codes.

## Implementation phases
- **Phase 1 (MVP, built now):**
  - Clear columns first, followed by all remaining fields, on every tab.
  - Names in place of codes, plain dates and amounts, and the Read me tab.
  - Razorpay payment check before each sync.
  - Full rebuild of all tabs on the next sync.
  - Header formatting and payment status colours.
- **Phase 2:** a daily "Summary" tab, with requests by status, today's bills, money collected and dues by age band. Also a "Dues" tab listing customers with unpaid bills, oldest first.
- **Phase 3:** let admins choose and reorder the columns for each tab from the app. Add an optional hourly light sync for the Service Requests and Invoices tabs.

## Assumptions
- The same connected Google account, sheet and tab names are used; only the contents and layout change.
- "Rebuild fresh" means each tab is fully cleared and rewritten on each sync. No manual edits made inside the sheet are kept.
- Internal IDs are not deleted from the sheet. They move to the "More details" section so ChatGPT and lookups can still use them.
- The Razorpay check covers unpaid bills with a payment link from the last 45 days, the same window the app's own catch-up check uses.
- Deleted records stay out of the sheet, as today. Cancelled records stay in, with their status shown.
- The existing tab history windows, such as Chats for 90 days, are unchanged.
- Times are shown in India time.
- The read-only ChatGPT access already built keeps working unchanged.
