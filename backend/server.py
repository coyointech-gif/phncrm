from dotenv import load_dotenv
from pathlib import Path

ROOT_DIR = Path(__file__).parent
load_dotenv(ROOT_DIR / ".env")

import asyncio
import logging  # noqa: E402
from fastapi import FastAPI, APIRouter  # noqa: E402
from starlette.middleware.cors import CORSMiddleware  # noqa: E402

import llm_offload  # noqa: E402
llm_offload.install()

from core import db, now_iso  # noqa: E402
from auth_routes import router as auth_router  # noqa: E402
from master_routes import router as master_router  # noqa: E402
from pricing_routes import router as pricing_router  # noqa: E402
from waste_report_drill_routes import router as waste_drill_router  # noqa: E402
from customer_routes import router as customer_router  # noqa: E402
from dashboard_routes import router as dashboard_router  # noqa: E402
from staff_routes import router as staff_router  # noqa: E402
from fleet_routes import router as fleet_router  # noqa: E402
from expense_routes import router as expense_router  # noqa: E402
from daily_briefing_routes import router as daily_briefing_router  # noqa: E402
from operations_routes import router as operations_router  # noqa: E402
from qr_routes import router as qr_router  # noqa: E402
from disposal_routes import router as disposal_router  # noqa: E402
from live_routes import router as live_router  # noqa: E402
from findgps_routes import router as findgps_router  # noqa: E402
from gig_partners_routes import (
    admin_router as gig_admin_router,
    app_router as gig_app_router,
    dispatch_router as gig_dispatch_router,
)  # noqa: E402
from services_page_cms_routes import (
    public_router as services_page_public_router,
    admin_router as services_page_admin_router,
)  # noqa: E402
from partner_enquiry_routes import (
    public_router as partner_enquiry_public_router,
    admin_router as partner_enquiry_admin_router,
)  # noqa: E402
from page_images_routes import (
    public_router as page_images_public_router,
    admin_router as page_images_admin_router,
)  # noqa: E402
from fraud_routes import router as fraud_router, start_background as fraud_start  # noqa: E402
from finance_routes import router as finance_router  # noqa: E402
from crm_routes import router as crm_router, ensure_archive_indexes  # noqa: E402
from ai_assist_routes import router as ai_assist_router  # noqa: E402
from smart_profile_routes import router as smart_profile_router  # noqa: E402
from phone_crm_routes import router as phone_crm_router  # noqa: E402
from phone_live_routes import router as phone_live_router  # noqa: E402
from android_signing_routes import router as android_signing_router  # noqa: E402
from eagleeye_routes import router as eagleeye_router  # noqa: E402
from chat_helpers_routes import router as chat_helpers_router
from sr_inbox_routes import router as sr_inbox_router
from sr_alert_routes import router as sr_alert_router
from operations_timing_routes import router as operations_timing_router
from assignments_routes import router as assignments_router, start_expiry_loop as start_assign_expiry
from user_notifications_routes import router as user_notifications_router  # noqa: E402
from reply_templates_routes import router as reply_templates_router  # noqa: E402
from voice_grievance_routes import router as voice_grievance_router, ensure_voice_indexes  # noqa: E402
from chat_routes import router as chat_router, ensure_chat_indexes  # noqa: E402
from analytics_routes import router as analytics_router  # noqa: E402
from certificates_routes import router as cert_router  # noqa: E402
from settings_routes import router as settings_router  # noqa: E402
from franchise_routes import router as franchise_router  # noqa: E402
from customer_app_routes import router as customer_app_router  # noqa: E402
from customer_health_profile_routes import router as customer_health_profile_router  # noqa: E402
from customer_pregnancy_baby_routes import router as customer_pregnancy_baby_router  # noqa: E402
from customer_pet_inventory_routes import router as customer_pet_inventory_router  # noqa: E402
from customer_elder_kids_routes import router as customer_elder_kids_router  # noqa: E402
from customer_wallet_routes import (
    router as customer_wallet_router,
    start_reconcile_loop as start_wallet_reconcile,
    stop_reconcile_loop as stop_wallet_reconcile,
)  # noqa: E402
from customer_app_cms_routes import router as customer_app_cms_router  # noqa: E402
from ad_banner_routes import router as ad_banner_router  # noqa: E402
from alarm_sound_routes import router as alarm_sound_router  # noqa: E402
from fcm_push_routes import router as fcm_push_router, start_scheduler as start_fcm_scheduler  # noqa: E402
from customer_alerts_routes import router as customer_alerts_router  # noqa: E402
from whatsapp_gateway import router as whatsapp_gateway_router  # noqa: E402
from customer_alerts import start_watcher as start_customer_alerts  # noqa: E402
from staff_app_routes import router as staff_app_router  # noqa: E402
from mobile_auth_routes import router as mobile_auth_router  # noqa: E402
from workforce_routes import router as workforce_router  # noqa: E402
from gov_routes import router as gov_router, admin_router as gov_admin_router  # noqa: E402
from partner_routes import (  # noqa: E402
    admin_router as partner_admin_router,
    partner_router,
    public_router as partner_public_router,
)
from office_staff_routes import router as office_staff_router  # noqa: E402
from custom_roles_routes import router as custom_roles_router  # noqa: E402
from registry_drift_routes import router as registry_drift_router  # noqa: E402
from danger_zone_routes import router as danger_zone_router  # noqa: E402
from service_requests_routes import router as service_requests_router  # noqa: E402
from sr_scheduler_routes import router as sr_scheduler_router  # noqa: E402
from me_service_requests_routes import router as me_service_requests_router  # noqa: E402
from route_routes import router as route_router  # noqa: E402
from referral_routes import router as referral_router  # noqa: E402
from data_reset_routes import router as data_reset_router  # noqa: E402
from marketing_routes import router as marketing_router  # noqa: E402
from payment_routes import router as payment_router, router_admin as payment_admin_router  # noqa: E402
from email_routes import router as email_router  # noqa: E402
from training_routes import public_router as training_public_router, admin_router as training_admin_router  # noqa: E402
from publications_routes import (  # noqa: E402
    public_router as publications_public_router,
    admin_router as publications_admin_router,
    media_router as publications_media_router,
    MEDIA_DIR as PUB_MEDIA_DIR,
)
from site_pages_routes import (  # noqa: E402
    public_router as site_pages_public_router,
    admin_router as site_pages_admin_router,
    start_health_loop as site_pages_start_health_loop,
)
from service_partners_routes import (  # noqa: E402
    admin_router as service_partners_admin_router,
    partner_router as service_partners_partner_router,
)
from commerce_routes import (  # noqa: E402
    partner_router as commerce_partner_router,
    customer_router as commerce_customer_router,
)
from delivery_routes import (  # noqa: E402
    partner_router as delivery_partner_router,
    customer_router as delivery_customer_router,
)
from delivery_pricing_routes import router as delivery_pricing_router  # noqa: E402
from hospital_routes import (  # noqa: E402
    admin_router as hospital_admin_router,
    customer_router as hospital_customer_router,
)
from emdispatch_routes import (  # noqa: E402
    public_router as emdispatch_public_router,
    hospital_router as emdispatch_hospital_router,
    admin_router as emdispatch_admin_router,
)
from staff_portal_routes import (  # noqa: E402
    partner_router as staff_portal_partner_router,
    staff_router as staff_portal_staff_router,
)
from health_booking_payments import router as health_booking_pay_router  # noqa: E402
from payment_reports_routes import router as payment_reports_router  # noqa: E402
from invoice_analytics_routes import router as invoice_analytics_router  # noqa: E402
from wallet_refund_routes import router as wallet_refund_router  # noqa: E402
from chat_assist_routes import router as chat_assist_router  # noqa: E402
from customer_ai_analytics_routes import router as customer_ai_analytics_router  # noqa: E402
from crm_task_routes import router as crm_task_router  # noqa: E402
from service_due_routes import router as service_due_router  # noqa: E402
from mgmt_report_routes import router as mgmt_report_router, cron_router as mgmt_report_cron_router  # noqa: E402
from due_reminder_routes import router as due_reminder_router  # noqa: E402
from pending_bulk_delete_routes import router as pending_bulk_delete_router  # noqa: E402
from gst_fix_routes import router as gst_fix_router  # noqa: E402
from invoice_wallet_routes import router as invoice_wallet_router  # noqa: E402
from customer_location_fix_routes import router as customer_location_fix_router  # noqa: E402
from pay_all_routes import router as pay_all_router  # noqa: E402
from perf_monitor_routes import router as perf_router, ensure_perf_indexes  # noqa: E402
from sr_route_plan_routes import router as sr_route_plan_router  # noqa: E402
from office_briefing_routes import router as office_briefing_router  # noqa: E402
from qr_stock_routes import router as qr_stock_router  # noqa: E402
from health_booking_routes import (  # noqa: E402
    partner_router as health_booking_partner_router,
    customer_router as health_booking_customer_router,
)
from health_services_routes import (  # noqa: E402
    router as health_services_router,
    seed_and_backfill as health_services_seed_backfill,
)
from ambulance_routes import (  # noqa: E402
    admin_router as ambulance_admin_router,
    public_router as ambulance_public_router,
    tier_router as ambulance_tier_router,
    seed_and_backfill as ambulance_seed_backfill,
)
from daily_care_analytics_routes import router as daily_care_analytics_router  # noqa: E402
from health_extras_routes import (  # noqa: E402
    router as health_extras_router,
    me_router as triage_me_router,
    insurer_router as insurance_router,
    start_fairness_loop, stop_fairness_loop,
)
from wave2_routes import (  # noqa: E402
    router as wave2_router,
    me_router as wave2_me_router,
    seed_and_backfill as wave2_seed_backfill,
)
from wave3_routes import (  # noqa: E402
    router as wave3_router,
    me_router as wave3_me_router,
    seed_and_backfill as wave3_seed_backfill,
    start_review_prompt_loop, stop_review_prompt_loop,
)
from wave4_routes import (  # noqa: E402
    router as wave4_router,
    me_router as wave4_me_router,
    airq_auth_router as wave4_airq_auth_router,
    seed_and_backfill as wave4_seed_backfill,
)
from wave4_tranche2_routes import (  # noqa: E402
    gov_airq_router, gov_csr_router,
    partner_router as wave4_partner_router,
    staff_router as wave4_staff_router,
    seed_and_backfill as wave4_t2_seed_backfill,
)
from security_alerts_routes import (  # noqa: E402
    router as security_router,
    public_router as security_public_router,
    SecurityMiddleware,
    seed_security_indexes,
)
from billing_rollup_routes import router as billing_rollup_router  # noqa: E402
from about_routes import (  # noqa: E402
    public_router as about_public_router,
    admin_router as about_admin_router,
)
from otp_settings_routes import (  # noqa: E402
    admin_router as otp_settings_admin_router,
    public_router as otp_settings_public_router,
)
from nav_menu_routes import (  # noqa: E402
    admin_router as nav_menu_admin_router,
    public_router as nav_menu_public_router,
)
from seo_routes import router as seo_router  # noqa: E402
from institutional_certs_routes import router as institutional_certs_router  # noqa: E402
from careers_routes import (  # noqa: E402
    public_router as careers_public_router,
    admin_router as careers_admin_router,
    seed_defaults as careers_seed,
)
from agencies_routes import (  # noqa: E402
    router as agencies_router,
    seed_defaults as agencies_seed,
)
from registration_cert_routes import (  # noqa: E402
    router as reg_cert_router,
    public_router as reg_cert_public_router,
)
from sync_routes import (  # noqa: E402
    router as sync_router,
    start_background as sync_start,
    stop_background as sync_stop,
)
from seed import seed, create_indexes  # noqa: E402

