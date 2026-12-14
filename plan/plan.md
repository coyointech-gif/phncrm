# Rescigo Master Database & Healthcare Data Governance

A central, verified healthcare catalog inside Super Admin that every doctor, clinic, hospital, lab, pharmacy and equipment partner picks from, instead of typing everything themselves.
Rescigo owns the master catalog. Partners own their own stock, prices and documents, and these are kept separate from the catalog.

## Who it's for
- **Super Admin**: runs the master catalogs, imports data and approves changes.
- **Compliance Officer** (new staff role, assigned by Super Admin): reviews and approves stakeholder documents and licences. Only Super Admin and Compliance Officers can open sensitive documents (PAN, bank proof, licences).
- **Partners** (doctors, clinics, hospitals, labs, pharmacies, equipment rental/sale): pick from the master lists, upload their own certificates and manage their own stock.

## Core features and experience (Phase 1 — MVP)
**1. Master Database section in Super Admin**
- New main menu item, **MASTER DATABASE**, with a dashboard showing record counts per catalog, approval status, recent imports and missing data.
- Every master record has a version, approval status (Draft / Pending / Active / Inactive), source, last-verified date and a full change history (who changed what, and the before/after values).
- Records are switched off (deactivated), never deleted, once anything uses them.

**2. Stakeholder Registry and Compliance**
- A different registration checklist for each category: medical professionals, healthcare establishments, diagnostic services, medicine businesses, equipment businesses, home healthcare and other service partners.
- Common fields include legal and brand name, contact person, verified mobile and email, and PAN (restricted). GST is optional: GSTIN and the certificate are asked for only when GST applies. Location comes from the **existing location hierarchy**. Other fields: address, GPS pin, website, social links, bank account (restricted), and registration and compliance status.
- **Document Type Master**: Super Admin defines which documents each category must upload.
- **Stakeholder Documents**: each document records its category, issuing authority, licence number, issue and expiry dates, file, version, verification status, who verified it and when, any rejection reason, and a renewal reminder date. Files are stored privately.
- **Approval workflow**: the partner submits; the system checks required fields and dates; a Compliance Officer reviews; then the stakeholder is approved, rejected or asked for more documents. Statuses: Verified / Under Review / Rejected / Expired.
- **Expiry automation**: reminders go out before a document expires. Super Admin can choose to suspend a partner when a required licence expires.

**3. Departments, Specialities and Qualifications**
- A four-level medical structure kept as separate concepts: Department → Speciality → Subspeciality → Service. One speciality or service can link to several departments, so nothing is duplicated.
- Pre-loaded with your 20 modern-medicine groups and their specialities, plus Ayurveda, Homoeopathy, Siddha, Unani and Naturopathy & Yoga as separate medical systems. This is marked as Rescigo's own working structure, not an official government classification.
- **Qualification Master**: pre-loaded with your groups (MBBS, BDS, BAMS, BHMS, BSMS, BUMS, MD, MS, DNB, DM, MCh, DrNB, MDS, nursing, pharmacy, physiotherapy, psychology, fellowships and diplomas). Each record has a code, full name, medical system, recognising authority, the professions it applies to, linked specialities and effective dates.
- **Professional Licence Master**: registration types and the authority that issues each one (NMC/State Medical Council, Dental, AYUSH, Homoeopathy, Kerala Nurses and Midwives Council, Kerala State Pharmacy Council, physiotherapy and allied health), with validity and renewal rules.
- A qualification never automatically means the person can register or practise independently.

**4. Medicine Master and Pharmacy Stock**
- Structured in layers: Generic (active ingredient) → Brand and manufacturer → Formulation (form, strength, route, pack) → Regulatory details (schedule H/H1/X/G/NRx/OTC, prescription required, cold chain, CDSCO reference, MRP/NPPA price, GST). Each product also has a therapeutic category, ATC code, barcode, image, package insert, and status (Active / Discontinued / Recalled).
- Pre-loaded with your therapeutic categories as search groups only. Your example medicines (Dolo 650, Glycomet and others) are added as **Draft** records marked "needs verification", and stay Draft until someone checks them.
- Changes to regulatory fields (schedule, prescription required, approval reference) need a second approval.
- **Pharmacy stock**: the pharmacy searches the master by name, generic name or barcode, then adds its own details: batch, manufacture and expiry dates, quantity, purchase and selling rates, MRP, storage location, supplier, invoice reference and reorder level.
- **Expiry control**: alerts at 180, 90, 60 and 30 days (configurable). Expired and recalled batches are blocked from sale everywhere in the app. There are near-expiry and batch stock reports, plus quarantine for recalls.
- If a pharmacy can't find a medicine, it submits it for approval rather than creating a duplicate.

