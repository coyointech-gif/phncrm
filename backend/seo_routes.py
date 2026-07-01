"""SEO helpers: dynamic sitemap.xml + robots.txt.

Sitemap surfaces every public, indexable route (marketing pages + service ×
city landing-page matrix). We build it from a static catalogue rather than
crawling the frontend because SSR isn't in place yet; this keeps the
sitemap deterministic and easy to audit.

robots.txt allows all crawlers on the marketing site while blocking the
admin console and portal routes.
"""
import os
from datetime import datetime, timezone

from fastapi import APIRouter, Request
from fastapi.responses import PlainTextResponse, Response

router = APIRouter(tags=["seo"])

PROD_ORIGIN = os.environ.get("PUBLIC_APP_URL", "https://www.rescigo.in").rstrip("/")
if "emergentagent.com" in PROD_ORIGIN or "localhost" in PROD_ORIGIN:
    PROD_ORIGIN = "https://www.rescigo.in"

# --------------------------------------------------------------
# Public route catalogue — keep in sync with frontend App.js
# --------------------------------------------------------------
STATIC_ROUTES = [
    ("/",                     1.00, "weekly"),
    ("/about",                0.90, "monthly"),
    ("/services",             0.95, "weekly"),
    ("/contact",              0.80, "monthly"),
    ("/for-government",       0.85, "monthly"),
    ("/for-companies",        0.85, "monthly"),
    ("/for-healthcare",       0.85, "monthly"),
    ("/newsroom",             0.60, "weekly"),
    ("/csr-sustainability",   0.60, "monthly"),
    ("/sdg2030",              0.60, "monthly"),
    ("/privacy",              0.30, "yearly"),
    ("/terms",                0.30, "yearly"),
    ("/refund",               0.30, "yearly"),
]

# Must match frontend SERVICES + CITIES exactly.
SERVICES = [
    "biomedical-waste-collection",
    "diaper-waste-disposal",
    "sanitary-waste-disposal",
    "home-biomedical-waste-collection",
    "expired-medicine-disposal",
]
CITIES = ["trivandrum", "kochi", "kottayam", "kerala", "india"]

BLOCKED_PREFIXES = [
    "/adentry", "/dashboard", "/finance", "/operations", "/master",
    "/hr", "/admin", "/settings", "/pricing", "/gov", "/me", "/staff-app",
    "/service-partner", "/delivery-app", "/partner", "/coordinator",
    "/training-admin", "/register-partner",
]


def _url_entry(loc: str, lastmod: str, freq: str, priority: float) -> str:
    return (
        "  <url>\n"
        f"    <loc>{PROD_ORIGIN}{loc}</loc>\n"
        f"    <lastmod>{lastmod}</lastmod>\n"
        f"    <changefreq>{freq}</changefreq>\n"
        f"    <priority>{priority:.2f}</priority>\n"
        "  </url>\n"
    )


@router.get("/sitemap.xml", include_in_schema=False)
async def sitemap_xml(request: Request):
    today = datetime.now(timezone.utc).date().isoformat()
    body = ['<?xml version="1.0" encoding="UTF-8"?>\n',
            '<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">\n']
    for path, prio, freq in STATIC_ROUTES:
        body.append(_url_entry(path, today, freq, prio))
    # Service pillar pages
    for svc in SERVICES:
        body.append(_url_entry(f"/services/{svc}", today, "weekly", 0.9))
        for city in CITIES:
            # skip city==india on secondary services (avoid keyword cannibalisation)
            body.append(_url_entry(f"/services/{svc}/{city}", today, "weekly", 0.85))
    body.append("</urlset>\n")
    return Response(content="".join(body), media_type="application/xml")


@router.get("/robots.txt", include_in_schema=False)
async def robots_txt():
    lines = [
        "# Rescigo Health — crawler rules",
        "User-agent: *",
        "Allow: /",
    ]
    for pfx in BLOCKED_PREFIXES:
        lines.append(f"Disallow: {pfx}")
    lines.append("")
    lines.append(f"Sitemap: {PROD_ORIGIN}/sitemap.xml")
    lines.append("")
    return PlainTextResponse("\n".join(lines))