app = FastAPI(title="Rescigo Health Admin API", version="1.0.0")

api_router = APIRouter(prefix="/api")


@api_router.get("/")
async def root():
    return {"service": "rescigo-admin", "status": "ok"}


@api_router.get("/health")
async def health():
    return {"status": "ok"}


# Mount sub-routers under /api
api_router.include_router(auth_router)
api_router.include_router(master_router)
from booking_rules_routes import router as booking_rules_router  # noqa: E402
api_router.include_router(booking_rules_router)
from wc_notify_routes import router as wc_notify_router  # noqa: E402
api_router.include_router(wc_notify_router)
from membership_routes import router as membership_router  # noqa: E402
api_router.include_router(membership_router)
import mdb_catalog, mdb_compliance, mdb_stock, mdb_import, mdb_map  # noqa: E402
for _r in (mdb_catalog.router, mdb_compliance.router, mdb_stock.router, mdb_import.router, mdb_map.router):
    api_router.include_router(_r)
api_router.include_router(waste_drill_router)
api_router.include_router(pricing_router)
import care_routes  # noqa: E402
import care2_routes  # noqa: E402
import care3_routes, care4_routes, care5_routes, care6_routes, care7_routes, care8_routes  # noqa: E402
api_router.include_router(care4_routes.router)
api_router.include_router(care5_routes.router)
api_router.include_router(care6_routes.router)
api_router.include_router(care7_routes.router)
api_router.include_router(care8_routes.router)
for _r in (care3_routes.partner_router, care3_routes.admin_router, care3_routes.public_router):
    api_router.include_router(_r)
