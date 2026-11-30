"""Seed default tenant, admin user and sample data.

Idempotent — safe to run on every backend boot. This is the only way
production-deployed MongoDB gets bootstrapped with the canonical accounts.
"""
import os
import logging
from core import db, hash_password, new_id, now_iso, verify_password


ADMIN_PANEL_ROLES = [
    "superadmin", "admin", "manager", "service_coordinator",
    "office_staff", "office", "hr", "govt",
]


async def seed():
    default_tid = os.environ.get("DEFAULT_TENANT_ID", "tenant_rescigo_default")
    default_name = os.environ.get("DEFAULT_TENANT_NAME", "Rescigo Health (Default)")
    admin_email = os.environ["ADMIN_EMAIL"].lower()
    admin_password = os.environ["ADMIN_PASSWORD"]
    super_email = os.environ.get("SUPERADMIN_EMAIL", "").lower().strip()
    super_password = os.environ.get("SUPERADMIN_PASSWORD", "")

    # Tenant
    if not await db.tenants.find_one({"id": default_tid}):
        await db.tenants.insert_one({
            "id": default_tid,
            "name": default_name,
            "status": "active",
            "created_at": now_iso(),
        })

    # Admin user (from ADMIN_EMAIL/ADMIN_PASSWORD) — idempotent, always
    # ensures the account is active + 2FA-enabled + password matches env.
    existing = await db.users.find_one({"email": admin_email})
    if not existing:
        await db.users.insert_one({
            "id": new_id(),
            "tenant_id": default_tid,
            "email": admin_email,
            "password_hash": hash_password(admin_password),
            "name": "Administrator",
            "role": "admin",
            "status": "active",
            "two_factor_enabled": True,
            "created_at": now_iso(),
        })
    else:
        # Always converge to env: correct password, role, status, 2FA on.
        update = {"role": "admin", "status": "active",
                  "two_factor_enabled": True}
        if not verify_password(admin_password, existing.get("password_hash", "")):
            update["password_hash"] = hash_password(admin_password)
        await db.users.update_one(
            {"email": admin_email}, {"$set": update},
        )

    # Superadmin user (from SUPERADMIN_EMAIL/PASSWORD) — idempotent
    if super_email and super_password:
        s_existing = await db.users.find_one({"email": super_email})
        if not s_existing:
            await db.users.insert_one({
                "id": new_id(),
                "tenant_id": default_tid,
                "email": super_email,
                "password_hash": hash_password(super_password),
                "name": "Super Administrator",
                "role": "superadmin",
                "status": "active",
                "two_factor_enabled": True,
                "created_at": now_iso(),
            })
        else:
            update = {"role": "superadmin", "status": "active",
                      "two_factor_enabled": True}
            if not verify_password(super_password,
                                    s_existing.get("password_hash", "")):
                update["password_hash"] = hash_password(super_password)
            await db.users.update_one(
                {"email": super_email}, {"$set": update},
            )

    # Secondary test users (for role testing)
    test_users = [
        ("manager@rescigo.health", "Manager@123", "Ops Manager", "manager"),
        ("office@rescigo.health", "Office@123", "Office Staff", "office_staff"),
        ("coordinator@rescigo.health", "Coord@123", "Service Coordinator",
         "service_coordinator"),
        ("hr@rescigo.health", "Hr@123", "HR Manager", "hr"),
    ]
    for email, pw, name, role in test_users:
        if not await db.users.find_one({"email": email}):
            from staff_id_service import generate_staff_code
            code = None
            if role in ("office", "office_staff", "manager", "hr"):
                code = await generate_staff_code(default_tid, role)
            await db.users.insert_one({
                "id": new_id(),
                "tenant_id": default_tid,
                "email": email,
                "password_hash": hash_password(pw),
                "name": name,
                "role": role,
                "status": "active",
                "staff_code": code,
                "two_factor_enabled": True,
                "hourly_rate": 200.0 if role == "manager" else 150.0 if role == "hr" else 100.0,
                "base_salary": 0.0,
                "daily_hours": 8.0,
                "created_at": now_iso(),
            })

    # Universal 2FA migration: ensure every admin-panel user is 2FA-enabled
    # unless they have an explicit two_factor_enabled=False opt-out.
    await db.users.update_many(
        {"tenant_id": default_tid,
         "role": {"$in": ADMIN_PANEL_ROLES},
         "two_factor_enabled": {"$exists": False}},
        {"$set": {"two_factor_enabled": True}},
    )

    # Branding — seed `public_app_url` so e-bill / login URLs use the
    # production custom domain. Honoured by `_public_base_url_for_tenant`
    # in finance_routes.
    public_app_url = os.environ.get("PUBLIC_APP_URL", "").strip()
    if public_app_url:
        await db.branding.update_one(
            {"tenant_id": default_tid},
            {"$set": {"public_app_url": public_app_url, "updated_at": now_iso()},
             "$setOnInsert": {"tenant_id": default_tid, "created_at": now_iso()}},
            upsert=True,
        )

    # Training categories — ensure the 3 canonical audiences exist (idempotent)
    canonical_cats = [
        ("Customer Training", "customer", "Safety, segregation & compliance training for healthcare customers.", 1),
        ("Staff Training", "staff", "Operational training for collection, handling, and processing staff.", 2),
        ("Official / Government Training", "official",
         "Compliance oversight and regulatory training for pollution boards and government officials.", 3),
    ]
    for name, audience, desc, order in canonical_cats:
        await db.training_categories.update_one(
            {"tenant_id": default_tid, "slug": audience},
            {"$setOnInsert": {
                "id": new_id(), "tenant_id": default_tid,
                "name": name, "slug": audience, "audience": audience,
                "description": desc, "order": order, "is_active": True,
                "created_at": now_iso(),
            }},
            upsert=True,
        )

    # Demo course + modules + videos + exam (idempotent — only seeds if no
    # courses exist yet for this tenant so admins can wipe + reconfigure).
    if await db.training_courses.count_documents({"tenant_id": default_tid}) == 0:
        cust_cat = await db.training_categories.find_one(
            {"tenant_id": default_tid, "slug": "customer"}, {"_id": 0, "id": 1},
        )
        if cust_cat:
            course_id = new_id()
            await db.training_courses.insert_one({
                "id": course_id, "tenant_id": default_tid,
                "category_id": cust_cat["id"],
                "name": "Biomedical Waste Segregation · Essentials",
                "description": ("Learn the colour-coded segregation system, safe "
                                "handling, and basic storage protocols as per "
                                "BMW Rules 2016."),
                "audience": "customer", "duration_minutes": 20,
                "is_paid": False, "price_paise": 0, "pass_threshold": 100,
                "order": 1, "status": "published",
                "cover_image_url": None, "created_at": now_iso(),
            })
            m1 = new_id(); m2 = new_id()
            await db.training_modules.insert_many([
                {"id": m1, "tenant_id": default_tid, "course_id": course_id,
                 "name": "Module 1 · Colour-coded segregation",
                 "description": "Yellow, red, blue, white containers and what goes where.",
                 "order": 1, "created_at": now_iso()},
                {"id": m2, "tenant_id": default_tid, "course_id": course_id,
                 "name": "Module 2 · Safe handling & storage",
                 "description": "PPE, spill response and temporary storage rules.",
                 "order": 2, "created_at": now_iso()},
            ])
            await db.training_videos.insert_many([
                {"id": new_id(), "tenant_id": default_tid, "module_id": m1,
                 "title": "BMW colour-coding in 3 minutes",
                 "youtube_id": "dQw4w9WgXcQ",  # placeholder YT id (demo)
                 "duration_seconds": 180, "order": 1, "created_at": now_iso()},
                {"id": new_id(), "tenant_id": default_tid, "module_id": m2,
                 "title": "Safe handling & PPE protocols",
                 "youtube_id": "ScMzIvxBSi4",  # placeholder YT id (demo)
                 "duration_seconds": 210, "order": 1, "created_at": now_iso()},
            ])
            await db.training_exams.insert_one({
                "id": new_id(), "tenant_id": default_tid, "course_id": course_id,
                "display_count": 5, "retake_allowed": True,
                "questions": [
                    {"question": "Which colour container is used for highly infectious waste?",
                     "options": ["Blue", "Yellow", "Red", "White"], "correct_index": 1},
                    {"question": "Sharps must be disposed in which container?",
                     "options": ["Yellow bag", "Red bag", "White translucent puncture-proof container", "Blue bag"],
                     "correct_index": 2},
                    {"question": "Recyclable contaminated plastics go in which bag?",
                     "options": ["Red", "Yellow", "White", "Blue"], "correct_index": 0},
                    {"question": "How long can biomedical waste be temporarily stored on-site before disposal?",
                     "options": ["4 hours", "24 hours", "48 hours", "72 hours"], "correct_index": 2},
                    {"question": "Which PPE is mandatory while handling biomedical waste?",
                     "options": ["Gloves only", "Mask only", "Gloves + mask + apron + shoe-cover",
                                 "No PPE required"], "correct_index": 2},
                    {"question": "Glass vials with chemical residue go in which bag?",
                     "options": ["Yellow", "Red", "Blue puncture-proof", "White"], "correct_index": 2},
                    {"question": "Who notifies the pollution control board of waste generation?",
                     "options": ["Patient", "HCF operator", "Collection driver", "Ward boy"],
                     "correct_index": 1},
                    {"question": "What does the symbol on biomedical waste containers represent?",
                     "options": ["Recycle", "Biohazard", "Poison", "Radiation"], "correct_index": 1},
                    {"question": "Which of these is NOT biomedical waste?",
                     "options": ["Used syringe", "Blood-soaked bandage",
                                 "Packaging carton of medicine", "Expired vaccine"],
                     "correct_index": 2},
                    {"question": "Chemical liquid waste is disposed via…",
                     "options": ["Flushing down drain", "Authorised CPCB-approved facility",
                                 "Burying in soil", "Open burning"], "correct_index": 1},
                ],
                "created_at": now_iso(), "updated_at": now_iso(),
            })

    # Certificate design defaults
    if public_app_url:
        await db.certificate_designs.update_one(
            {"tenant_id": default_tid},
            {"$setOnInsert": {
                "tenant_id": default_tid,
                "issuing_authority": "Rescigo Health",
                "accreditation_subtitle":
                    "CPCB-Compliant Biomedical Waste Management Partner",
                "numbering_format": "RSG-CERT-{YYYY}-{SEQ:06}",
                "qr_verification_base": f"{public_app_url.rstrip('/')}/verify/cert",
                "validity_period_years": 1,
                "title_customer": "CERTIFICATE OF TRAINING",
                "title_staff": "CERTIFICATE OF COMPLIANCE",
                "title_govt": "CERTIFICATE OF ACCREDITATION",
                "title_partner": "CERTIFICATE OF ACCREDITATION",
                "title_franchise": "CERTIFICATE OF AUTHORIZATION",
                "primary_color": "#0B2B66",
                "gold_accent_color": "#C9A227",
                "legal_statement": (
                    "Issued under the Bio-Medical Waste Management Rules, 2016 "
                    "as an official record of the holder's training and compliance."
                ),
                "created_at": now_iso(),
            }},
            upsert=True,
        )
        # Migration: if the cert design was previously seeded with the old
        # 2-year default + long legal text, upgrade to 1-year + concise text.
        OLD_LEGAL_START = "This certificate is issued under the regulatory framework"
        await db.certificate_designs.update_one(
            {"tenant_id": default_tid, "validity_period_years": 2},
            {"$set": {"validity_period_years": 1, "updated_at": now_iso()}},
        )
        await db.certificate_designs.update_one(
            {"tenant_id": default_tid,
             "legal_statement": {"$regex": f"^{OLD_LEGAL_START}"}},
            {"$set": {"legal_statement": (
                "Issued under the Bio-Medical Waste Management Rules, 2016 "
                "as an official record of the holder's training and compliance."
            ), "updated_at": now_iso()}},
        )

    # Backfill staff_code for pre-existing office/manager/hr users
    from staff_id_service import generate_staff_code
    async for u in db.users.find(
        {"tenant_id": default_tid,
         "role": {"$in": ["office", "office_staff", "manager", "hr"]},
         "$or": [{"staff_code": {"$exists": False}}, {"staff_code": None}]},
        {"_id": 0, "id": 1, "role": 1},
    ):
        code = await generate_staff_code(default_tid, u["role"])
        await db.users.update_one(
            {"id": u["id"]},
            {"$set": {"staff_code": code, "status": "active",
                       "hourly_rate": 0.0, "base_salary": 0.0,
                       "daily_hours": 8.0}},
        )

    # Sample location hierarchy
    if await db.locations.count_documents({"tenant_id": default_tid}) == 0:
        kerala = {"id": new_id(), "tenant_id": default_tid, "name": "Kerala",
                  "type": "state", "parent_id": None, "created_at": now_iso()}
        await db.locations.insert_one(kerala)
        ernakulam = {"id": new_id(), "tenant_id": default_tid, "name": "Ernakulam",
                     "type": "district", "parent_id": kerala["id"], "created_at": now_iso()}
        tvm = {"id": new_id(), "tenant_id": default_tid, "name": "Thiruvananthapuram",
               "type": "district", "parent_id": kerala["id"], "created_at": now_iso()}
        await db.locations.insert_many([ernakulam, tvm])
        kochi = {"id": new_id(), "tenant_id": default_tid, "name": "Kochi Municipal Corp",
                 "type": "lsgd", "parent_id": ernakulam["id"], "created_at": now_iso()}
        await db.locations.insert_one(kochi)
        wards = []
        for i in range(1, 7):
            wards.append({"id": new_id(), "tenant_id": default_tid,
                          "name": f"Ward {i} - Kochi", "type": "ward",
                          "parent_id": kochi["id"], "created_at": now_iso()})
        await db.locations.insert_many(wards)

    # Sample waste types
    if await db.waste_types.count_documents({"tenant_id": default_tid}) == 0:
        samples = [
            ("Plastic", "PET", "PET Bottles", 18.0, 2.5),
            ("Plastic", "HDPE", "HDPE Containers", 16.0, 2.2),
            ("Paper", "", "Mixed Paper", 8.0, 1.1),
            ("Metal", "Aluminium", "Aluminium Cans", 80.0, 9.0),
            ("E-Waste", "", "Small Electronics", 50.0, 3.5),
            ("Organic", "", "Wet Waste", 2.0, 0.4),
        ]
        for cat, sub, name, rate, co2 in samples:
            await db.waste_types.insert_one({
                "id": new_id(), "tenant_id": default_tid,
                "category": cat, "subcategory": sub, "waste_name": name,
                "rate_per_kg": rate, "co2_factor": co2, "created_at": now_iso(),
            })

    # Sample services
    if await db.service_types.count_documents({"tenant_id": default_tid}) == 0:
        for name, t, c in [("Regular Pickup", "regular", 50.0),
                           ("Emergency Pickup", "emergency", 250.0),
                           ("Drop-off Service", "drop", 0.0)]:
            await db.service_types.insert_one({
                "id": new_id(), "tenant_id": default_tid, "name": name,
                "type": t, "base_charge": c, "status": "active", "created_at": now_iso(),
            })

    # Standard extra charges (Iter 39 spec — idempotent upsert).
    # Each has an optional priority mapping that drives auto-attach on SR create.
    standard_charges = [
        # (type, amount, description, priority)
        ("regular_service", 0.0, "Regular Service Charge", "NORMAL"),
        ("emergency", 200.0, "Emergency / High priority charge", "HIGH"),
        ("instant", 100.0, "Instant / Emergency priority charge", "URGENT"),
        ("extra_bag", 18.0, "Extra Bag Charge", None),
        ("packing", 100.0, "Packing Charge", None),
        ("bulk_packing", 500.0, "Bulk Packing Charge", None),
        ("loading_unloading", 200.0, "Loading / Unloading Charge", None),
    ]
    for t, a, d, prio in standard_charges:
        existing = await db.extra_charges.find_one(
            {"tenant_id": default_tid, "type": t}, {"_id": 0, "id": 1, "amount": 1},
        )
        if existing is None:
            await db.extra_charges.insert_one({
                "id": new_id(), "tenant_id": default_tid, "type": t,
                "amount": a, "description": d, "priority": prio,
                "created_at": now_iso(),
            })
        else:
            # Keep amount as configured by admin; only top up missing fields.
            await db.extra_charges.update_one(
                {"id": existing["id"], "tenant_id": default_tid},
                {"$set": {"description": d, "priority": prio}},
            )

    # Distance pricing
    if not await db.distance_pricing.find_one({"tenant_id": default_tid}):
        await db.distance_pricing.insert_one({
            "id": new_id(), "tenant_id": default_tid,
            "base_distance": 3.0, "price_per_km": 12.0, "created_at": now_iso(),
        })

    # Sample products
    if await db.products.count_documents({"tenant_id": default_tid}) == 0:
        for n, p, s in [("Biodegradable Bag Pack (10)", 120.0, 500),
                        ("Compost Starter Kit", 499.0, 50),
                        ("Recycling Bin - 60L", 850.0, 30)]:
            await db.products.insert_one({
                "id": new_id(), "tenant_id": default_tid, "name": n,
                "price": p, "stock": s, "created_at": now_iso(),
            })

    # Sample field staff (iter-14: merged collector/driver → field_staff + supervisor)
    # Force re-seed if any legacy role found
    has_legacy = await db.field_staff.count_documents(
        {"tenant_id": default_tid, "role": {"$in": ["collector", "driver"]}}
    )
    if has_legacy:
        await db.field_staff.update_many(
            {"tenant_id": default_tid, "role": {"$in": ["collector", "driver"]}},
            {"$set": {"role": "field_staff"}},
        )
    if await db.field_staff.count_documents({"tenant_id": default_tid}) == 0:
        from staff_id_service import generate_staff_code
        staff_samples = [
            ("Arun Kumar", "9000000001", "field_staff", "active", 40.0, 8.0),
            ("Meera Nair", "9000000002", "field_staff", "on_duty", 40.0, 8.0),
            ("Suresh T", "9000000003", "field_staff", "active", 45.0, 8.0),
            ("Priya V", "9000000004", "supervisor", "active", 0.0, 9.0),
        ]
        for name, phone, role, status, hr, dh in staff_samples:
            code = await generate_staff_code(default_tid, role)
            await db.field_staff.insert_one({
                "id": new_id(), "tenant_id": default_tid,
                "name": name, "phone": phone, "email": None,
                "role": role, "zone_id": None, "device_id": None,
                "status": status, "staff_code": code,
                "hourly_rate": hr, "base_salary": 18000.0 if role == "supervisor" else 0.0,
                "daily_hours": dh,
                "is_test": True,        # <-- seeded demo record; never syncs to prod
                "created_at": now_iso(),
            })

    # Sample vehicles
    if await db.vehicles.count_documents({"tenant_id": default_tid}) == 0:
        for no, t, cap in [("KL-07-EA-1001", "truck", 2000.0),
                           ("KL-07-EA-1002", "van", 800.0),
                           ("KL-07-EA-1003", "bike", 80.0)]:
            await db.vehicles.insert_one({
                "id": new_id(), "tenant_id": default_tid,
                "vehicle_no": no, "type": t, "capacity_kg": cap,
                "status": "active", "assigned_staff_id": None,
                "current_odometer": 0.0, "created_at": now_iso(),
            })


