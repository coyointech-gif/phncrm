# QR Bag Inventory: GST, Costs, Clear Bills, Payment Control & Manual Delivery

QR bag sales get GST per batch, a purchase cost per bag that is posted to Expenses, and bills with their own "QRG" number showing batch, range, colour and delivery date. Admins also get a setting so customers can only place bag requests after paying online, and they can mark challans delivered when staff delivered without the app.

## Who it's for
- **Super admins and admins:** manage batches, GST, costs, settings and challans.
- **Office staff:** handle bag requests and challans.
- **Field staff:** see their Store stock correctly in the field staff app.
- **Customers:** request bags in the customer app and pay online first.

## Core features and experience

### 1. ₹1 test batch closed to customers
- The batch "Batch 55D9CB" (TEST000001 → TEST000100) is switched to **Stock only**. Customers stop seeing the ₹1 price straight away.
- Other batches are not changed automatically. Admins switch them with the existing Stock only / Customers badge in Batches.
- Customer bag prices come only from batches marked **Customers**.

### 2. Field staff Store shows the real stock
- The Store tab gets a summary at the top:
  - packets in stock and bags in stock;
  - packets sold and bags sold;
  - bags returned.
- When nothing is in stock, it says so clearly, for example "0 packets in stock · 9 sold (90 bags)", and lists recent sales. A blank screen no longer looks like an error.
- The admin **Assign Stock** view shows the same totals for each holder.
- **What the Batches tab counts mean:** "assigned / delivered / collected" count every bag in a batch. That includes bags sold to customers, so they are not stock left with the field staff. A small note explains this on the batch row.

### 3. GST on QR bags (new and existing batches)
- **Generate tab:**
  - new **GST %** field: 0, 5, 12 or 18, with 18% as the default;
  - new **Price includes GST / Price excludes GST** switch.
- **Batches tab:** each batch shows its GST setting. Admins can edit GST % and inclusive or exclusive on existing batches.
- **Calculation:**
  - **Inclusive:** the bag price stays the same and GST is shown inside it.
  - **Exclusive:** GST is added on top of the bag price.
- The new GST setting applies to every sale and challan bill made after it is set. Bills already issued keep their original amounts.

### 4. Purchase cost per bag → Risk & Finance Expenses
- **Generate tab:** new optional field **Cost per bag (₹)**, the price paid to make or buy the bag.
- When a batch is generated with a cost, one expense is added automatically in **Risk & Finance → Expenses**:
  - category "QR bag purchase";
  - amount = cost per bag × bag count;
  - dated the generation day;
  - the batch name is in the description.
- **Existing batches:**
  - a cost can be added later in Batches, and this creates the expense then;
  - changing the cost updates that expense rather than adding a second one.
- Deleting a batch that was never used also removes its expense.

### 5. QR bag bills: clearer details and a "QRG" number
- Every new QR bag bill gets a number starting with **QRG**, for example **QRG-2026-000001**. These bills come from Customer Assign, bag requests, Store sales and challans.
- Older bills keep their current numbers.
- The bill PDF and e-bill show item details:
  - batch name;
  - waste category and bag colour;
  - QR code range or ranges, for example TEST000011 → TEST000020;
  - number of bags, price per bag, GST % and whether GST is inclusive or exclusive, plus the GST amount;
  - challan number and delivery date.
- Invoice lists and reports keep working and can tell QRG bills apart from service invoices.

### 6. Customer app: pay before the request is placed (on/off)
- A new **Settings** sub-tab is added in QR Bag & Inventory.
- It has a switch: **"Customers must pay online before a bag request is placed."**
- **Switch ON:**
  - the request is saved only after Razorpay confirms a successful payment;
  - if the payment is cancelled or fails, no request is created and the customer sees "Payment not completed — request not placed";
  - office staff see only paid requests as new.
- **Switch OFF:** works as today. The request is created and payment can follow.
- Requests already placed but unpaid are kept. Customers can still pay from the request.
- The switch starts **ON**.

### 7. Challan / E-Bill: mark selected challans delivered
- Office staff can tick one or more challans and press **Mark delivered** in the bulk action bar. This is for orders delivered without the app.
- A short form asks for:
  - **Delivery date** (required);
  - **Delivered by** (field staff or delivery partner, required);
  - **Note** (required, for example "delivered without app update").
- **On confirm:**
  - each challan becomes **Delivered**;
  - its QR bag range is added to that customer as delivered bags, exactly as an app delivery would;
  - the record shows "Marked manually by [office user]", with the date, person and note, in the challan history and audit log.
- Already delivered or cancelled challans are skipped and listed in the result.

## User flow
1. An admin opens **Generate** and enters the batch details plus **GST %**, **inclusive/exclusive** and **cost per bag**. The batch and its purchase expense are created.
2. For existing batches, the admin opens **Batches** and sets GST and cost on each one.
3. The admin opens the new **Settings** sub-tab and checks the "pay before request" switch is ON.
4. A customer requests bags in the customer app. Payment opens. The request appears for the office only after the payment succeeds.
5. The office assigns bags, or the field staff sells a packet from the Store. A **QRG-…** bill is created showing the batch, range, colour, GST and delivery date.
6. For orders already delivered without the app, office staff select those challans in **Challan / E-Bill**, choose **Mark delivered**, and fill in the date, who delivered and a note. The bags move to the customers as delivered.
7. A field staff member opens the **Store** tab and sees their in-stock, sold and returned totals.

## UI/UX feel
- Matches the existing QR Bag & Inventory screens: same tabs, compact tables, green primary buttons and badges.
- GST and cost fields sit on the Generate form next to the price, with a live preview, for example "₹18.00 incl. 18% GST (₹2.75 GST)".
- The Settings sub-tab is one simple card with a clear switch and a one-line explanation.
- Manually delivered challans carry a distinct "Manual" tag so they stand out in the list.

## Implementation phases
- **Phase 1 (MVP, built now):**
  - test batch switched to Stock only;
  - Store stock summary;
  - GST per batch, for new and existing batches;
  - cost per bag and its Expenses entry;
  - QRG bill numbers and detailed bill items;
  - "pay before request" setting;
  - bulk manual "Mark delivered" for challans.
- **Phase 2:**
  - GST summary report for QRG bills (monthly output GST), with CSV;
  - batch profit view (sales minus purchase cost);
  - low-stock alert per holder.
- **Phase 3:**
  - supplier records and purchase orders for bag stock;
  - automatic reorder suggestions;
  - partner app delivery confirmation with PIN.

## Assumptions
- Only "Batch 55D9CB" is switched to Stock only now. All other batches stay as they are until an admin changes them.
- GST choices are 0, 5, 12 and 18%. The default for new batches is 18% inclusive, because the current customer price is assumed to already include GST. Existing batches are set to 18% inclusive until an admin edits them, so the totals customers pay do not change.
- GST changes apply only to bills made after the change. Issued bills are never recalculated.
- The QRG numbers form their own yearly sequence (QRG-YYYY-NNNNNN), separate from the RSG service invoice numbers. Past QR bag bills keep their old numbers.
- The cost expense is one entry per batch, dated the generation day, or the day the cost was added for an existing batch. Editing the cost updates that same entry.
- The "pay before request" switch starts ON. Unpaid requests that already exist stay open for payment.
- Manual "Mark delivered" is limited to super admins, admins, managers and office staff. It always needs a date, the person who delivered and a note.
- The Store summary counts only packets given to that field staff member through Assign Stock. Bags assigned straight to customers are not part of anyone's store stock.