for _r in (care2_routes.partner_router, care2_routes.cust_router, care2_routes.public_router):
    api_router.include_router(_r)
for _r in (care_routes.cust_router, care_routes.partner_router, care_routes.admin_router, care_routes.public_router):
    api_router.include_router(_r)
from prescription_routes import customer_router as rx_customer_router, admin_router as rx_admin_router, partner_router as rx_partner_router  # noqa: E402
api_router.include_router(rx_customer_router)
api_router.include_router(rx_admin_router)
api_router.include_router(rx_partner_router)
api_router.include_router(customer_router)
api_router.include_router(dashboard_router)
api_router.include_router(staff_router)
api_router.include_router(mobile_auth_router)
api_router.include_router(fleet_router)
api_router.include_router(expense_router)
api_router.include_router(daily_briefing_router)
api_router.include_router(operations_router)
api_router.include_router(qr_router)
api_router.include_router(disposal_router)
api_router.include_router(live_router)
api_router.include_router(findgps_router)
api_router.include_router(gig_admin_router)
api_router.include_router(gig_app_router)
api_router.include_router(gig_dispatch_router)
api_router.include_router(services_page_public_router)
api_router.include_router(services_page_admin_router)
api_router.include_router(partner_enquiry_public_router)
api_router.include_router(partner_enquiry_admin_router)
api_router.include_router(page_images_public_router)
api_router.include_router(page_images_admin_router)
api_router.include_router(fraud_router)
api_router.include_router(finance_router)
api_router.include_router(crm_router)
api_router.include_router(ai_assist_router)
api_router.include_router(smart_profile_router)
api_router.include_router(phone_crm_router)
api_router.include_router(phone_live_router)
api_router.include_router(android_signing_router)
api_router.include_router(eagleeye_router)
api_router.include_router(chat_helpers_router)
api_router.include_router(sr_inbox_router)
api_router.include_router(operations_timing_router)
api_router.include_router(sr_alert_router)
api_router.include_router(assignments_router)
api_router.include_router(user_notifications_router)
api_router.include_router(reply_templates_router)
api_router.include_router(voice_grievance_router)
api_router.include_router(chat_router)
api_router.include_router(analytics_router)
api_router.include_router(cert_router)
api_router.include_router(settings_router)
api_router.include_router(franchise_router)
api_router.include_router(customer_app_router)
api_router.include_router(customer_health_profile_router)
api_router.include_router(customer_pregnancy_baby_router)
api_router.include_router(customer_pet_inventory_router)
api_router.include_router(customer_elder_kids_router)
api_router.include_router(customer_wallet_router)
api_router.include_router(customer_app_cms_router)
api_router.include_router(ad_banner_router)
api_router.include_router(alarm_sound_router)
api_router.include_router(fcm_push_router)
api_router.include_router(customer_alerts_router)
from push_broadcast_routes import router as push_broadcast_router, start as start_push_broadcasts  # noqa: E402
from account_deletion_routes import router as account_deletion_router  # noqa: E402
api_router.include_router(push_broadcast_router)
api_router.include_router(account_deletion_router)
api_router.include_router(whatsapp_gateway_router)
api_router.include_router(staff_app_router)
api_router.include_router(workforce_router)
api_router.include_router(gov_router)
api_router.include_router(gov_admin_router)
api_router.include_router(partner_admin_router)
api_router.include_router(partner_router)
api_router.include_router(partner_public_router)
api_router.include_router(office_staff_router)
api_router.include_router(custom_roles_router)
api_router.include_router(registry_drift_router)
api_router.include_router(danger_zone_router)
api_router.include_router(service_requests_router)
api_router.include_router(sr_scheduler_router)
api_router.include_router(me_service_requests_router)
api_router.include_router(route_router)
api_router.include_router(referral_router)
api_router.include_router(data_reset_router)
api_router.include_router(marketing_router)
api_router.include_router(payment_router)
api_router.include_router(payment_admin_router)
api_router.include_router(email_router)
api_router.include_router(training_public_router)
api_router.include_router(training_admin_router)
api_router.include_router(publications_public_router)
api_router.include_router(publications_admin_router)
api_router.include_router(publications_media_router)
api_router.include_router(site_pages_public_router)
api_router.include_router(site_pages_admin_router)
api_router.include_router(service_partners_admin_router)
api_router.include_router(service_partners_partner_router)
api_router.include_router(commerce_partner_router)
api_router.include_router(commerce_customer_router)
api_router.include_router(delivery_partner_router)
api_router.include_router(delivery_customer_router)
api_router.include_router(delivery_pricing_router)
api_router.include_router(staff_portal_partner_router)
api_router.include_router(staff_portal_staff_router)
api_router.include_router(health_booking_partner_router)
api_router.include_router(health_booking_customer_router)
api_router.include_router(health_booking_pay_router)
api_router.include_router(payment_reports_router)
api_router.include_router(invoice_analytics_router)
api_router.include_router(wallet_refund_router)
api_router.include_router(chat_assist_router)
api_router.include_router(customer_ai_analytics_router)
api_router.include_router(crm_task_router)
api_router.include_router(service_due_router)
api_router.include_router(mgmt_report_router)
api_router.include_router(mgmt_report_cron_router)
api_router.include_router(due_reminder_router)
api_router.include_router(pending_bulk_delete_router)
api_router.include_router(gst_fix_router)
api_router.include_router(invoice_wallet_router)
api_router.include_router(customer_location_fix_router)
api_router.include_router(pay_all_router)
api_router.include_router(perf_router)
api_router.include_router(sr_route_plan_router)
api_router.include_router(office_briefing_router)
api_router.include_router(qr_stock_router)
from invoice_paylink_routes import router as invoice_paylink_router  # noqa: E402
api_router.include_router(invoice_paylink_router)
from sheets_sync_routes import router as sheets_sync_router  # noqa: E402
api_router.include_router(sheets_sync_router)
from gpt_access_routes import router as gpt_access_router  # noqa: E402
api_router.include_router(gpt_access_router)
api_router.include_router(health_services_router)
api_router.include_router(ambulance_admin_router)
api_router.include_router(ambulance_public_router)
api_router.include_router(ambulance_tier_router)
api_router.include_router(daily_care_analytics_router)
api_router.include_router(health_extras_router)
api_router.include_router(triage_me_router)
api_router.include_router(insurance_router)
api_router.include_router(wave2_router)
api_router.include_router(wave2_me_router)
api_router.include_router(wave3_router)
api_router.include_router(wave3_me_router)
api_router.include_router(wave4_router)
api_router.include_router(wave4_me_router)
api_router.include_router(wave4_airq_auth_router)
api_router.include_router(gov_airq_router)
api_router.include_router(gov_csr_router)
api_router.include_router(wave4_partner_router)
api_router.include_router(wave4_staff_router)
api_router.include_router(billing_rollup_router)
api_router.include_router(about_public_router)
api_router.include_router(about_admin_router)
api_router.include_router(otp_settings_admin_router)
api_router.include_router(otp_settings_public_router)
api_router.include_router(nav_menu_admin_router)
api_router.include_router(nav_menu_public_router)
api_router.include_router(seo_router)
api_router.include_router(institutional_certs_router)
api_router.include_router(careers_public_router)
api_router.include_router(careers_admin_router)
api_router.include_router(agencies_router)
api_router.include_router(reg_cert_router)
api_router.include_router(reg_cert_public_router)
api_router.include_router(sync_router)
api_router.include_router(hospital_admin_router)
api_router.include_router(hospital_customer_router)
api_router.include_router(emdispatch_public_router)
api_router.include_router(emdispatch_hospital_router)
api_router.include_router(emdispatch_admin_router)
api_router.include_router(security_router)
api_router.include_router(security_public_router)

