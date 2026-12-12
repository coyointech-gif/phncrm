# Rescigo Care — In-Clinic OP + Teleconsultation + Medicine-to-Door Ecosystem

One health platform where a patient sees a doctor in clinic or online — booked ahead or "consult now" — and receives a digital prescription. The medicines and lab tests are then ordered from a nearby pharmacy or lab, paid for, and collected or delivered without leaving the app.
Doctors and clinic staff run their OP and online practice from one workspace; Rescigo Health Operations controls pricing, commission and GST, video, quality and payouts.

## Who it's for
- **Patients and families**: book clinic tokens or video appointments, or talk to a free doctor in minutes. They chat with the doctor, get a prescription and buy what was prescribed without re-typing anything.
- **Doctors**: set clinic and online hours, go "online" for instant consults, and consult by video, voice or chat. They also prescribe medicines and lab tests and follow up.
- **Clinic staff (OP desk)**: run the clinic queue, check-ins, walk-ins, the TV display and pay-at-clinic fees on the doctor's behalf. They cannot prescribe.
- **Pharmacies and labs**: receive prescription orders, edit and quote them, and fulfil them for pickup or delivery.
- **Superadmin / Health Operations**: specialties and fee policy, the instant-consult pool, video provider, commission and GST, refunds, quality and settlements.

## Core features and experience

### A. Patient (customer app)
1. **Find care**: Health → Doctors, with three entry points:
   - **Book clinic visit** (OP token)
   - **Book video consult** (scheduled)
   - **Consult now** (instant, any free online doctor of a chosen specialty such as General Physician, Paediatrics or Dermatology)

   Patients can also search by specialty, name or nearby location.
2. **Doctor profile**: photo, qualifications, registration number, languages, experience, rating, clinic address and map pin, and clinic and video fees. It also shows the next free clinic session, the next free video slot and an "Online now" badge.
3. **Booking**: date → session or slot → clinic or video → patient (self or a family member from the health profile) → reason and symptoms → optional photos or old reports.
   - Clinic visits give a **token number** and an estimated time. The estimate is session start + tokens ahead × minutes per consult, adjusted live and shown as approximate. Clinic visits are paid online or **at the clinic**.
   - Teleconsults are **paid before the call**.
   - Confirmation goes to the bell, phone push and WhatsApp (when switched on).
4. **Consult now**:
   - The patient picks a specialty, describes the problem and pays.
   - Rescigo rings the free online doctors of that specialty, and the first to accept takes the consult: "Dr. Meera is joining…".
   - If no one accepts within the wait time (default 5 minutes), the patient gets an **automatic full refund** or can switch to the next scheduled slot.
5. **Clinic token tracking**: a live card showing "Now serving #12 · You are #15 · ~24 min".
   - Alerts: "3 before you", "You're next" and "Doctor is calling you" (in-app pop-up, bell, phone push, and WhatsApp for "you're next").
6. **Video waiting room**: a device check (camera, mic, network), a live position ("You're next, ~4 min") and pre-consult chat. **Join** lights up when the doctor starts the call. A reminder goes out 15 minutes before scheduled calls.
7. **During the call**:
   - video with switch-camera, mute and speaker
   - **one-tap audio-only**, also suggested automatically on a weak network
   - in-call chat and photo or report sharing
8. **After the consult**:
   - the e-prescription arrives in the app and health record, with **Order medicines** and **Book lab tests** buttons
   - a **free follow-up chat window** (default 3 days)
   - a rating and review
9. **Ordering from any prescription** (e-prescription or uploaded):
   - Choose a **nearby** pharmacy or lab (distance, rating, delivery or pickup, open now) or **search** by name. Then choose **pickup at store** or **home delivery** from saved places.
   - The partner confirms availability, **edits the order** (substitute brand, change quantity, mark unavailable), and adds prices and the delivery fee as a **quote**.
   - The quote screen shows what changed (substitutions in amber, unavailable items struck through). The patient can **Accept & pay**, reject, or ask in the order chat. Pay at store is allowed for pickup.
   - Lab: home sample or lab visit plus a date and time slot. The report returns to the health record.
   - Delivery tracking or a "ready for pickup" alert follows. The pharmacy invoice with prescription details is saved.
