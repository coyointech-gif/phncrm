# Block Bookings: Booking Limits and Gentle Urgency Messages

A new **Block Bookings** tab in Master Control → Collection Schedule, next to Holidays. Admins can close all or part of a day's bookings for chosen areas with their own message. They can also set a daily booking limit that shows polite "slots filling" messages as the day fills up.

## Who it's for
- **Superadmin and office admins** set up blocks and limits per area and date.
- **Customers** booking a service request in the app see the message under the date they pick.
- **Office and field staff** creating service requests for customers see the same message, plus a warning when a day is full.

## Core features and experience

### 1. Block booking (like a holiday, with your own message)
- **Area:** State → District → LSGD → Health zone → Wards. Every level is set to "Select all" by default, and you can narrow it down.
- **Dates:** tick several single dates on a calendar. "Add another date" adds more.
- **Message:** default "All slots booked", and you can edit it. For example: 22/12/2026 – "Service slots booked".
- **Block %:** default 100%.
  - 100% means no bookings that day.
  - Below 100% closes that share of the day's slots. For example, 50% with a limit of 20 means only 10 bookings are accepted. When those are used up, the message shows.
- Each block can be switched on or off, edited, or removed. A list shows every block with its area, dates, message, % and status.

### 2. Floating booking limit (urgency messages)
- **Area:** the same State → Wards picker, "Select all" by default.
- **Dates:** several single dates.
- **Maximum bookings allowed:** default 20 per date for the chosen area.
- **Count:** service requests made by customers in the app plus those made by staff. The card shows both numbers and the total. For example: "Customer 9 · Staff 5 · 14 of 20".
- **Messages by how full the day is.** Each message can be edited:

| Booked | Default message |
|---|---|
| Under 20% | No message |
| 20–49% | "Slots are filling fast" |
| 50–69% | "Only limited slots left" |
| 70% and above | "Last few slots left — book soon" |
| Only 1–2 slots actually left | "Only 1–2 slots left" |
| 100% | "All slots booked for this date" |

- **When the limit is reached:**
  - Customers cannot book that date.
  - Staff can still book. They see a clear warning and must confirm, and that booking is marked as an override.

### 3. What customers and staff see when booking
- The message appears right under the selected date, in a soft, friendly style. It is never alarming or blaming.
- If a date is blocked or full, customers also see the **next 3 open dates** as one-tap chips that move the booking to that date.
- Staff see the same message plus the customer/staff counts for that area and date.

## User flow
1. An admin opens Master Control → Collection Schedule → **Block Bookings**.
2. They choose **Block booking** or **Booking limit** and press **New**.
3. They pick the area (all selected by default), tick the dates and type or keep the message. They set the block % or the maximum bookings, then save.
4. A customer picks a date in the service request form and sees the message for that date. If the date is closed, they tap one of the next 3 open dates.
5. Staff booking for a customer see the message and counts. On a full day they confirm an override.
6. Admins watch live counts on each limit card and edit messages or limits at any time.

## UI/UX feel
- Matches the existing Holidays tab and Master Control styling, with Rescigo red, navy and white.
- Two clear sections, Block bookings and Booking limits. Each rule is a card showing its area, dates, message and a progress bar of the day's bookings.
- A live preview shows exactly how the message will look under the date for a customer.
- Urgency messages use calm colours: amber for "filling fast" and red only for fully booked. Wording is short and polite.

## Implementation phases
- **Phase 1 (MVP, built now):**
  - The Block Bookings tab with both settings: area picker, several single dates, message, block % and maximum bookings.
  - Counts of customer-made and staff-made service requests.
  - Urgency messages under the date in the customer app and the staff service request form.
  - Customers blocked when full and staff allowed with an override, plus the next 3 open dates for customers.
- **Phase 2:**
  - Date ranges and repeating weekdays, for example every Sunday.
  - Copying a rule to other areas.
  - An optional WhatsApp or app notice to customers who already booked a date that later gets blocked.
- **Phase 3:**
  - Suggested limits based on past bookings per ward.
  - A report on how often each message was shown and how many customers moved to another date.

## Assumptions
- **Blocks match Holidays:** blocks apply to new service requests only. Existing bookings on a blocked date are not cancelled or changed.
- **How Block % combines with a limit:** when a booking limit also covers the same area and date, Block % is a share of that limit. Otherwise it is a share of a default 20 per day.
- **Overlapping rules:** the strictest one applies, meaning the lowest number of allowed bookings, and its message is shown.
- **What counts:** only service requests that are not cancelled. Staff overrides count too.
- **When an area matches:** a rule applies when the customer's ward falls inside the selected area.
- **The 70% message is kept truthful:** it says "Last few slots left". "Only 1–2 slots left" appears only when 1–2 slots really remain, so customers are never misled.
- **Messages are in English for now,** and admins can edit every message.
- **Who can change rules:** superadmin and staff with Master Control access. Every change is recorded in the audit log.