from customer_due_link_routes import router as customer_due_link_router  # noqa: E402
from maps_route_routes import router as maps_route_router  # noqa: E402
from staff_review_routes import router as staff_review_router  # noqa: E402
from sms_gateway import router as sms_gateway_router  # noqa: E402
from quick_signup_routes import router as quick_signup_router  # noqa: E402
api_router.include_router(quick_signup_router)
api_router.include_router(sms_gateway_router)
from home_banner_routes import router as home_banner_router  # noqa: E402
api_router.include_router(home_banner_router)
from ticket_rating_routes import router as ticket_rating_router  # noqa: E402
api_router.include_router(ticket_rating_router)
api_router.include_router(staff_review_router)
api_router.include_router(maps_route_router)
api_router.include_router(customer_due_link_router)
from whatsapp_crm_routes import router as wa_crm_router, public_router as wa_public_router, cron_router as wa_cron_router  # noqa: E402
from whatsapp_broadcast_routes import router as wa_broadcast_router  # noqa: E402
api_router.include_router(wa_broadcast_router)
api_router.include_router(wa_crm_router)
api_router.include_router(wa_public_router)
api_router.include_router(wa_cron_router)
app.include_router(api_router)

# Serve uploaded / AI-generated media files as static (no auth)
from fastapi.staticfiles import StaticFiles  # noqa: E402
class _SafeMedia(StaticFiles):
    _INLINE = (".jpg", ".jpeg", ".png", ".webp", ".gif", ".pdf")

    async def get_response(self, path, scope):
        resp = await super().get_response(path, scope)
        resp.headers["X-Content-Type-Options"] = "nosniff"
        if not str(path).lower().endswith(self._INLINE):
            resp.headers["Content-Disposition"] = "attachment"
        return resp