10. **Quoted-price approval for uploaded prescriptions**: when Health Ops or a pharmacy quotes an uploaded prescription, My Prescriptions shows the itemised quote with **Accept & pay** in one tap. Accepting creates the pharmacy order automatically.
11. **Refill reminders**: 2 days before a medicine runs out (push, bell, WhatsApp): "Your Metformin 500 runs out on 18 Dec". It offers **Reorder** (same pharmacy order pre-filled), **Stop reminders** for that medicine, or **Book follow-up** when the doctor asked for a review.
12. **My Consultations**: upcoming and past clinic and video visits, with prescriptions, chat history, invoices, refunds, follow-up booking and clear reschedule or cancel rules.

### B. Doctor workspace (partner login)
1. **Practice settings**:
   - clinic OP sessions (days, times, minutes per patient, maximum tokens, walk-in quota, fee)
   - video sessions (days, slot length, fee, maximum per session)
   - instant consult (specialty, fee within the admin price band, maximum per hour)
   - leave and holiday days, languages and follow-up window
   - clinic name, address and map pin
   - signature and letterhead
2. **Online switch**: "Available for instant consults", with an incoming-consult ring (sound and push) and **Accept** or **Pass**.
3. **Today**: one timeline of clinic tokens, video appointments and instant consults, with a live waiting count.
4. **Clinic queue**:
   - Call next, recall, skip or send back, no-show
   - add walk-in, pause or end the session
   - statuses: booked, checked-in, in consultation, done, no-show, skipped
   - the TV display updates live
5. **Consult console**: a split view of the call, the patient's health summary (age, allergies, conditions, current medicines, recent vitals, past prescriptions and reports) and the prescription pad. On a phone, the call sits above swipeable tabs.
6. **E-prescription**:
   - complaints, findings and diagnosis
   - **medicines** (name, strength, dose pattern such as 1-0-1, before or after food, days, quantity), from a searchable list built from pharmacy catalogues or free text
   - **lab tests** from the catalogue
   - advice and a follow-up date
   - **Finish & sign** issues a letterhead PDF, saved to the patient's or family member's record.
   - Teleconsult prescriptions carry a "Teleconsultation" mark and follow the telemedicine rules (blocked medicine categories).
7. **Follow-up chat inbox** within each patient's free window. When it ends, a "Book follow-up" prompt is sent.
8. **Earnings**: by consult type: gross, Rescigo commission, GST, net and payout status.
9. **Staff**: add OP desk staff by phone number. Staff run the queue, check-ins and payments but cannot see prescriptions or notes.

### C. Clinic staff (OP desk role)
- Today's sessions, check-in by token or phone, walk-in tokens, and collecting pay-at-clinic fees.
- Call next on the doctor's behalf, open or cast the TV display, and reschedule patients when the doctor is late.

### D. Waiting-room TV display
- A public full-screen link per doctor or clinic (e.g. rescigo.in/op/dr-anil) plus an embed code for clinic or hospital websites.
- It shows NOW SERVING, the next 5 tokens, the doctor's photo, name and status (in session, on break, ended), with a chime on each call.
- It shows token numbers only, never patient names. The link can be turned off or changed.

### E. Pharmacy and lab partners
- New order request alert → open the prescription → edit items, prices and fee → send quote → on payment, prepare → ready for pickup or out for delivery → delivered.
- Lab: confirm the slot → collect the sample or receive the walk-in → upload the report.
- The partner settlement view shows each order's gross, commission, GST and net.

### F. Superadmin / Health Operations
1. **Settings switches**:
   - OP booking, teleconsult, consult now (and its specialties), pay at clinic
   - maximum instant wait before auto-refund, follow-up chat days, call length limit
   - refill reminders and days before, WhatsApp for OP alerts
   - telemedicine prescription rules (blocked medicine categories for online consults)
