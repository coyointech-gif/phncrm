# Service Requests: Customer Search, Single-Request Expand, Full Weekly Schedule & Map & Route Bulk Actions

Operations staff can find any service request by customer and see every request in the weekly schedule. In Map & route they can pick requests by type, filter or radius, then schedule, reschedule, assign or reassign them in one go, and the assigned requests reach the field staff app.

## Who it's for
- Operations and office staff who plan, schedule and dispatch service requests each day.
- Field staff, who receive the assigned requests in their app.

## Core features and experience
- **Customer search (Service Requests page)**
  - One search box finds requests by customer name, customer ID/code or phone number.
  - It works on both the customer-made request list and the combined staff + customer table, together with the filters each list already has.
- **Expand one request at a time (customer-made list)**
  - Each line's "Expand" opens only that request's full card (nearby staff, Schedule, Re-schedule, View SR). Every other line stays minimised.
  - "Expand view" at the top still opens every card at once, and "Minimise list" closes them all.
- **Weekly schedule fix**
  - The weekly schedule on the Service Requests page shows every request for the week, from staff and customers.
  - Each request appears on its scheduled date, or its preferred date if it isn't scheduled yet.
  - Requests with no date at all are listed in an "Undated" group next to the week.
  - The cause of the empty list on rescigo.in is checked in the live logs first, then fixed.
- **Map & route — choosing which requests to show**
  - Request type: Customer-made, Staff-created or All (default All).
  - Filters, which can be combined:
    - Field staff (responsible or assigned)
    - Prepaid (yes/no)
    - District (multi-select)
    - LSGD
    - Health zone
  - The filters apply to both customer-made and staff-created requests.
- **Map & route — radius selection**
  - Pick a customer and enter a radius in km (for example Manjunath, 1 km).
  - Every request whose customer is within that distance of the chosen customer is selected automatically, and the count is shown ("10 requests within 1 km of Manjunath").
  - A circle shows the radius on the map, and single requests can still be ticked or unticked by hand.
- **Map & route — bulk actions on the selection** (shown below the map)
  - **Schedule:** sets a date, and optionally a slot, on requests not yet scheduled.
  - **Reschedule:** moves already scheduled requests to a new date or slot.
  - **Assign field staff:** sets date and staff, in the stop order shown on the route. The requests then appear in that staff member's field staff app for that date.
  - **Reassign:** moves requests from one staff member to another and updates both field staff apps.
  - **After each action:** a result summary shows how many were done and how many were skipped, with a reason for each skip (for example completed or cancelled).

## User flow
1. Staff type a customer's name, ID or phone in the search box to find their requests.
2. In the customer-made list they open a single request with Expand, act on it, then minimise it again.
3. They open Map & route and choose All, Customer-made or Staff-created, then filter by district, LSGD, health zone, prepaid or field staff.
4. They pick a customer, set a radius and see the nearby requests selected on the map.
5. They choose Schedule, Reschedule, Assign or Reassign below the map, set the date and staff, and confirm.
6. The assigned requests appear in the field staff app, and the weekly schedule shows them on their day.

## UI/UX feel
- The same compact Rescigo green operations look, with one-line rows and cards that open in place.
- In Map & route, the filters run in a single bar at the top and the selection count stays visible. The radius circle is drawn on the map and the action buttons sit fixed below it.
- Clear confirm dialogs for each bulk action, with a short summary of the result.

## Implementation phases
- **Phase 1 (MVP, built now):**
  - Customer search on both lists.
  - Expand for a single request.
  - Weekly schedule fix showing all requests, plus the Undated group.
  - Map & route: request type, filters, radius selection, and the four bulk actions sent to the field staff app.
- **Phase 2:** saved filter presets in Map & route, picking a radius by dropping a pin anywhere on the map, and a best stop order built automatically for each staff member's day.
- **Phase 3:** WhatsApp notice to customers when their request is scheduled or moved, a load-balancing suggestion across staff, and a weekly schedule you can drag and drop.

## Assumptions
- The empty weekly schedule is on the live site. Its cause is confirmed from the live logs before the fix.
- The weekly schedule places each request on its scheduled date, else its preferred date. Requests with neither go in "Undated". Cancelled and deleted requests are left out.
- Assigning sets the date and field staff in the route's stop order; no vehicle is chosen in this step.
- Radius is measured as straight-line distance from the chosen customer's saved location. Requests whose customer has no saved location can't be picked by radius, and the count shows how many were left out.
- The search matches part of a name, ID/code or phone, and ignores spaces and the +91 prefix in phone numbers.
- Completed and cancelled requests are never changed by bulk actions; they are skipped and counted.
- Reassigning removes the requests from the previous staff member's app for that date.
- The Field staff filter matches either the request's assigned staff or the customer's responsible staff.
