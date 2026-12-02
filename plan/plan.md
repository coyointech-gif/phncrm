# Service Delay Days — Operations, Health Services & Customer List

Each customer gets a "service delay" count: the number of days since their last billed service. The office can see at a glance who is overdue.
The count appears in the Operations service request list, the Health Services Command Centre service requests tab and the Customer Management list. Waste-management and health services are counted separately.

## Who it's for
- Operations and Health Services staff, who decide which pending service requests to schedule first.
- Admins and customer managers, who need to spot customers who have gone too long without a service.

## Core features and experience
- **How delay days are worked out:** today's date minus the service date on the customer's most recent bill that isn't cancelled. Paid and unpaid bills both count. If a bill has no service date, its bill date is used.
  - **Waste management delay:** counts only waste-management operations bills.
  - **Health service delay:** counts only health service bills.
- **Operations, Service Requests list:** each request shows the customer's waste-management delay, for example "Delay 12 d · last 20-11-2026".
- **Health Services, Command Centre, Service Requests tab:** each request shows the customer's health service delay, using the last health service bill date.
- **Customer Management, Customer list:** two separate columns:
  - "Waste service delay": days, plus the last waste-management service date.
  - "Health service delay": days, plus the last health service bill date.
- **Colour bands** (the same on every screen):
  - 0–7 days: green
  - 8–14 days: amber
  - 15–24 days: violet
  - 25–30 days: orange
  - More than 30 days: red
  - Never serviced: blue, labelled "Never serviced"
- **Sorting:** a "Longest delay first" sort, plus shortest first, on all three lists.
- **Filtering:** a delay filter on all three lists with these choices: 0–7, 8–14, 15–24, 25–30, Over 30 and Never serviced. It combines with the filters each list already has.
- **CSV export:** the existing exports gain the delay days and the last service date. The customer list export has both delays.

## User flow
1. Staff open the Service Requests list in Operations or Health Services.
2. Each request shows a coloured delay chip next to the customer.
3. Staff sort by longest delay or filter to "Over 30" to decide what to schedule first.
4. In Customer Management, staff check both delays for each customer and filter to find overdue or never-serviced customers.
5. The delay goes back to 0 the day a new bill with that service date is issued.

## UI/UX feel
- Small rounded chips in the colour of their band, showing the days and, underneath, the last date in small grey text.
- The same chip style is used everywhere so the colours read the same across modules.
- A small colour key next to the delay filter.

## Implementation phases
- **Phase 1 (MVP, built now):** delay days and last dates on the three lists, the colour bands, the sort, the delay filter and the CSV columns.
- **Phase 2:** an "Overdue customers" dashboard card with counts for each colour band, broken down by district or LSGD.
- **Phase 3:** automatic WhatsApp reminders to customers and responsible staff when a customer passes 30 days, plus custom delay thresholds per package.

## Assumptions
- Delay is counted in whole calendar days in India time. The service day itself is day 0.
- A cancelled bill never counts. If a customer's only bills are cancelled, they show as "Never serviced".
- Bills made under Health Services count as health service. Bills for waste collection and QR bags, and any other operations bills, count as waste management.
- On a service request, the delay shown is for the customer, based on their last bill. It is not counted from the date the request was made.
- Completed or cancelled service requests still show the chip, but faded, so attention stays on open requests.
- The colour bands are fixed for now and are not editable in settings.