app.mount("/api/media", _SafeMedia(directory=str(PUB_MEDIA_DIR)), name="media")

# Iter 147 · Companion-app thin-shell — serve the Rescigo Phone JS bundle
# from disk at /api/companion/ (under the /api/* prefix so it goes to
# the FastAPI backend, not the React frontend). Live JS updates now
# ship on backend redeploy — no APK reinstall.
COMPANION_DIR = ROOT_DIR / "static" / "companion"
COMPANION_DIR.mkdir(parents=True, exist_ok=True)
app.mount(
    "/api/companion",
    StaticFiles(directory=str(COMPANION_DIR), html=True),
    name="companion",
)

_cors = [o.strip() for o in (__import__("os").environ.get("CORS_ORIGINS") or "").split(",") if o.strip()]
app.add_middleware(
    CORSMiddleware,
    allow_origins=_cors or ["*"],
    allow_credentials=False,  # using Bearer token primarily; set False to allow wildcard
    allow_methods=["*"],
    allow_headers=["*"],
)

# Iter 237 · Security probe middleware — catches bot scans for
# /admin, /wp-admin, /phpmyadmin, /.env, etc. Runs OUTSIDE the
# api_router prefix (root paths), returns 404, logs to security_alerts.
app.add_middleware(SecurityMiddleware)

