# Rescigo Health — WhatsApp CRM

A WhatsApp inbox and broadcast centre inside the Superadmin and Office Staff dashboards. Staff read and reply to WhatsApp messages without leaving the app, and every reply shows who sent it.
Invoices, pickup details, due reminders and prescription/lab-report alerts go out automatically when the superadmin turns them on. Broadcasts can reach any filtered group of customers or partners.

## Who it's for
- **Superadmin:**
  - Sees everything.
  - Turns automatic WhatsApp on or off, overall and per message type.
  - Edits message wording.
  - Approves broadcasts before they go out.
- **Office staff:** see and reply to all WhatsApp chats, send invoices and other documents, and create broadcasts (sent only after superadmin approval).
- **Customers and partners:** receive messages on WhatsApp and reply. Their replies land in the inbox.

## Core features and experience

### 1. WhatsApp Inbox (Superadmin + Office Staff)
- A chat list on the left (unread, open, closed, search by name, phone or MR number) and the conversation on the right.
- **Every outgoing message shows the staff member's name and time**, for example "Replied by Anjali · 10:42 AM". Automatic messages are labelled "Auto".
- A customer side panel, taken from existing records: customer ID or MR number, plan, address and ward, due amount, recent invoices, upcoming pickups or collections, and prescriptions and lab reports.
- **Quick actions inside the chat:**
  - Send invoice (PDF and pay link)
  - Send pickup details
  - Send prescription or lab report
  - Send payment link for the due amount
  - Use a saved quick reply
  - Raise a complaint ticket
- **Partner chats** (doctors, pharmacies, labs) show the partner panel instead: settlements due and recent orders.
- A new message shows an unread badge in the sidebar and plays a sound.
- Unknown numbers can be linked to an existing customer or partner. A number that isn't anyone yet can be saved as a new CRM lead.

### 2. Broadcasts (under CRM)
- **Step 1: pick an audience.**
  - **Customers** or **Partners** (by partner type: doctor, pharmacy, lab and others).
  - Or hand-pick individual people.
- **Step 2: filter, combining any of these:**
  - **Plan:** subscription or plan type, active or expired.
  - **Location:** State, District, Local body (LSGD), Health Zone, Ward.
  - **Payment dues:** has dues, due above an amount, overdue more than N days.
- **Step 3: pick a message template, fill in the variables, attach a file (optional) and preview it.** The recipient count is shown live as filters change.
- **Step 4: send now or schedule.**
  - Office staff submit it as **"Waiting for approval"**.
  - The superadmin approves or rejects it, with a reason.
  - Broadcasts the superadmin creates go out directly.
- A delivery report for each broadcast: sent, delivered, read, failed and replied, with each person's status. Replies land in the inbox.
- People who reply STOP are automatically left out of every future broadcast.

### 3. Automatic messages (Superadmin control panel)
- **Auto-WhatsApp: a master switch.** When it is off, nothing goes out automatically.
- A switch for each message, so each can be on or off on its own:
  1. **New invoice:** invoice PDF, amount and pay link, sent when an invoice is created.
  2. **Pickup / collection scheduled:** date, time slot, staff name and address, sent when a pickup is scheduled or changed.
  3. **Payment due reminders:** sent N days before the due date, on the due date and every N days after. The superadmin sets N.
  4. **Prescription / lab report ready:** a document link, sent when a doctor finalises a prescription or a lab uploads a report.
- **Customize the message:**
  - The superadmin picks which approved template each event uses and maps its blanks to app data (customer name, invoice number, amount, pickup date and others).
  - A live preview shows the final message.
  - A send-a-test button sends it to any number.
- **Per-customer opt-out:** staff can stop automatic WhatsApp for a single customer from their profile.
- **Message log:** every automatic message with its status, and the reason for any failure.

### 4. Paying from WhatsApp
- Invoice and due messages carry the app's **existing payment link**. One tap opens the existing payment page, where the customer can pay by UPI, card or other methods.
- Once paid, the invoice is marked paid automatically through the existing payment flow. A thank-you note appears in the chat thread.
- Partner settlement messages carry the statement PDF only. Partners don't pay through WhatsApp.