**5. Equipment Master and Partner Equipment**
- Pre-loaded with your 8 equipment categories and their sub-items. Each record covers manufacturer, brand and model, intended use, specifications, CDSCO risk class and licence, power, size and weight, accessories, warranty, maintenance, calibration and sterilisation requirements, user manual, images and image rights, and reference purchase price and rental rate.
- **Partner equipment**: the partner selects a master model and adds individual units (serial number, condition, and maintenance and calibration status). It can then list each unit for rent (per day, week or month, deposit, delivery and installation charges, service area), for sale, or both. Availability: Available / Rented / Repair.
- New models a partner adds go to Super Admin for approval before joining the catalog.

**6. CSV Import Centre**
- One downloadable template per catalog, covering stakeholders, documents, doctors, departments and specialities, qualifications, medicines, pharmacy stock batches, equipment and partner equipment. Hospital/clinic and pharmacy templates are ready now; their import goes live in phase 2. The template pack includes a guide and sample rows marked **MOCK**.
- Process: upload to a holding area → check headers, data types, required fields and links → detect duplicates → preview accepted and rejected rows separately → Super Admin approves → records are saved → you get an import report and history.
- Modes: Insert new / Update existing / Upsert after reviewing changes. Medicine and equipment regulatory changes always need manual approval.

**7. Existing partners**
- Existing doctors, pharmacies, labs and other partners are linked to the new master. Their current details are kept and mapped where they match. A "Complete your profile" checklist then asks each partner for missing items (master selections and required documents) inside their portal.

## User flow
- **Super Admin**: Master Database → open a catalog → add, edit or import → approve → the record is available to all partners. The dashboard flags gaps and pending approvals.
- **Compliance Officer**: Verification queue → open stakeholder → view documents privately → approve, reject or request more → the partner is notified.
- **Partner**: sign up or log in → follow the checklist for their category → choose specialities and qualifications, or medicines and equipment, from the master → upload documents → wait for verification → once approved, manage their stock and listings with only their own details to fill in.

## UI/UX feel
- The existing Rescigo red, navy and white look, using the original Rescigo logo only.
- Super Admin gets a tiled Control Centre: one card per catalog, each showing its record count and status. Each catalog uses dense, searchable tables with filters, side panels for editing, and a change-history drawer.
- Partners see a clean "search the master, then add your details" flow, with the catalog details shown read-only and pre-filled.
- Clear status badges (Verified, Under Review, Rejected, Expired, Draft, Recalled) and expiry countdowns.

## Implementation phases
**Phase 1 — MVP (built now)**: everything in Core features above: Master Database section, Stakeholder Registry and compliance workflow, Compliance Officer role, document expiry reminders, Departments/Specialities/Qualifications/Licences, Medicine Master with pharmacy batch stock and expiry blocking, Equipment Master with serialised partner units and rent/sale listings, CSV Import Centre, and linking existing partners.

**Phase 2**: Hospital & Clinic, Pharmacy and Laboratory directories, seeded by importing Kerala DHS and Clinical Establishment register files you supply, with a separate facilities table (ICU, OT, dialysis and others). Also: nearby search for pharmacies, labs and rental providers on a map; equipment rental operations (bookings, agreements, deposits, delivery, return inspection, damage charges, maintenance and calibration logs); and diagnostic test and lab package masters.

**Phase 3**: Additional masters (procedures, consumables, suppliers, insurers/TPAs, health schemes, ambulance, home care, medical waste, service pricing, regulatory authorities, notification templates). Also: medical coding (ICD-10, SNOMED CT, LOINC, each kept with its official version), connecting a licensed medicine data provider, GSTIN and council verification where official access allows, and expansion beyond Kerala.

## Assumptions
- The existing location hierarchy is reused for every address and location pick. No new location master is built. GPS pins are stored separately from addresses.
- The current database is kept. The PostgreSQL/PostGIS tables you described are recreated as separate collections with the same separation and rules: catalog, documents, partner stock and finance are never mixed, and every partner record is only visible to that partner and to permitted staff.
- Pre-loaded data covers only what you listed (taxonomy, qualifications, licence types, therapeutic and equipment categories). No outside data is fetched automatically. Local bodies, wards, hospitals, medicines and equipment beyond your examples arrive through CSV imports from files you provide.
- Example medicines and any unverified data stay as Draft until checked. Nothing is presented as a complete Indian medicine catalog.
- Compliance Officers can see sensitive documents and approve verifications, but cannot change master catalog records or finance settings.
- Expiry reminders use the existing in-app and push alerts. WhatsApp is used where it's already enabled.
- Bank account and PAN details are shown masked, except to Super Admin and Compliance Officers.
- Nothing is verified automatically against external government portals in Phase 1. Verification is manual, and the officer records where they checked.