async def create_indexes():
    await db.users.create_index("email", unique=True)
    await db.users.create_index("tenant_id")
    await db.locations.create_index([("tenant_id", 1), ("type", 1)])
    await db.locations.create_index([("tenant_id", 1), ("parent_id", 1)])
    # Iter-15 migration: older code created a unique index on (tenant_id, phone).
    # Drop it (idempotent) before recreating as non-unique alongside the new
    # normalized-phone unique index below.
    try:
        await db.customers.drop_index("tenant_id_1_phone_1")
    except Exception:
        pass
    await db.customers.create_index([("tenant_id", 1), ("phone", 1)])
    # Iter-15: hard-duplicate guard. partialFilterExpression (not sparse) so
    # that existing rows with phone_normalized == null are excluded from the
    # uniqueness check entirely.
    await db.customers.create_index(
        [("tenant_id", 1), ("phone_normalized", 1)],
        unique=True,
        partialFilterExpression={"phone_normalized": {"$type": "string"}},
        name="uniq_phone_normalized",
    )
    await db.customers.create_index(
        [("tenant_id", 1), ("email_normalized", 1)], sparse=True,
    )
    await db.customers.create_index(
        [("tenant_id", 1), ("ward_id", 1), ("name_normalized", 1)], sparse=True,
    )
    await db.customers.create_index([("tenant_id", 1), ("status", 1)])
    # Iter 167 · guard against duplicate customer ids that caused React
    # duplicate-key ghost rows on the assignment matrix.
    await db.customers.create_index(
        [("tenant_id", 1), ("id", 1)], unique=True,
        name="uniq_tenant_customer_id",
    )
    await db.audit_logs.create_index([("tenant_id", 1), ("timestamp", -1)])
    await db.login_attempts.create_index("identifier")
    await db.field_staff.create_index([("tenant_id", 1), ("phone", 1)], unique=True)
    await db.vehicles.create_index([("tenant_id", 1), ("vehicle_no", 1)], unique=True)
    await db.tasks.create_index([("tenant_id", 1), ("date", 1), ("status", 1)])
    await db.tasks.create_index([("tenant_id", 1), ("assigned_staff_id", 1)])
    await db.qr_bags.create_index([("tenant_id", 1), ("qr_code", 1)], unique=True)
    await db.qr_bags.create_index([("tenant_id", 1), ("status", 1)])
    await db.alerts.create_index([("tenant_id", 1), ("status", 1), ("created_at", -1)])
    # Iter 39 — SR reschedule/reassign history + notifications lookup indexes
    await db.sr_reschedule_history.create_index([("tenant_id", 1), ("service_request_id", 1), ("created_at", -1)])
    await db.sr_reassign_history.create_index([("tenant_id", 1), ("service_request_id", 1), ("created_at", -1)])
    await db.notifications.create_index([("tenant_id", 1), ("recipient_type", 1), ("recipient_id", 1), ("read_at", 1)])
    await db.notifications.create_index([("tenant_id", 1), ("service_request_id", 1)])
    await db.notifications.create_index([("tenant_id", 1), ("invoice_id", 1)])
    # Iter 138 — Customer presence for CRM "Active on app" tag.
    # active_until is an ISO string, so we can't use a native TTL index.
    # A single index on (tenant_id, customer_id) is enough — we upsert
    # by that key and read by customer_id.
    await db.customer_presence.create_index(
        [("tenant_id", 1), ("customer_id", 1)], unique=True,
        name="uniq_customer_presence",
    )
    # Iter 182 · Production RCA — indexes flagged missing on rescigo.in.
    # `/api/customers` full-scans service_requests on every call for the
    # last-serviced aggregation, and sorts customers by updated_at.
    await db.customers.create_index(
        [("tenant_id", 1), ("updated_at", -1)],
        name="tenant_updated_desc",
    )
    await db.service_requests.create_index(
        [("tenant_id", 1), ("customer_id", 1), ("status", 1)],
        name="tenant_customer_status",
    )
    # Assignment matrix filters:
    await db.customers.create_index(
        [("tenant_id", 1), ("responsible_field_staff_id", 1)],
        name="tenant_field_staff",
    )
    await db.customers.create_index(
        [("tenant_id", 1), ("service_days", 1)],
        name="tenant_service_days",
    )
    # Iter 258 · Production RCA — finance/SR lookups were full collection scans.
    _perf_indexes = {
        "service_requests": [[("id", 1)], [("tenant_id", 1), ("created_at", -1)],
                             [("tenant_id", 1), ("razorpay_order_id", 1)],
                             [("paid_upfront", 1), ("razorpay_payment_id", 1)]],
        "invoices": [[("tenant_id", 1), ("id", 1)], [("tenant_id", 1), ("created_at", -1)],
                     [("tenant_id", 1), ("customer_id", 1)], [("tenant_id", 1), ("invoice_no", 1)],
                     [("tenant_id", 1), ("service_request_id", 1)], [("tenant_id", 1), ("prepaid_sr_id", 1)],
                     [("tenant_id", 1), ("source_sr_id", 1)]],
        "transactions": [[("tenant_id", 1), ("service_request_id", 1), ("razorpay_payment_id", 1)],
                         [("tenant_id", 1), ("health_booking_id", 1)], [("tenant_id", 1), ("invoice_id", 1)],
                         [("tenant_id", 1), ("created_at", -1)]],
        "payments": [[("tenant_id", 1), ("razorpay_payment_id", 1), ("purpose", 1)],
                     [("tenant_id", 1), ("service_request_id", 1)], [("tenant_id", 1), ("health_booking_id", 1)],
                     [("tenant_id", 1), ("customer_id", 1)], [("tenant_id", 1), ("created_at", -1)]],
        "health_bookings": [[("id", 1)], [("payment_status", 1)]],
        "customers": [[("tenant_id", 1), ("name", 1)], [("tenant_id", 1), ("customer_code", 1)]],
    }
    for _coll, _specs in _perf_indexes.items():
        for _spec in _specs:
            try:
                await db[_coll].create_index(_spec, background=True)
            except Exception as _e:  # noqa: BLE001
                logging.getLogger(__name__).warning(f"index {_coll} {_spec} skipped: {_e}")