### 5. WhatsApp Dashboard
- Today's messages in and out, unread chats and average first-reply time.
- **Replies per staff member.**
- Automatic messages sent, failed and opted-out.
- Broadcasts waiting for approval.

### 6. Settings (Superadmin)
- Connect the 2Factor WhatsApp number: WABA ID, Phone Number ID and the API key, entered through a secure key card.
- Connection test and the incoming-message (webhook) address to give to 2Factor.
- The list of approved templates: name, language, category and its blanks.

## User flow
1. The superadmin connects WhatsApp in Settings, adds the approved templates and switches on the automatic messages wanted.
2. An office staff member creates an invoice. The customer gets the invoice and pay link on WhatsApp, pays, and the invoice turns paid.
3. The customer replies "When is my pickup?". The chat lights up in the inbox, and any office staff member opens it.
4. The staff member taps "Send pickup details", and the reply shows their name.
5. To remind everyone in Ward 12 with dues over ₹500, staff filter by Ward and Dues, choose the reminder template and submit it.
6. The superadmin sees "1 broadcast waiting", previews it, approves it, and it goes out. The report shows delivery, read and replies.

## UI/UX feel
- Inside the existing Rescigo dashboards, with the same logo, red, navy and white colours, sidebar and card styles.
- The chat looks like familiar WhatsApp Web: customer bubbles on the left, Rescigo bubbles on the right, the staff name under each reply, and delivery ticks.
- The broadcast builder is a simple four-step flow, with a live recipient count and a phone-style message preview.
- The automatic-message panel is a clean list of switches, each with an "Edit message" and "Send test" button.

## Implementation phases
- **Phase 1 (MVP, built now):**
  - WhatsApp Settings, the Inbox (read, reply, staff name on each reply, the side panel and quick actions) and the Dashboard.
  - The automatic-message panel with its master and per-message switches: invoice with pay link, pickup details, due reminders, and prescription or lab report ready.
  - Template mapping with preview and test send, the message log and opt-out.
  - Broadcasts to customers or partners with plan, location (state, district, LSGD, health zone, ward) and payment-due filters, plus the approval flow and delivery reports.
- **Phase 2:**
  - Rigo AI suggests replies to staff and gives an after-hours first reply that hands over to a human.
  - Saved audience groups for reuse, and an escalation queue for chats left unreplied.
- **Phase 3:**
  - Staff performance and WhatsApp reports with export, chat labels, and transcript export to PDF.

## Assumptions
- **Provider:**
  - One Rescigo WhatsApp number, connected through your 2Factor account.
  - 2Factor's public documentation only confirms sending approved templates. Two-way chat, files and delivery ticks need 2Factor to share its WhatsApp webhook and session-message details for your account.
  - Template sending works from day one. The rest switches on once a real incoming test message is received; nothing is faked.
- **Templates:** WhatsApp only allows automatic messages and broadcasts through **templates approved by Meta**. "Customize" means choosing the template and filling its blanks from app data. Free-text replies are possible only within 24 hours of the customer's last message.
- **Security:**
  - The 2Factor password and API key pasted earlier in chat must be changed. The new key is entered only in the secure key card.
  - Keys stay on the server and never reach the browser.
- **Data:** customers, partners, invoices, pickups, prescriptions, lab reports, payment links and location fields (state, district, LSGD, health zone, ward) all come from existing records. Nothing is duplicated, and existing data is not changed or reset.
- **Other:**
  - Office staff see all chats, and every reply is stamped with the staff name.
  - The existing payment link and payment page are reused, with no new payment provider.
  - A "payment received" receipt is not sent on WhatsApp (not selected).
  - Chat history is kept indefinitely.
  - Every send, approval and setting change is recorded in the existing audit log.
  - Nothing is published to rescigo.in without your approval.