from starlette.middleware.gzip import GZipMiddleware  # noqa: E402


class _SmartGZip:
    """Compress JSON/HTML responses; leave live streams (SSE) untouched so they flush instantly."""
    def __init__(self, app):
        self.app, self.gz = app, GZipMiddleware(app, minimum_size=1024)

    async def __call__(self, scope, receive, send):
        if scope["type"] == "http":
            path = scope.get("path", "")
            accept = dict(scope.get("headers") or []).get(b"accept", b"")
            if b"text/event-stream" in accept or "stream" in path or "/sse" in path or path.endswith("/events"):
                return await self.app(scope, receive, send)
            return await self.gz(scope, receive, send)
        return await self.app(scope, receive, send)


app.add_middleware(_SmartGZip)

logging.basicConfig(level=logging.INFO,
                    format="%(asctime)s - %(name)s - %(levelname)s - %(message)s")
logger = logging.getLogger("rescigo")


@app.on_event("startup")
async def startup_event():
    logger.info("Starting up — seeding, backfilling, indexing...")
    asyncio.create_task(care_routes.care_loop())
    asyncio.create_task(care2_routes.reminder_loop())
    asyncio.create_task(care4_routes.care4_loop())
    asyncio.create_task(mdb_compliance.mdb_loop())
    await seed()
    try:  # one-time: close the ₹1 TEST batch to customers
        if not await db.migrations.find_one({"key": "qr_test_batch_stock_only"}):
            await db.qr_batches.update_many({"first_code": "TEST000001", "last_code": "TEST000100"},
                                            {"$set": {"stock_only": True}})
            await db.migrations.insert_one({"key": "qr_test_batch_stock_only", "at": now_iso()})
    except Exception as e:  # noqa: BLE001
        logger.warning("qr test batch migration failed: %s", e)
    try:
        await db.staff_reviews.create_index([("tenant_id", 1), ("service_request_id", 1)], unique=True, name="uniq_review_sr")
    except Exception as e:  # noqa: BLE001
        logger.info("review index skipped: %s", e)
    for coll, keys, name in (("customers", [("tenant_id", 1), ("created_at", -1)], "cust_tenant_created"),
                             ("invoices", [("tenant_id", 1), ("payment_status", 1)], "inv_tenant_paystatus")):
        try:
            await db[coll].create_index(keys, name=name)
        except Exception as e:  # noqa: BLE001 — an equivalent index may already exist under another name
            logger.info("index %s skipped: %s", name, e)
    try:
        from customer_ai_analytics_routes import _ensure_indexes as _ai_idx
        await _ai_idx()
        await db.rate_limits.create_index("at", expireAfterSeconds=3600)
        await db.customer_pay_links.create_index("token", unique=True)
        await db.customer_pay_links.create_index([("tenant_id", 1), ("customer_id", 1)])
    except Exception as e:  # noqa: BLE001
        logger.warning(f"AI analytics indexes not created: {e}")
    try:
        from mgmt_report_routes import ensure_indexes as _mr_idx
        await _mr_idx()
    except Exception as e:  # noqa: BLE001
        logger.warning(f"Management report indexes not created: {e}")
    # Kick off the FCM reminder scheduler (safe no-op if service account is
    # missing).
    try:
        start_customer_alerts()
        start_push_broadcasts()
        import wc_notify
        wc_notify.start()
        import membership_core
        membership_core.start()
    except Exception as e:  # noqa: BLE001
        logger.warning(f"Customer alerts watcher not started: {e}")
    try:
        start_fcm_scheduler()
    except Exception as e:
        logger.warning(f"FCM scheduler not started: {e}")
    # Iter-15: backfill normalized customer fields BEFORE indexes are created,
    # so the unique index on phone_normalized doesn't trip on legacy nulls.
    try:
        from customer_normalize import normalize_phone, normalize_email, normalize_name
        from core import db as _db
        cursor = _db.customers.find(
            {"$or": [{"phone_normalized": {"$exists": False}},
                      {"phone_normalized": None}]},
            {"_id": 0, "id": 1, "tenant_id": 1, "phone": 1, "email": 1, "name": 1,
             "status": 1},
        )
        count = 0
        skipped = 0
        async for c in cursor:
            upd = {
                "phone_normalized": normalize_phone(c.get("phone")),
                "email_normalized": normalize_email(c.get("email")),
                "name_normalized": normalize_name(c.get("name")),
            }
            s = c.get("status")
            if s == "approved":
                upd["status"] = "active"
            elif s == "pending":
                upd["status"] = "pending_verification"
            try:
                await _db.customers.update_one({"id": c["id"]}, {"$set": upd})
                count += 1
            except Exception as e:
                # Legit duplicate in legacy data — leave the colliding row with
                # null phone_normalized so the partial unique index still passes.
                skipped += 1
                logger.warning(f"Backfill skipped customer {c.get('id')}: {e}")
        if count or skipped:
            logger.info(
                f"Backfilled {count} customer(s); skipped {skipped} due to conflicts"
            )
    except Exception as e:
        logger.warning(f"Customer backfill skipped: {e}")
    await create_indexes()
    from chat_assist_routes import seed_default_templates
    await seed_default_templates()
    import asyncio as _asyncio
    from prepaid_sync import backfill_once as _ledger_backfill
    _asyncio.create_task(_ledger_backfill())
    await ensure_chat_indexes()   # Iter 90 — chat TTL + secondary indexes
    await ensure_voice_indexes()  # Iter 115 — voice_notes TTL (7-day auto-delete)
    try:
        await ensure_perf_indexes()
    except Exception:
        pass
    await ensure_archive_indexes()  # Iter 121 — tickets_archive TTL (30-day)
    from gps_pings_service import ensure_index as ensure_gps_index  # Iter 153
    await ensure_gps_index()
    # Iter 165 — background sweep to auto-expire temp assignments.
    start_assign_expiry()
    # Iter 158 — one-shot backfill: any customer created before the
    # priority_tier field was introduced gets the default "regular"
    # tier so the VIP sorting UI always renders a valid value.
    try:
        _bf = await db.customers.update_many(
            {"$or": [
                {"priority_tier": {"$exists": False}},
                {"priority_tier": None},
                {"priority_tier": ""},
            ]},
            {"$set": {"priority_tier": "regular"}},
        )
        if _bf.modified_count:
            logger.info(f"Backfilled priority_tier=regular on {_bf.modified_count} customers.")
    except Exception as _e:  # noqa: BLE001
        logger.warning(f"priority_tier backfill skipped: {_e}")
    await careers_seed()
    await agencies_seed()
    fraud_start()
    site_pages_start_health_loop()
    sync_start()
    # Iter 220e — 15-min cron: reconcile pending Razorpay wallet
    # recharges so captured-but-unverified payments self-heal without
    # operator action.
    start_wallet_reconcile()
    # Iter 221 — Health Services foundation: seed catalogue + backfill
    # `arm` on partners + indexes. Idempotent, no-op after first boot.
    try:
        await health_services_seed_backfill()
    except Exception as _e:   # noqa: BLE001
        logger.warning(f"health-services seed skipped: {_e}")
    try:
        await ambulance_seed_backfill()
    except Exception as _e:   # noqa: BLE001
        logger.warning(f"ambulance seed skipped: {_e}")
    # Iter 223 — fairness watchdog (hourly)
    try:
        start_fairness_loop()
    except Exception as _e:   # noqa: BLE001
        logger.warning(f"fairness loop not started: {_e}")
    try:
        await wave2_seed_backfill()
    except Exception as _e:   # noqa: BLE001
        logger.warning(f"wave2 seed skipped: {_e}")
    try:
        await wave3_seed_backfill()
    except Exception as _e:   # noqa: BLE001
        logger.warning(f"wave3 seed skipped: {_e}")
    try:
        await wave4_seed_backfill()
    except Exception as _e:   # noqa: BLE001
        logger.warning(f"wave4 seed skipped: {_e}")
    try:
        await wave4_t2_seed_backfill()
    except Exception as _e:   # noqa: BLE001
        logger.warning(f"wave4 tranche2 seed skipped: {_e}")
    try:
        await seed_security_indexes()
    except Exception as _e:   # noqa: BLE001
        logger.warning(f"security indexes skipped: {_e}")
    try:
        start_review_prompt_loop()
    except Exception as _e:   # noqa: BLE001
        logger.warning(f"review prompt loop not started: {_e}")
    logger.info("Startup complete. Fraud detection loop running.")


@app.on_event("shutdown")
async def shutdown():
    sync_stop()
    stop_wallet_reconcile()
    stop_fairness_loop()
    stop_review_prompt_loop()