2. **Video provider**: **built-in browser video** (default, no account) or a **paid video service** using Rescigo's own account, which is more reliable at scale and can record with consent. Switchable, with a test-call button.
3. **Fees and price bands**: minimum and maximum fees per specialty for clinic, video and instant. Doctors set their fee inside the band.
4. **Commission and GST**:
   - commission % by type: **pharmacy 5%**, **lab 5%**, doctor consults **0%** by default
   - each can be overridden per partner
   - **GST 18% on the commission amount only**, switchable on or off, with "not applicable" per partner
   - every online payment records order value, commission, GST and the partner's net
5. **Doctor onboarding and verification**: registration number, qualification documents, ID and specialty approval. Only verified doctors appear for teleconsults.
6. **Live operations board**:
   - doctors online now
   - instant consults waiting and wait times
   - calls in progress
   - clinic sessions running
   - no-shows
   - failed or dropped calls
   - pending quotes
   - orders by status
7. **Refunds and disputes**: automatic refunds when the doctor doesn't show, no one picks up an instant consult, or the call fails within 2 minutes. Manual refunds need a reason. Every refund shows on the patient's invoice.
8. **Quality**: ratings per doctor, call-quality flags, complaint tickets linked to the consult, and low-rated doctors highlighted.
9. **Settlements**: per doctor, pharmacy and lab for a period: gross, commission, GST and net, with each payout marked paid. Pay-at-clinic and pay-at-store commission shows as owed by the partner. Partners see the same breakdown.
10. **Reports**:
    - consults by type and specialty
    - no-show rate
    - prescriptions issued and converted to medicine or lab orders
    - revenue and commission
    - average wait

## User flows
- **Clinic OP (patient)**: Book clinic visit → session → token #15, ~11:40 am → live tracking and alerts → TV display at the clinic → consult → e-prescription → order medicines or lab tests → pickup or delivery.
- **Scheduled video (patient)**:
  1. Book video consult → slot → patient and symptoms → pay.
  2. Reminder 15 minutes before → waiting room.
  3. Doctor starts the call (video or audio) → e-prescription.
  4. Order → quote → Accept & pay → delivery.
  5. 3-day follow-up chat.
- **Consult now (patient)**: specialty → symptoms → pay → online doctors rung, first to accept takes it → call → prescription → order. If no one accepts within 5 minutes: auto-refund or switch to the next slot.
- **Refill**: reminder 2 days before running out → Reorder in one tap or Book follow-up.
- **Doctor day**: go online → morning clinic queue with staff → afternoon video slots → instant consults in the gaps → sign prescriptions → answer follow-up chats → check earnings.
- **Pharmacy or lab**: request → edit and quote → paid → prepare → pickup or deliver → settlement net of commission and GST.
- **Health Operations**: approve doctors → set price bands, commission, GST and video provider → watch the live board → handle refunds and complaints → run settlements.

## UI/UX feel
- The existing Rescigo red-and-white customer look continues: rounded cards, 3D illustrations, bottom menu always visible.
- **Consult now** is the hero card on Health: a big red "Talk to a doctor in minutes" with specialty chips and a live "8 doctors online" count.
- **Clinic token card**: a large token number, a progress ring and a "now serving" counter, with timing moving from green to amber when running late.
- **Waiting room**: calm, with a position or countdown ring, a device-check list and chat below.
- **Call screen**: full-bleed video with your own preview in a corner and big round mute, camera, audio-only, chat and end buttons. The audio-only screen shows the doctor's photo and a call timer.
- **Doctor queue** suits one-hand phone use: big Call next, Skip and Done buttons, and clear token chips. On a desktop it is a split view of queue, call, summary and prescription pad.
- **TV display**: a dark screen, very large "NOW SERVING" number, the next 5 tokens and a chime.
- **E-prescription** looks like a printed letterhead (doctor, registration number, clinic, Rx table, tests, advice, signature line), with a "Teleconsultation" mark for online visits.
- **Quote screen**: changes highlighted (amber substitutions, struck-through unavailable items), then one red **Accept & pay** button.

