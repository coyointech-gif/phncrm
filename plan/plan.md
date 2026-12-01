# Rescigo Health → Google Sheets Daily Sync + ChatGPT Data Access

A daily copy of Rescigo's operations data lands in one Google Sheet each night. ChatGPT can read that sheet for analysis, and a private Custom GPT can also look up live numbers from the app without changing anything.

## Who it's for
- **Owner / super admin:** reviews the day's operations in Google Sheets and asks ChatGPT questions about trends, collections and staff performance.
- **Management and office leads** the owner chooses to share the sheet or the Custom GPT with.

## Core features and experience

### 1. Google Sheets daily sync (Phase 1 – MVP)
- One Google account is connected once from the chat, using a secure sign-in card. No passwords or keys are typed anywhere.
- The app creates one spreadsheet, **"Rescigo Daily Operations"**, with one tab per data type:
  - **Service Requests:** every field available. This includes SR number, source (customer app, office, field staff, public), status and status history times, priority, extra charges, waste types, scheduled date and slot, assigned field staff, customer and location (state, district, LSGD, health zone, ward), prepaid amount and payment status, completion time, and linked invoice.
  - **Tasks:** type, assignee, created by, due date, status, completion time, linked SR or customer.
  - **Tickets:** ticket number, customer, category, issue text, priority, status, assigned staff, created and resolved times, age.
  - **Chats (last 90 days):** conversation, customer or staff, sender, message, time, channel.
  - **Invoices:** invoice number, invoice date, service date, customer, package, waste quantities, extra charges, subtotal, GST, total, paid amount, balance, payment status and mode, Razorpay link status, field staff, approved by.
  - **Payments:** payment date, invoice, customer, amount, mode, reference.
  - **Customers:** full details, including name, phone, email, address, location hierarchy, package, status, wallet balance, outstanding dues, joined date.
  - **Field Staff & Office Staff:** names, roles, status, duty hours, plus a daily performance summary.
  - **QR Bags & Delivery Challans:** bag codes by holder and status, packets, challans.
  - **Daily Summary:** one row added per day with SRs created and completed, invoices raised, amount billed, amount collected, open tickets and new customers.
- **Update rule:** once a day at **11:30 PM India time**.
  - Every tab except Daily Summary is fully refreshed, so statuses always show their latest value.
  - The Daily Summary tab keeps adding rows, which builds history over time.
- **Sync panel** for super admins only, under Admin:
  - shows the connected Google account and a link that opens the sheet;
  - shows the last sync time and result, with row counts per tab;
  - has a **Sync now** button and an on/off switch;
  - lists any tab that failed and why.

### 2. ChatGPT reads the Google Sheet (Phase 1 – guide only, nothing built)
- An in-app help card shows how to connect Google Drive inside ChatGPT, open "Rescigo Daily Operations" and ask questions.
- The card includes a ready-made list of useful prompts. Examples: "Collections this month vs last month by field staff", "Customers with dues over 30 days", "Wards with the most high-priority SRs", "Tickets open more than 3 days".

### 3. Custom GPT with live read-only access (Phase 2)
- A private Custom GPT in the owner's ChatGPT account can call a read-only "Rescigo Data" connection in the app.
- It can look up today's numbers, a customer's history, outstanding dues, SR status and staff performance at any time, not just after the nightly sync.
- It is protected by a secret access key that the super admin creates in the app and pastes into ChatGPT's GPT builder. The key can be revoked or replaced anytime from the admin panel.
- **Read only:** it can never create, edit or delete anything, and every lookup is recorded in the audit log.
- The admin panel shows step-by-step setup instructions and the settings to paste into the GPT builder.

## User flow
1. The owner approves this plan, and a **Connect Google Sheets** card appears in the chat. The owner signs in with the Google account that should own the sheet.
2. The first full sync runs and the sheet link appears in **Admin → Google Sheets Sync**.
3. Every night at 11:30 PM the sheet refreshes automatically. A super admin can press **Sync now** at any time.
4. In ChatGPT, the owner connects Google Drive, opens the sheet and asks questions, following the in-app guide.
5. Phase 2: the owner creates an access key in Admin, builds a private Custom GPT using the shown instructions, and asks live questions.

## How to use ChatGPT better (guidance included in the app)
- **Ask about one tab at a time,** then combine tabs. For example: "Using Invoices and Customers, list the top 20 customers by unpaid balance with ward and field staff."
- **Name the date field you mean:** invoice date, service date or payment date. These give different totals.
- **Ask for a table or chart and a short explanation.** For example: "Show a weekly bar chart of collected vs billed for the last 8 weeks."
- **Save repeat questions** as a GPT instruction or a saved prompt, such as "Every Monday: last week's SRs, collections, overdue tickets, best and worst performing staff."
- **Check surprising numbers against the app's own reports.** The sheet is a nightly copy, so it can lag the app by up to one day.
- **Do not paste the sheet's data into public or shared GPTs.** It contains full customer contact details.

## UI/UX feel
- The sync panel matches the existing Rescigo admin look: a status card, a per-tab row-count table, clear success and failure badges, and one primary **Sync now** button.
- The sheet uses frozen bold header rows, plain-language column names and dates in DD/MM/YYYY. Amounts are plain numbers so ChatGPT and sheet formulas can use them.

## Implementation phases
- **Phase 1 (MVP, built now):**
  - Google Sheets connection.
  - Nightly 11:30 PM sync of all tabs listed above.
  - Daily Summary history.
  - Super-admin sync panel with Sync now, on/off and error list.
  - In-app ChatGPT guide with sample prompts.
- **Phase 2:**
  - Custom GPT live read-only access: access key management, read-only lookup endpoints, GPT setup instructions and audit logging.
- **Phase 3:**
  - Optional extra sheets, such as monthly archive tabs and per-district sheets for managers.
  - A scheduled weekly ChatGPT-ready summary tab.
  - A choice of which tabs and columns to include.

## Assumptions
- Data is copied **one way, from the app to the sheet.** Edits made in the sheet are never read back into the app.
- One spreadsheet holds all tabs, owned by the Google account connected at setup.
- Sync time is 11:30 PM India time. If a nightly run fails, it is not retried automatically; the panel shows the failure and **Sync now** re-runs it.
- Tabs except Daily Summary are fully overwritten on each sync, so the sheet always mirrors the current state of the app.
- Full customer phone, email and address are included, as you chose. Anyone with access to the sheet can see them.
- Chats are limited to the last 90 days. Every other tab includes all records.
- Only super admins can see the sync panel, run Sync now and manage access keys.
- Internal IDs are kept as a column alongside readable names, so rows can be matched across tabs.
- Passwords, OTPs, secret keys, payment card data and internal security fields are never copied.
- Very large tabs are written in batches to stay within Google's limits. If a tab ever nears the limit, the oldest rows are moved to an archive tab and noted in the panel.
- Using ChatGPT with Google Drive requires a ChatGPT plan that supports connectors. Custom GPTs with actions require ChatGPT Plus, Team or Enterprise.
- Sync runs on the live site only after redeployment. Preview syncs to the same connected Google account for testing.