## Implementation phases

### Phase 1 — MVP (built now)
- Doctor practice settings (clinic sessions, video slots, instant availability, leave, clinic location, staff) and the doctor verification gate
- Patient booking for clinic tokens (online or pay at clinic) and scheduled video (pay before call)
- Consult now: specialty pool, ringing online doctors, first-accept wins, auto-refund on timeout
- Waiting room, browser video with audio-only fallback, in-call chat and file sharing, follow-up chat window
- Clinic queue for doctor and staff, patient token tracking and alerts, public TV display plus embed
- E-prescription with telemedicine rules, saved to the health record
- Send a prescription to a nearby or searched pharmacy or lab → partner edits and quotes → Accept & pay → pickup or delivery; lab slots and report return
- Quoted-price approval for uploaded prescriptions; refill reminders with one-tap reorder
- Health Operations: all settings switches, video provider switch (built-in by default; paid provider ready once its account is added), price bands, commission and GST, refunds, live board, settlements and reports

### Phase 2 — Connected care record
- A combined health timeline (visits, prescriptions, lab reports, vitals, vaccinations), shareable with any doctor by link or QR
- Combined lab reports: results from all labs merged into trend charts (HbA1c, lipids, TSH…) with out-of-range highlights
- Home vitals check-ins (BP, sugar, SpO2, weight) and nurse visits feeding the doctor console
- Call recording with consent (paid video provider) and consult summaries
- Equipment rental suggestions from prescriptions (nebuliser, wheelchair) ordered in the same flow
- Ratings in search ranking, and family care plans with included teleconsults

### Phase 3 — Full ecosystem
- Hospitals and multi-doctor clinics: shared queues and TV displays, front-desk billing, specialist referrals
- Chronic-care programmes (diabetes, BP, pregnancy) with scheduled tele check-ins, tests and refills
- ABHA (ABDM) record linking, insurance cover and claims paperwork
- AI assistant: symptom intake before the call, history summary for the doctor, plain-language report explanations
- Second-opinion and specialist marketplace across cities; partner growth tools (promotions, stock alerts, demand forecasts)

## Assumptions
- Doctors are existing Rescigo partners (doctor type) using the partner login. OP desk staff are partner users added by the doctor, without prescription access.
- Built-in browser video is a direct one-to-one call between the doctor's and patient's browsers. It needs no app or account and does not record. A paid video provider can be switched on later with Rescigo's own account; recording then needs patient consent each time.
- Audio-only is one tap away and suggested automatically on weak networks. Text chat is available before, during and after the call, within the follow-up window.
- Teleconsults are always paid online before the call. Clinic visits can be paid online or at the clinic. Refunds go back to the original payment method or the Rescigo wallet.
- Payments use the provider the app already uses for health bookings (card, UPI, wallet). Rescigo collects online payments and marks partner payouts as paid by hand; there are no automatic bank transfers in Phase 1.
- Commission defaults: pharmacy 5%, lab 5%, doctor consults 0%, all changeable and overridable per partner. GST at 18% applies only to the commission amount, when switched on. On pay-at-store or pay-at-clinic orders, the commission is recorded as owed by the partner.
- Consult now waits 5 minutes before auto-refund. The follow-up chat window is 3 days, and refill reminders go 2 days before running out. All of these can be changed in settings.
- Telemedicine rules are a blocked list of medicine categories that Health Operations maintains. Rescigo does not supply legal advice on these rules.
- The medicine list starts from pharmacy partners' catalogues plus free text; there is no national drug database in Phase 1.
- The TV display shows token numbers only, never patient names.
- WhatsApp alerts reuse the existing 2Factor WhatsApp setup and only send when it is switched on.
- The existing uploaded prescriptions, lab booking, pharmacy cart, notifications (bell, push, WhatsApp), wallet and health profile are reused and extended, not replaced.
