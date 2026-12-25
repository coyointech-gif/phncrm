"""Module 12: Finance & Payments — invoices, transactions, dues, provider abstraction."""
import re
import os
from invoice_prepaid import payable
from fastapi import APIRouter, Depends, HTTPException, Request, Response
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field
from typing import Optional, List, Literal
import io
from datetime import datetime, timezone
from core import (
    db, get_current_user, audit, new_id, now_iso, require_roles,
    ROLE_SUPERADMIN, ROLE_ADMIN, ROLE_MANAGER, ROLE_OFFICE, ROLE_OFFICE_NEW,
)
from payment_providers import get_provider, PROVIDERS
from pdf_service import generate_invoice_pdf
from finance_export_service import (
    build_invoices_csv, build_invoices_list_pdf, build_consolidated_pdf,
)

router = APIRouter(tags=["finance"])

# Roles allowed to operate the Risk & Finance module (read + day-to-day actions
# like creating invoices, sending emails, recording payments). Excludes
# tenant-level finance settings — those remain admin-only.
FINANCE_OPERATORS = (
    ROLE_SUPERADMIN, ROLE_ADMIN, ROLE_MANAGER, ROLE_OFFICE, ROLE_OFFICE_NEW,
)


# ---------------- Models ----------------
class SettingsIn(BaseModel):
    gst_rate: float = 18.0
    invoice_prefix: str = "RSG-INV"
    providers_enabled: List[str] = ["razorpay"]
    default_provider: str = "razorpay"
    upi_qr_image: Optional[str] = None    # data URL or absolute URL — printed on bills
    upi_id: Optional[str] = None           # e.g., "rescigo@okhdfcbank"
    business_name_for_upi: Optional[str] = None  # PayTo name
    # Iter 39 — tenant-wide toggle: ON → field-staff invoices land as
    # `draft` and require office verification; OFF → field-staff invoices
    # are approved immediately, no manual step. Admin-created invoices
    # always finalize immediately regardless of this flag.
    invoice_verification_required: bool = True
    # Iter 47 — Superadmin override: allow field staff to collect
    # non-QR (manual weight entry) for these waste categories even when
    # the customer has QR bags assigned. Typical use-case: D-BMW /
    # Biomedical waste where bulky or non-baggable items still need to
    # be collected & charged.
    allow_non_qr_categories: List[str] = Field(default_factory=list)


class InvoiceVerifyIn(BaseModel):
    remarks: Optional[str] = Field(default=None, max_length=1000)


class InvoiceRejectIn(BaseModel):
    remarks: str = Field(min_length=3, max_length=1000)
    edit_hint: Optional[str] = None   # optional suggestion to field staff


class ManualPaymentIn(BaseModel):
    method: Literal["cash", "upi", "cheque", "bank_transfer", "other"] = "cash"
    txn_no: Optional[str] = None
    txn_date: str  # YYYY-MM-DD
    staff_in_charge_id: Optional[str] = None
    staff_in_charge_name: Optional[str] = None
    amount: Optional[float] = None  # defaults to invoice total
    notes: Optional[str] = None


class WasteItem(BaseModel):
    waste_type_id: str
    quantity_kg: float = Field(ge=0)


class ProductItem(BaseModel):
    product_id: str
    quantity: int = Field(ge=0)


class ConsolidatedSegmentIn(BaseModel):
    service_date: str  # YYYY-MM-DD
    field_staff_id: Optional[str] = None
    package_id: Optional[str] = None
    waste_lines: List[WasteItem] = []
    product_lines: List[ProductItem] = []
    extra_charge_ids: List[str] = []
    distance_km: float = 0
    # Free-form fallback for very simple consolidations (label + amount)
    label: Optional[str] = None
    amount: Optional[float] = None


class ExtraPackageIn(BaseModel):
    package_id: str
    waste_lines: List[WasteItem] = []


class ManualInvoiceIn(BaseModel):
    customer_id: Optional[str] = None
    walkin_name: Optional[str] = None
    service_type_id: Optional[str] = None  # DEPRECATED · kept for back-compat
    service_category_id: Optional[str] = None
    package_id: Optional[str] = None
    waste_lines: List[WasteItem] = []
    product_lines: List[ProductItem] = []
    extra_charge_ids: List[str] = []
    distance_km: float = 0
    service_date: Optional[str] = None  # YYYY-MM-DD (when service was rendered)
    due_date: Optional[str] = None      # YYYY-MM-DD (payment due)
    field_staff_id: Optional[str] = None
    consolidated_segments: List[ConsolidatedSegmentIn] = []
    additional_packages: List[ExtraPackageIn] = Field(default_factory=list, max_length=10)
    # Iter 41 — Manual-invoice QR toggle: office staff can attach existing
    # QR bags to a manual invoice so chain-of-custody is preserved even for
    # office-created bills. Each entry gets `collected` on save.
    attach_qr_bags: List[str] = Field(default_factory=list)
    # Iter 238 · Optional link back to an SR that produced this manual bill.
    source_sr_id: Optional[str] = None
    # Iter 257 · manual-invoice discount (applied before GST)
    discount_type: Optional[Literal["amount", "percent"]] = None
    discount_value: float = Field(default=0, ge=0)
    discount_reason: Optional[str] = Field(default=None, max_length=200)
    prepaid_sr_id: Optional[str] = None


class CreateOrderIn(BaseModel):
    invoice_id: str
    provider: Optional[str] = None


class RefundIn(BaseModel):
    amount: float
    reason: Optional[str] = None


# ---------------- Settings ----------------
DEFAULT_SETTINGS = SettingsIn().model_dump()


async def _get_settings(tenant_id: str) -> dict:
    doc = await db.finance_settings.find_one({"tenant_id": tenant_id}, {"_id": 0})
    if not doc:
        return DEFAULT_SETTINGS
    return {k: doc.get(k, v) for k, v in DEFAULT_SETTINGS.items()}


@router.get("/finance/settings")
async def get_settings(user: dict = Depends(get_current_user)):
    return await _get_settings(user["tenant_id"])


@router.put("/finance/settings")
async def set_settings(body: SettingsIn,
                        user: dict = Depends(require_roles(ROLE_SUPERADMIN, ROLE_ADMIN))):
    for p in body.providers_enabled:
        if p not in PROVIDERS:
            raise HTTPException(400, f"Unknown provider {p}")
    if body.default_provider not in body.providers_enabled:
        raise HTTPException(400, "default_provider must be in providers_enabled")
    await db.finance_settings.update_one(
        {"tenant_id": user["tenant_id"]},
        {"$set": {"tenant_id": user["tenant_id"], **body.model_dump()}},
        upsert=True,
    )
    await audit(user["tenant_id"], user["id"], "finance.settings.update")
    return {"success": True}



# ─────────────────────────────────────────────────────────────
# Iter 138 — Invoice PDF branding / layout settings
# ─────────────────────────────────────────────────────────────

DEFAULT_PDF_SETTINGS = {
    "header_line1": "",       # e.g. company legal name
    "header_line2": "",       # e.g. tagline
    "footer_text": "Thank you for choosing Rescigo Health.",
    "tax_line": "",           # e.g. "GSTIN: 32ABCDE1234F1Z5"
    "brand_color": "#2D5A27",
    "logo_url": "",           # optional; can override tenant logo
    "signature_text": "",     # e.g. "Authorised Signatory"
    "show_qr": True,
    "show_bank_details": False,
    "bank_details": "",       # multiline
    "address_line": "",       # e.g. registered office address
    "contact_line": "",       # e.g. "+91 12345 67890 · billing@rescigo.in"
}


class InvoicePdfSettingsIn(BaseModel):
    header_line1: Optional[str] = ""
    header_line2: Optional[str] = ""
    footer_text: Optional[str] = ""
    tax_line: Optional[str] = ""
    brand_color: Optional[str] = "#2D5A27"
    logo_url: Optional[str] = ""
    signature_text: Optional[str] = ""
    show_qr: Optional[bool] = True
    show_bank_details: Optional[bool] = False
    bank_details: Optional[str] = ""
    address_line: Optional[str] = ""
    contact_line: Optional[str] = ""


async def _get_pdf_settings(tenant_id: str) -> dict:
    doc = await db.invoice_pdf_settings.find_one({"tenant_id": tenant_id}, {"_id": 0})
    if not doc:
        return dict(DEFAULT_PDF_SETTINGS)
    return {k: doc.get(k, v) for k, v in DEFAULT_PDF_SETTINGS.items()}


@router.get("/finance/invoice-pdf-settings")
async def get_invoice_pdf_settings(user: dict = Depends(get_current_user)):
    return await _get_pdf_settings(user["tenant_id"])


@router.put("/finance/invoice-pdf-settings")
async def set_invoice_pdf_settings(body: InvoicePdfSettingsIn,
                                     user: dict = Depends(require_roles(ROLE_SUPERADMIN, ROLE_ADMIN))):
    await db.invoice_pdf_settings.update_one(
        {"tenant_id": user["tenant_id"]},
        {"$set": {"tenant_id": user["tenant_id"], **body.model_dump()}},
        upsert=True,
    )
    await audit(user["tenant_id"], user["id"], "finance.invoice_pdf_settings.update")
    return {"success": True}


@router.get("/finance/providers")
async def list_providers(user: dict = Depends(get_current_user)):
    settings = await _get_settings(user["tenant_id"])
    return [{
        "key": p, "label": p.title(),
        "enabled": p in settings["providers_enabled"],
        "default": p == settings["default_provider"],
        "demo": True,
    } for p in PROVIDERS]


# ---------------- Invoice numbering ----------------
async def _next_invoice_no(tenant_id: str, prefix: str) -> str:
    seq_doc = await db.invoice_sequence.find_one_and_update(
        {"tenant_id": tenant_id},
        {"$inc": {"seq": 1}},
        upsert=True, return_document=True,
    )
    seq = seq_doc.get("seq", 1)
    yr = datetime.now(timezone.utc).strftime("%Y")
    return f"{prefix}-{yr}-{seq:06d}"


# ---------------- Price calculation (reused from pricing logic) ----------------
async def _calc_items(tenant_id: str, body: ManualInvoiceIn) -> dict:
    items = []
    subtotal = 0.0
    inclusive_total = 0.0  # sum of package lines whose price already includes GST

    if body.service_type_id:
        st = await db.service_types.find_one(
            {"id": body.service_type_id, "tenant_id": tenant_id}, {"_id": 0}
        )
        if not st:
            raise HTTPException(400, "Invalid service_type_id")
        amt = float(st["base_charge"])
        items.append({"label": f"Service: {st['name']}", "qty": 1, "rate": amt, "amount": amt})
        subtotal += amt

    if body.package_id:
        pkg = await db.packages.find_one(
            {"id": body.package_id, "tenant_id": tenant_id}, {"_id": 0}
        )
        if not pkg:
            raise HTTPException(400, f"Invalid package_id {body.package_id}")
        rate = float(pkg.get("price", 0))
        gst_inclusive = bool(pkg.get("gst_inclusive", True))
        pkg_gst_pct = float(pkg.get("gst_percent", 0) or 0)
        items.append({
            "label": f"Package: {pkg['name']}"
                     + (" (GST incl.)" if gst_inclusive else ""),
            "qty": 1, "rate": rate, "amount": rate,
            "package_id": pkg["id"],
            "gst_percent": pkg_gst_pct,
            "gst_inclusive": gst_inclusive,
            # Per-line GST metadata — consumed by the aggregator so this
            # line is taxed at the package's own rate/mode, NOT the
            # tenant default.
            "line_gst_percent": pkg_gst_pct,
            "line_gst_inclusive": gst_inclusive,
        })
        subtotal += rate
        if gst_inclusive:
            inclusive_total += rate

    # Build per-category allowance map from the selected package (if any)
    pkg_allowances: dict = {}  # {category: (allowed_kg, excess_rate, gst_pct, gst_incl)}
    if body.package_id:
        pkg_doc_for_allow = await db.packages.find_one(
            {"id": body.package_id, "tenant_id": tenant_id}, {"_id": 0}
        )
        for pi in (pkg_doc_for_allow or {}).get("items", []):
            if pi.get("kind") == "waste" and pi.get("category"):
                pkg_allowances[pi["category"]] = (
                    float(pi.get("allowed_quantity", 0) or 0),
                    float(pi.get("excess_rate", 0) or 0),
                    float(pi.get("gst_percent", 0) or 0),
                    bool(pi.get("gst_inclusive", False)),
                )
    collected_per_category: dict = {}  # category -> kg

    for line in body.waste_lines:
        wt = await db.waste_types.find_one(
            {"id": line.waste_type_id, "tenant_id": tenant_id}, {"_id": 0}
        )
        if not wt:
            raise HTTPException(400, f"Invalid waste_type_id {line.waste_type_id}")
        txn_type = (wt.get("transaction_type") or "CHARGE").upper()
        cust_rate = float(wt.get("customer_rate") or wt.get("rate_per_kg") or 0)
        cat = wt.get("category")
        covered = cat in pkg_allowances
        qty_kg = float(line.quantity_kg)

        if covered:
            # The package base price covers all waste in this category up to
            # `allowed_kg`; excess is billed via the separate "Excess" line below.
            # Do NOT charge (or credit) the per-kg customer rate here — that
            # would double-bill alongside the package price.
            items.append({
                "label": f"  ↳ {wt['waste_name']} (covered by package)",
                "qty": f"{qty_kg} kg",
                "qty_kg": qty_kg,
                "rate": 0,
                "amount": 0,
                "transaction_type": "CHARGE",
                "waste_type_id": wt["id"],
                "category": cat,
                "package_covered": True,
            })
            # subtotal unchanged (0 contribution)
        else:
            # Direction: CHARGE -> bill customer (positive); PAY -> credit (negative)
            direction = -1 if txn_type == "PAY" else 1
            amt = direction * cust_rate * qty_kg
            prefix = "PAY " if direction < 0 else ""
            items.append({
                "label": f"{prefix}{wt['waste_name']}",
                "qty": f"{qty_kg} kg",
                "qty_kg": qty_kg,
                "rate": cust_rate if direction > 0 else -cust_rate,
                "amount": round(amt, 2),
                "transaction_type": txn_type,
                "waste_type_id": wt["id"],
            })
            subtotal += amt

        if cat and cat in pkg_allowances:
            collected_per_category[cat] = collected_per_category.get(cat, 0.0) + qty_kg

    # Emit a per-category summary (total / allowed / extra) + an excess line
    # when the allowance was exceeded. Runs only when a package is attached.
    for cat, (allowed, excess_rate, pi_gst_pct, pi_gst_incl) in pkg_allowances.items():
        collected = round(collected_per_category.get(cat, 0.0), 3)
        overage = round(max(0.0, collected - allowed), 3)
        # Informational quota line (no amount) — so the invoice "clearly
        # displays total weight / allowed weight / extra weight / charges".
        items.append({
            "label": f"{cat} quota: {collected:g} kg of {allowed:g} kg allowed"
                     + (f" · {overage:g} kg over" if overage > 0 else " · within"),
            "qty": "",
            "qty_kg": collected,
            "rate": 0,
            "amount": 0,
            "transaction_type": "CHARGE",
            "category": cat,
            "package_quota_summary": True,
            "allowed_kg": allowed,
            "collected_kg": collected,
            "extra_kg": overage,
        })
        if excess_rate > 0 and overage > 0:
            amt = round(overage * excess_rate, 2)
            excess_line = {
                "label": f"Excess: {cat} ({overage:g} kg × Rs {excess_rate:g}/kg)",
                "qty": f"{overage} kg",
                "qty_kg": overage,
                "rate": excess_rate,
                "amount": amt,
                "transaction_type": "CHARGE",
                "category": cat,
                "package_excess": True,
            }
            # Attach per-item GST metadata so the aggregator taxes this
            # excess at the package item's own GST %/treatment, NOT the
            # tenant default 18%.
            if pi_gst_pct > 0:
                excess_line["line_gst_percent"] = pi_gst_pct
                excess_line["line_gst_inclusive"] = pi_gst_incl
            items.append(excess_line)
            subtotal += amt

    if body.distance_km > 0:
        dp = await db.distance_pricing.find_one({"tenant_id": tenant_id}, {"_id": 0})
        if dp:
            billable = max(0.0, body.distance_km - float(dp.get("base_distance", 0)))
            rate = float(dp.get("price_per_km", 0))
            amt = billable * rate
            items.append({"label": f"Distance {body.distance_km}km", "qty": f"{billable} km", "rate": rate, "amount": amt})
            subtotal += amt

    extra_counts: dict = {}
    for eid in body.extra_charge_ids:
        extra_counts[eid] = extra_counts.get(eid, 0) + 1
    for eid, n in extra_counts.items():
        ec = await db.extra_charges.find_one({"id": eid, "tenant_id": tenant_id}, {"_id": 0})
        if not ec:
            raise HTTPException(400, f"Invalid extra_charge {eid}")
        rate = float(ec["amount"])
        amt = rate * n
        items.append({"label": f"Extra: {ec.get('description') or ec['type']}", "qty": n, "rate": rate, "amount": amt})
        subtotal += amt

    for pl in body.product_lines:
        p = await db.products.find_one({"id": pl.product_id, "tenant_id": tenant_id}, {"_id": 0})
        if not p:
            raise HTTPException(400, f"Invalid product_id {pl.product_id}")
        rate = float(p["price"])
        amt = rate * pl.quantity
        pline = {
            "label": p["name"], "qty": pl.quantity, "rate": rate, "amount": amt,
            "product_id": p["id"],
        }
        p_pct = float(p.get("gst_percent") or 0)
        if p.get("gst_enabled") and p_pct > 0:
            pline["line_gst_percent"] = p_pct
            pline["line_gst_inclusive"] = bool(p.get("gst_inclusive", True))
        items.append(pline)
        subtotal += amt

    return {"items": items, "subtotal": round(subtotal, 2),
            "inclusive_total": round(inclusive_total, 2)}


def _aggregate_gst(items: list, default_gst_rate: float) -> dict:
    """Per-line GST aggregation.

    Each item may carry `line_gst_percent` and `line_gst_inclusive`.
    When present, the line is taxed at THAT rate/mode. When absent, the
    line falls back to the tenant `default_gst_rate` (treated as
    exclusive — GST added on top). This lets package base + package
    excess lines use their own configured GST while legacy items
    (products, extras, distance, ad-hoc waste) keep the previous
    tenant-default behaviour.

    Returns a breakdown:
      subtotal            — sum of all line amounts
      taxable_excl_total  — sum of amounts on lines taxed exclusively
      inclusive_gross_total — sum of amounts on lines taxed inclusively
      gst_added           — GST added on top of exclusive lines
      gst_embedded        — GST already embedded in inclusive line prices
      gst_amount          — gst_added + gst_embedded (statutory total)
      total               — subtotal + gst_added (payable)
      breakdown           — list of {label, base, gst_percent, mode, gst}
    """
    subtotal = 0.0
    taxable_excl = 0.0
    inclusive_gross = 0.0
    gst_added = 0.0
    gst_embedded = 0.0
    breakdown: list = []
    for it in items:
        # Skip informational / header / covered lines (0 amount rows).
        if it.get("section_header") or it.get("package_quota_summary") \
                or it.get("package_covered") or it.get("is_segment_header"):
            continue
        amt = float(it.get("amount") or 0)
        if amt == 0:
            continue
        subtotal += amt

        has_line_meta = "line_gst_percent" in it
        if has_line_meta:
            pct = float(it.get("line_gst_percent") or 0)
            incl = bool(it.get("line_gst_inclusive", False))
        else:
            pct = float(default_gst_rate or 0)
            incl = False  # legacy default: exclusive add-on

        if pct <= 0:
            continue

        if incl:
            embedded = round(amt - (amt * 100.0 / (100.0 + pct)), 2)
            gst_embedded += embedded
            inclusive_gross += amt
            breakdown.append({
                "label": it.get("label", ""),
                "base": round(amt - embedded, 2),
                "gst_percent": pct,
                "mode": "inclusive",
                "gst": round(embedded, 2),
                "line_total": round(amt, 2),
            })
        else:
            added = round(amt * pct / 100.0, 2)
            gst_added += added
            taxable_excl += amt
            breakdown.append({
                "label": it.get("label", ""),
                "base": round(amt, 2),
                "gst_percent": pct,
                "mode": "exclusive",
                "gst": round(added, 2),
                "line_total": round(amt + added, 2),
            })

    return {
        "subtotal": round(subtotal, 2),
        "taxable_excl_total": round(taxable_excl, 2),
        "inclusive_gross_total": round(inclusive_gross, 2),
        "gst_added": round(gst_added, 2),
        "gst_embedded": round(gst_embedded, 2),
        "gst_amount": round(gst_added + gst_embedded, 2),
        "total": round(subtotal + gst_added, 2),
        "breakdown": breakdown,
    }


# ---------------- Invoices ----------------
def _public_base_url(request: Request) -> str:
    """Derive the public-facing base URL from the request — sync fallback for
    contexts that can't await. Honours env first, then headers, filtering
    out any preview/emergent/localhost host so an e-bill or invoice URL
    can never leak an internal domain.
    For tenant-scoped customisation use `_public_base_url_for_tenant` instead.
    """
    from public_urls import _is_safe, PRODUCTION_BASE_URL
    env = os.environ.get("PUBLIC_APP_URL", "").rstrip("/")
    if _is_safe(env):
        return env
    proto = request.headers.get("x-forwarded-proto") or request.url.scheme or "https"
    host = (request.headers.get("x-forwarded-host")
            or request.headers.get("host")
            or request.url.netloc)
    candidate = f"{proto}://{host}"
    if _is_safe(candidate):
        return candidate
    # Preview / staging / localhost — never publish these. Fall back to
    # the hard-coded production domain so invoices, e-bills and WhatsApp
    # links always resolve to www.rescigo.in.
    return PRODUCTION_BASE_URL


async def _public_base_url_for_tenant(request: Request, tenant_id: str) -> str:
    """Tenant-aware public base URL — always safe (never leaks preview URLs).
    Resolution order:
      1. `branding.public_app_url` for the tenant (if it's a real prod URL)
      2. env `PUBLIC_APP_URL`         (if it's a real prod URL)
      3. request `x-forwarded-host`   (if it's a real prod URL)
      4. Hard-coded `https://www.rescigo.in`
    """
    from public_urls import _is_safe, PRODUCTION_BASE_URL
    if tenant_id:
        b = await db.branding.find_one(
            {"tenant_id": tenant_id},
            {"_id": 0, "public_app_url": 1},
        )
        cand = (b or {}).get("public_app_url", "").strip()
        if _is_safe(cand):
            return cand.rstrip("/")
    fallback = _public_base_url(request)
    return fallback if _is_safe(fallback) else PRODUCTION_BASE_URL


def _build_ebill_url(base: str, invoice_no: str) -> str:
    return f"{base.rstrip('/')}/ebill/{invoice_no}"


@router.post("/finance/invoices")
async def create_manual_invoice(body: ManualInvoiceIn, request: Request,
                                  user: dict = Depends(require_roles(*FINANCE_OPERATORS))):
    tid = user["tenant_id"]
    settings = await _get_settings(tid)
    customer_snapshot = None
    customer_pkg_id = None
    if body.customer_id:
        c = await db.customers.find_one({"id": body.customer_id, "tenant_id": tid}, {"_id": 0})
        if not c:
            raise HTTPException(400, "Invalid customer_id")
        customer_snapshot = {
            "id": c["id"], "name": c["name"], "phone": c["phone"],
            "address": c.get("address", ""),
        }
        customer_pkg_id = c.get("package_id")
    elif body.walkin_name:
        customer_snapshot = {"id": None, "name": body.walkin_name, "phone": "", "address": ""}
    else:
        raise HTTPException(400, "customer_id or walkin_name required")

    # Auto-apply customer's mapped package if none explicitly sent
    if not body.package_id and customer_pkg_id:
        body.package_id = customer_pkg_id

    calc = await _calc_items(tid, body)
    subtotal = calc["subtotal"]
    inclusive_total = calc.get("inclusive_total", 0.0)

    # Additional packages on the same invoice — each with its own waste lines / quota.
    for ep in body.additional_packages:
        pk = await db.packages.find_one({"id": ep.package_id, "tenant_id": tid}, {"_id": 0, "name": 1})
        if not pk:
            raise HTTPException(400, f"Invalid package {ep.package_id}")
        ep_calc = await _calc_items(tid, ManualInvoiceIn(customer_id=body.customer_id, walkin_name=body.walkin_name,
                                                         package_id=ep.package_id, waste_lines=ep.waste_lines))
        calc["items"].append({"label": f"━ Additional package: {pk.get('name')}", "qty": "", "rate": 0, "amount": 0,
                              "transaction_type": "CHARGE", "is_segment_header": True})
        calc["items"].extend({**it, "label": f"  {it['label']}"} for it in ep_calc["items"])
        subtotal += ep_calc["subtotal"]
        inclusive_total += ep_calc.get("inclusive_total", 0.0)

    # Consolidated date segments — compute each via the same _calc_items
    # pipeline so package + waste + products + extras work identically to
    # the primary segment. Each segment is prefixed with a date+staff header.
    seg_label_lookup: dict[str, str] = {}
    if body.field_staff_id or any(s.field_staff_id for s in body.consolidated_segments):
        ids = [body.field_staff_id] + [s.field_staff_id for s in body.consolidated_segments]
        ids = [i for i in ids if i]
        async for fs in db.field_staff.find(
            {"id": {"$in": ids}, "tenant_id": tid},
            {"_id": 0, "id": 1, "name": 1},
        ):
            seg_label_lookup[fs["id"]] = fs.get("name") or fs["id"][:8]
    consolidated_meta: list[dict] = []
    for seg in body.consolidated_segments:
        staff_name = seg_label_lookup.get(seg.field_staff_id or "", "")
        header = f"━ {seg.service_date}"
        if staff_name:
            header += f" · by {staff_name}"
        # Free-form fallback (label + amount): single line
        if seg.label and (seg.amount or 0) > 0 and not (
            seg.package_id or seg.waste_lines or seg.product_lines or seg.extra_charge_ids
        ):
            amt = float(seg.amount or 0)
            calc["items"].append({
                "label": header, "qty": "", "rate": 0, "amount": 0,
                "transaction_type": "CHARGE", "is_segment_header": True,
                "service_date": seg.service_date,
                "field_staff_id": seg.field_staff_id,
                "field_staff_name": staff_name,
            })
            calc["items"].append({
                "label": f"  {seg.label}", "qty": 1, "rate": amt, "amount": amt,
                "transaction_type": "CHARGE",
            })
            subtotal += amt
            consolidated_meta.append({
                "service_date": seg.service_date,
                "field_staff_id": seg.field_staff_id,
                "field_staff_name": staff_name,
                "subtotal": amt,
                "items_count": 1,
            })
            continue
        # Rich segment: package + waste + products + extras
        seg_body = ManualInvoiceIn(
            customer_id=body.customer_id,
            walkin_name=body.walkin_name,
            package_id=seg.package_id,
            waste_lines=seg.waste_lines,
            product_lines=seg.product_lines,
            extra_charge_ids=seg.extra_charge_ids,
            distance_km=seg.distance_km,
        )
        seg_calc = await _calc_items(tid, seg_body)
        seg_subtotal = seg_calc["subtotal"]
        seg_inclusive = seg_calc.get("inclusive_total", 0.0)
        if seg_calc["items"]:
            calc["items"].append({
                "label": header, "qty": "", "rate": 0, "amount": 0,
                "transaction_type": "CHARGE", "is_segment_header": True,
                "service_date": seg.service_date,
                "field_staff_id": seg.field_staff_id,
                "field_staff_name": staff_name,
            })
            for it in seg_calc["items"]:
                calc["items"].append({
                    **it,
                    "label": f"  {it['label']}",
                    "service_date": seg.service_date,
                    "field_staff_id": seg.field_staff_id,
                })
        subtotal += seg_subtotal
        inclusive_total += seg_inclusive
        consolidated_meta.append({
            "service_date": seg.service_date,
            "field_staff_id": seg.field_staff_id,
            "field_staff_name": staff_name,
            "subtotal": round(seg_subtotal, 2),
            "items_count": len(seg_calc["items"]),
        })

    gst_rate = settings["gst_rate"]
    from invoice_prepaid import discount_lines
    if body.discount_type and body.discount_value > 0:
        if body.discount_type == "percent" and body.discount_value > 100:
            raise HTTPException(400, "Discount % cannot exceed 100")
        if not (body.discount_reason or "").strip():
            raise HTTPException(400, "Discount reason is required")
        calc["items"].extend(discount_lines(calc["items"], gst_rate, body.discount_type,
                                            body.discount_value, body.discount_reason.strip()))
    # Per-line GST — package base + package excess use their own
    # configured rate/mode; other lines fall back to the tenant default.
    _agg = _aggregate_gst(calc["items"], gst_rate)
    subtotal = _agg["subtotal"]
    gst_amount = _agg["gst_amount"]
    gst_added = _agg["gst_added"]
    gst_embedded = _agg["gst_embedded"]
    total = _agg["total"]

    today_iso_date = datetime.now(timezone.utc).strftime("%Y-%m-%d")
    primary_staff_name = (seg_label_lookup.get(body.field_staff_id or "")
                            if body.field_staff_id else "")

    invoice = {
        "id": new_id(),
        "tenant_id": tid,
        "invoice_no": await _next_invoice_no(tid, settings["invoice_prefix"]),
        "customer": customer_snapshot,
        "customer_id": body.customer_id,
        "package_id": body.package_id,
        "service_category_id": body.service_category_id,
        "service_date": body.service_date or today_iso_date,
        "due_date": body.due_date or today_iso_date,
        "field_staff_id": body.field_staff_id,
        "field_staff_name": primary_staff_name,
        "consolidated_segments": consolidated_meta,
        "items": calc["items"],
        "subtotal": subtotal,
        "gst_rate": gst_rate,
        "gst_amount": gst_amount,
        "gst_added": gst_added,
        "gst_embedded": gst_embedded,
        "gst_breakdown": _agg["breakdown"],
        "total": total,
        "payment_status": "unpaid",  # unpaid, paid, refunded
        "manual_flag": True,
        "created_by": user["id"],
        "created_by_id": user["id"],
        "created_by_name": user.get("name") or user.get("email"),
        "created_by_role": user.get("role"),
        "created_at": now_iso(),
        "date": today_iso_date,
        "source_sr_id": body.source_sr_id,
        "discount": ({"type": body.discount_type, "value": body.discount_value,
                      "amount": round(-sum(i["amount"] for i in calc["items"] if i.get("is_discount")), 2),
                      "reason": (body.discount_reason or "").strip(), "by": user.get("name") or user.get("email")}
                     if body.discount_type and body.discount_value > 0 else None),
    }
    if body.source_sr_id and not invoice.get("service_request_id"):
        invoice["service_request_id"] = body.source_sr_id
    if body.prepaid_sr_id:
        from invoice_prepaid import unapplied_prepaid_srs
        if body.prepaid_sr_id not in {x["sr_id"] for x in await unapplied_prepaid_srs(tid, body.customer_id or "")}:
            raise HTTPException(400, "That prepaid SR is not available for this customer")
        invoice["prepaid_sr_id"] = body.prepaid_sr_id
    # Public ebill URL — full URL with custom domain when configured
    base = await _public_base_url_for_tenant(request, tid)
    invoice["ebill_url"] = _build_ebill_url(base, invoice["invoice_no"])
    invoice["ebill_base_url"] = base
    await db.invoices.insert_one(invoice)
    invoice.pop("_id", None)
    from whatsapp_core import on_invoice_created
    on_invoice_created(invoice["id"])
    if invoice["discount"]:
        await audit(tid, user["id"], "finance.invoice.discount", invoice["invoice_no"], meta=invoice["discount"])
    from invoice_prepaid import apply_prepaid
    if await apply_prepaid(tid, invoice["id"]):
        invoice.update(await db.invoices.find_one({"id": invoice["id"]}, {"_id": 0}))

    # Iter 41 · Attach QR bags requested from the office builder. Each bag
    # must be issued & unused; auto-marks them collected, writes a chain-
    # of-custody entry, and links them to this invoice.
    if body.attach_qr_bags:
        attached_now = now_iso()
        bag_codes_used: list[str] = []
        for raw in body.attach_qr_bags:
            code = (raw or "").upper().strip()
            if not code:
                continue
            qr = await db.qr_bags.find_one(
                {"tenant_id": tid, "qr_code": code}, {"_id": 0},
            )
            if not qr:
                continue
            status = (qr.get("status") or "").lower()
            if status in ("collected", "received", "processed", "cancelled",
                             "void", "disposed"):
                continue
            await db.qr_bags.update_one(
                {"qr_code": code, "tenant_id": tid},
                {"$set": {"status": "collected", "collected_at": attached_now,
                           "collected_by": user["id"],
                           "customer_id": qr.get("customer_id") or body.customer_id,
                           "invoice_id": invoice["id"],
                           "invoice_no": invoice["invoice_no"],
                           "source": "manual_invoice",
                           "updated_at": attached_now}},
            )
            await db.qr_chain_of_custody.insert_one({
                "id": new_id(), "tenant_id": tid,
                "qr_code": code, "qr_id": qr["id"],
                "event": "collected",
                "actor_type": "office_staff",
                "actor_id": user["id"], "actor_name": user.get("name") or user.get("email"),
                "customer_id": qr.get("customer_id") or body.customer_id,
                "invoice_id": invoice["id"], "invoice_no": invoice["invoice_no"],
                "source": "manual_invoice",
                "timestamp": attached_now,
            })
            bag_codes_used.append(code)
        if bag_codes_used:
            await db.invoices.update_one(
                {"id": invoice["id"], "tenant_id": tid},
                {"$set": {"field_bag_codes": bag_codes_used,
                           "field_bag_type": "qr"}},
            )
            invoice["field_bag_codes"] = bag_codes_used
            invoice["field_bag_type"] = "qr"

    # If this invoice has any PAY waste lines (customer sold to us), record a payout
    # tracking the gross credit so ops can reconcile customer payouts separately.
    pay_items = [it for it in invoice["items"] if it.get("transaction_type") == "PAY"]
    if pay_items:
        gross_payout = round(sum(abs(it["amount"]) for it in pay_items), 2)
        payout_doc = {
            "id": new_id(), "tenant_id": tid,
            "invoice_id": invoice["id"], "invoice_no": invoice["invoice_no"],
            "customer_id": body.customer_id,
            "customer_name": (customer_snapshot or {}).get("name"),
            "amount": gross_payout,
            "status": "pending",
            "source": "invoice_pay_line",
            "items": pay_items,
            "created_by": user["id"], "created_by_name": user.get("name") or user.get("email"),
            "created_at": now_iso(),
        }
        await db.payouts.insert_one(payout_doc)
        invoice["payout_id"] = payout_doc["id"]
        invoice["payout_amount"] = gross_payout
        await db.invoices.update_one(
            {"id": invoice["id"], "tenant_id": tid},
            {"$set": {"payout_id": payout_doc["id"], "payout_amount": gross_payout}},
        )

    await audit(tid, user["id"], "finance.invoice.create", invoice["invoice_no"],
                meta={"total": total, "manual": True,
                      "payout_amount": invoice.get("payout_amount", 0)})
    invoice.pop("_id", None)
    # Best-effort auto-email to the customer (manual invoice creation only —
    # field-staff drafts will email at finalize time). Never blocks the response.
    try:
        await _auto_email_invoice(invoice, request, user)
    except Exception:  # noqa: BLE001
        pass
    return invoice


async def _auto_email_invoice(invoice: dict, request: Request, user: dict) -> None:
    """Background-style email send for newly-created/finalized invoices.
    Skips if customer has no email on file. Never raises."""
    cust = invoice.get("customer") or {}
    to_email = (cust.get("email") or "").strip()
    if not to_email:
        return
    tid = invoice["tenant_id"]
    base = await _public_base_url_for_tenant(request, tid)
    ebill_url = _build_ebill_url(base, invoice["invoice_no"])
    tenant = await db.tenants.find_one({"id": tid}, {"_id": 0}) or {}
    settings = await _get_settings(tid)
    try:
        pdf_bytes = generate_invoice_pdf(invoice, tenant, cust, ebill_url, settings=settings)
    except Exception:  # noqa: BLE001
        pdf_bytes = None
    from email_service import send_email, render_invoice_html
    brand_name = tenant.get("name") or "Rescigo Health"
    html = render_invoice_html(
        customer_name=cust.get("name") or "Customer",
        invoice_no=invoice["invoice_no"], invoice_date=invoice.get("date") or "",
        total=float(invoice.get("total") or 0), ebill_url=ebill_url,
        brand_name=brand_name, items=invoice.get("items"),
        is_paid=(invoice.get("payment_status") == "paid"),
    )
    subject = (
        f"[{brand_name}] Invoice {invoice['invoice_no']} — Paid · ₹{float(invoice.get('total') or 0):.2f}"
        if invoice.get("payment_status") == "paid"
        else f"[{brand_name}] Invoice {invoice['invoice_no']} — ₹{float(invoice.get('total') or 0):.2f} due"
    )
    attachments = [{"filename": f"{invoice['invoice_no']}.pdf",
                    "content_bytes": pdf_bytes}] if pdf_bytes else []
    rec = await send_email(
        to=to_email, subject=subject, html=html,
        template_kind="invoice", tenant_id=tid,
        related_id=invoice["id"], related_kind="invoice",
        attachments=attachments,
        actor=user["id"], actor_name=user.get("name") or user.get("email"),
        tags=[{"name": "kind", "value": "invoice_auto"},
              {"name": "invoice_no", "value": invoice["invoice_no"]}],
    )
    if rec.get("status") == "sent":
        await db.invoices.update_one(
            {"id": invoice["id"], "tenant_id": tid},
            {"$set": {
                "email_last_sent_at": rec["created_at"],
                "email_last_to": to_email,
                "email_last_message_id": rec.get("message_id"),
            }, "$inc": {"email_count": 1}},
        )


async def _resolve_customer_ids_for_geo(
    tid: str,
    district_id: Optional[str] = None,
    lsgd_id: Optional[str] = None,
    ward_id: Optional[str] = None,
) -> Optional[list[str]]:
    """Resolve the set of customer_ids in this tenant matching the
    district/lsgd/ward filter. Returns None when no geo filter is set,
    or an explicit list (possibly empty) when at least one is set."""
    if not (district_id or lsgd_id or ward_id):
        return None
    q: dict = {"tenant_id": tid}
    if ward_id:
        q["ward_id"] = ward_id
    if lsgd_id:
        q["lsgd_id"] = lsgd_id
    if district_id:
        q["district_id"] = district_id
    cust_ids = [c["id"] async for c in db.customers.find(q, {"_id": 0, "id": 1})]
    return cust_ids


_INVOICE_LIST_PROJECTION = {"_id": 0, "pre_edit_items": 0, "edit_history": 0, "events": 0,
                            "timeline": 0, "audit_trail": 0, "pdf_cache": 0}


def _build_invoice_filter_query(
    tid: str,
    payment_status: Optional[str] = None,
    customer_id: Optional[str] = None,
    include_drafts: bool = False,
    date_from: Optional[str] = None,
    date_to: Optional[str] = None,
    search: Optional[str] = None,
    service_from: Optional[str] = None,
    service_to: Optional[str] = None,
    customer_ids_scope: Optional[list[str]] = None,
) -> dict:
    """Central Mongo query builder for the Invoices list / summary /
    export endpoints. Keeps the filter semantics consistent everywhere."""
    q: dict = {"tenant_id": tid}
    if payment_status:
        q["payment_status"] = payment_status
    if customer_id:
        q["customer_id"] = customer_id
    if not include_drafts and payment_status != "draft":
        q["status"] = {"$nin": ["draft"]}
        if "payment_status" not in q:
            q["payment_status"] = {"$nin": ["draft"]}
    if date_from or date_to:
        # `date` field stores YYYY-MM-DD strings; lexicographic compare works.
        rng: dict = {}
        if date_from:
            rng["$gte"] = date_from
        if date_to:
            rng["$lte"] = date_to
        q["date"] = rng
    if search:
        # Match by invoice_no OR customer name/phone (case-insensitive).
        pat = re.escape(search.strip())
        if pat:
            q["$or"] = [
                {"invoice_no": {"$regex": pat, "$options": "i"}},
                {"customer.name": {"$regex": pat, "$options": "i"}},
                {"customer.phone": {"$regex": pat, "$options": "i"}},
            ]
    if customer_ids_scope is not None:
        # Empty scope means "no customers matched geo filter" → return no
        # invoices. Any existing customer_id constraint intersects with it.
        if not customer_ids_scope:
            q["customer_id"] = "__none__"  # sentinel that matches nothing
        elif customer_id and customer_id in customer_ids_scope:
            pass  # already scoped
        else:
            q["customer_id"] = {"$in": customer_ids_scope}
    if service_from or service_to:
        # Service date = invoice.service_date (YYYY-MM-DD) or, when blank, service_completed_at (ISO).
        day = {**({"$gte": service_from} if service_from else {}), **({"$lte": service_to} if service_to else {})}
        ts = {**({"$gte": service_from} if service_from else {}), **({"$lte": service_to + "T23:59:59.999999~"} if service_to else {})}
        blank = {"$in": [None, ""]}
        q.setdefault("$and", []).append({"$or": [
            {"service_date": day},
            {"service_date": blank, "service_completed_at": ts},
            {"service_date": blank, "service_completed_at": blank, "date": day},
            {"service_date": blank, "service_completed_at": {"$exists": False}, "date": day},
        ]})
    return q


@router.get("/finance/invoices")
async def list_invoices(
    request: Request,
    payment_status: Optional[str] = None,
    customer_id: Optional[str] = None,
    include_drafts: bool = False,
    date_from: Optional[str] = None,  # YYYY-MM-DD
    date_to: Optional[str] = None,    # YYYY-MM-DD
    district_id: Optional[str] = None,
    lsgd_id: Optional[str] = None,
    ward_id: Optional[str] = None,
    search: Optional[str] = None,
    service_from: Optional[str] = None,
    service_to: Optional[str] = None,
    sort: str = "newest",
    limit: int = 2000,
    user: dict = Depends(get_current_user),
):
    tid = user["tenant_id"]
    limit = max(1, min(int(limit or 2000), 5000))
    geo_scope = await _resolve_customer_ids_for_geo(
        tid, district_id, lsgd_id, ward_id,
    )
    q = _build_invoice_filter_query(
        tid, payment_status=payment_status, customer_id=customer_id,
        include_drafts=include_drafts,
        date_from=date_from, date_to=date_to, search=search,
        service_from=service_from, service_to=service_to,
        customer_ids_scope=geo_scope,
    )
    sorts = {"newest": {"created_at": -1}, "invoice_no_asc": {"invoice_no": 1}, "invoice_no_desc": {"invoice_no": -1},
             "amount_desc": {"total": -1}, "amount_asc": {"total": 1}, "due_desc": {"_due": -1}, "date_desc": {"date": -1},
             "date_asc": {"date": 1}}
    order = {**sorts.get(sort, sorts["newest"]), **({} if sort == "newest" else {"created_at": -1})}
    rows = await db.invoices.aggregate([
        {"$match": q},
        {"$addFields": {"_due": {"$cond": [{"$eq": ["$payment_status", "paid"]}, 0, {"$ifNull": ["$balance_due", "$total"]}]}}},
        {"$sort": order}, {"$limit": limit}, {"$project": {**_INVOICE_LIST_PROJECTION, "_due": 0}},
    ]).to_list(limit)
    base = await _public_base_url_for_tenant(request, user["tenant_id"])
    for r in rows:
        # Always recompute on read so a tenant domain change reflects everywhere.
        r["ebill_url"] = _build_ebill_url(base, r["invoice_no"])
    return rows


@router.get("/finance/invoices/summary")
async def invoice_summary(
    payment_status: Optional[str] = None,
    customer_id: Optional[str] = None,
    include_drafts: bool = False,
    date_from: Optional[str] = None,
    date_to: Optional[str] = None,
    district_id: Optional[str] = None,
    lsgd_id: Optional[str] = None,
    ward_id: Optional[str] = None,
    search: Optional[str] = None,
    service_from: Optional[str] = None,
    service_to: Optional[str] = None,
    user: dict = Depends(get_current_user),
):
    """Aggregated counts + amounts for the Invoices table strip.
    Accepts the same filters as `GET /finance/invoices`."""
    tid = user["tenant_id"]
    geo_scope = await _resolve_customer_ids_for_geo(
        tid, district_id, lsgd_id, ward_id,
    )
    q = _build_invoice_filter_query(
        tid, payment_status=payment_status, customer_id=customer_id,
        include_drafts=include_drafts,
        date_from=date_from, date_to=date_to, search=search,
        service_from=service_from, service_to=service_to,
        customer_ids_scope=geo_scope,
    )
    pipeline = [
        {"$match": q},
        {"$group": {
            "_id": "$payment_status",
            "count": {"$sum": 1},
            "amount": {"$sum": {"$ifNull": ["$total", 0]}},
        }},
    ]
    total = 0
    paid_count = 0
    unpaid_count = 0
    other_count = 0
    paid_amount = 0.0
    unpaid_amount = 0.0
    other_amount = 0.0
    grand_amount = 0.0
    async for g in db.invoices.aggregate(pipeline):
        st = (g.get("_id") or "").lower()
        cnt = int(g.get("count") or 0)
        amt = float(g.get("amount") or 0)
        total += cnt
        grand_amount += amt
        if st == "paid":
            paid_count += cnt
            paid_amount += amt
        elif st == "unpaid":
            unpaid_count += cnt
            unpaid_amount += amt
        else:
            other_count += cnt
            other_amount += amt
    return {
        "total": total,
        "paid_count": paid_count,
        "unpaid_count": unpaid_count,
        "other_count": other_count,
        "paid_amount": round(paid_amount, 2),
        "unpaid_amount": round(unpaid_amount, 2),
        "other_amount": round(other_amount, 2),
        "grand_amount": round(grand_amount, 2),
    }


async def _fetch_invoices_for_export(
    tid: str,
    payment_status: Optional[str],
    customer_id: Optional[str],
    include_drafts: bool,
    date_from: Optional[str],
    date_to: Optional[str],
    district_id: Optional[str],
    lsgd_id: Optional[str],
    ward_id: Optional[str],
    search: Optional[str],
    service_from: Optional[str] = None,
    service_to: Optional[str] = None,
) -> tuple[list[dict], dict]:
    """Fetch invoices + resolve a customer lookup keyed by customer_id.
    The lookup contains {id, name, phone, address, ward_id, ward_name,
    lsgd_id, lsgd_name, district_id} so downstream PDF builders can
    render invoice headers without further DB round trips."""
    geo_scope = await _resolve_customer_ids_for_geo(
        tid, district_id, lsgd_id, ward_id,
    )
    q = _build_invoice_filter_query(
        tid, payment_status=payment_status, customer_id=customer_id,
        include_drafts=include_drafts,
        date_from=date_from, date_to=date_to, search=search,
        service_from=service_from, service_to=service_to,
        customer_ids_scope=geo_scope,
    )
    rows = await db.invoices.find(q, _INVOICE_LIST_PROJECTION).sort("date", -1).limit(5000).to_list(5000)

    cust_ids = list({r.get("customer_id") for r in rows if r.get("customer_id")})
    cust_lookup: dict = {}
    if cust_ids:
        async for c in db.customers.find(
            {"tenant_id": tid, "id": {"$in": cust_ids}},
            {"_id": 0, "id": 1, "name": 1, "phone": 1, "address": 1,
             "ward_id": 1, "lsgd_id": 1, "district_id": 1},
        ):
            cust_lookup[c["id"]] = c
        # Resolve ward/lsgd/district names via master locations
        loc_ids = set()
        for c in cust_lookup.values():
            for k in ("ward_id", "lsgd_id", "district_id"):
                if c.get(k):
                    loc_ids.add(c[k])
        if loc_ids:
            names: dict = {}
            async for loc in db.locations.find(
                {"tenant_id": tid, "id": {"$in": list(loc_ids)}},
                {"_id": 0, "id": 1, "name": 1, "type": 1, "ward_no": 1},
            ):
                label = loc.get("name") or loc["id"]
                if loc.get("type") == "ward" and loc.get("ward_no"):
                    label = f"#{loc['ward_no']} · {label}"
                names[loc["id"]] = label
            for c in cust_lookup.values():
                if c.get("ward_id"):
                    c["ward_name"] = names.get(c["ward_id"])
                if c.get("lsgd_id"):
                    c["lsgd_name"] = names.get(c["lsgd_id"])
                if c.get("district_id"):
                    c["district_name"] = names.get(c["district_id"])
    return rows, cust_lookup


def _filters_label(date_from, date_to, district_id, lsgd_id, ward_id,
                    payment_status, search) -> str:
    parts = []
    if date_from and date_to:
        parts.append(f"{date_from} → {date_to}")
    elif date_from:
        parts.append(f"from {date_from}")
    elif date_to:
        parts.append(f"up to {date_to}")
    if payment_status:
        parts.append(payment_status)
    if district_id:
        parts.append("district filter")
    if lsgd_id:
        parts.append("LSGD filter")
    if ward_id:
        parts.append("ward filter")
    if search:
        parts.append(f'search "{search}"')
    return " · ".join(parts)


@router.get("/finance/invoices/export.csv")
async def export_invoices_csv(
    payment_status: Optional[str] = None,
    customer_id: Optional[str] = None,
    include_drafts: bool = False,
    date_from: Optional[str] = None,
    date_to: Optional[str] = None,
    district_id: Optional[str] = None,
    lsgd_id: Optional[str] = None,
    ward_id: Optional[str] = None,
    search: Optional[str] = None,
    service_from: Optional[str] = None,
    service_to: Optional[str] = None,
    user: dict = Depends(require_roles(*FINANCE_OPERATORS)),
):
    rows, _ = await _fetch_invoices_for_export(
        user["tenant_id"], payment_status, customer_id, include_drafts,
        date_from, date_to, district_id, lsgd_id, ward_id, search,
        service_from, service_to,
    )
    data = build_invoices_csv(rows)
    filename = f"invoices_{datetime.now(timezone.utc).strftime('%Y%m%d')}.csv"
    return Response(
        content=data,
        media_type="text/csv",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )


@router.get("/finance/invoices/export.pdf")
async def export_invoices_pdf(
    payment_status: Optional[str] = None,
    customer_id: Optional[str] = None,
    include_drafts: bool = False,
    date_from: Optional[str] = None,
    date_to: Optional[str] = None,
    district_id: Optional[str] = None,
    lsgd_id: Optional[str] = None,
    ward_id: Optional[str] = None,
    search: Optional[str] = None,
    service_from: Optional[str] = None,
    service_to: Optional[str] = None,
    user: dict = Depends(require_roles(*FINANCE_OPERATORS)),
):
    tid = user["tenant_id"]
    rows, _ = await _fetch_invoices_for_export(
        tid, payment_status, customer_id, include_drafts,
        date_from, date_to, district_id, lsgd_id, ward_id, search,
        service_from, service_to,
    )
    # Summary
    total = len(rows)
    paid_count = sum(1 for r in rows if (r.get("payment_status") or "").lower() == "paid")
    unpaid_count = sum(1 for r in rows if (r.get("payment_status") or "").lower() == "unpaid")
    paid_amount = sum(float(r.get("total") or 0) for r in rows
                       if (r.get("payment_status") or "").lower() == "paid")
    unpaid_amount = sum(float(r.get("total") or 0) for r in rows
                         if (r.get("payment_status") or "").lower() == "unpaid")
    summary = {
        "total": total, "paid_count": paid_count,
        "unpaid_count": unpaid_count,
        "paid_amount": round(paid_amount, 2),
        "unpaid_amount": round(unpaid_amount, 2),
    }
    tenant = await db.tenants.find_one({"id": tid}, {"_id": 0, "name": 1})
    label = _filters_label(date_from, date_to, district_id, lsgd_id, ward_id,
                            payment_status, search)
    data = build_invoices_list_pdf(
        rows,
        tenant_name=(tenant or {}).get("name") or "Rescigo Health",
        summary=summary,
        filters_label=label,
    )
    filename = f"invoices_{datetime.now(timezone.utc).strftime('%Y%m%d')}.pdf"
    return Response(
        content=data,
        media_type="application/pdf",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )


@router.get("/finance/invoices/consolidated.pdf")
async def consolidated_invoices_pdf(
    payment_status: Optional[str] = None,
    customer_id: Optional[str] = None,
    include_drafts: bool = False,
    date_from: Optional[str] = None,
    date_to: Optional[str] = None,
    district_id: Optional[str] = None,
    lsgd_id: Optional[str] = None,
    ward_id: Optional[str] = None,
    search: Optional[str] = None,
    service_from: Optional[str] = None,
    service_to: Optional[str] = None,
    group_by: str = "customer",  # customer | lsgd | ward
    user: dict = Depends(require_roles(*FINANCE_OPERATORS)),
):
    if group_by not in ("customer", "lsgd", "ward"):
        raise HTTPException(400, "group_by must be customer/lsgd/ward")
    tid = user["tenant_id"]
    rows, cust_lookup = await _fetch_invoices_for_export(
        tid, payment_status, customer_id, include_drafts,
        date_from, date_to, district_id, lsgd_id, ward_id, search,
        service_from, service_to,
    )
    if not rows:
        raise HTTPException(404, "No invoices match these filters")
    settings = await _get_settings(tid)
    tenant = await db.tenants.find_one({"id": tid}, {"_id": 0, "name": 1})
    data = build_consolidated_pdf(
        rows,
        tenant_name=(tenant or {}).get("name") or "Rescigo Health",
        tenant_settings=settings,
        cust_lookup=cust_lookup,
        date_from=date_from, date_to=date_to,
        group_by=group_by,
    )
    filename = (f"consolidated_{group_by}_"
                 f"{datetime.now(timezone.utc).strftime('%Y%m%d')}.pdf")
    return Response(
        content=data,
        media_type="application/pdf",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )


class InvoiceBulkDeleteIn(BaseModel):
    ids: List[str] = Field(default_factory=list)
    all: bool = False
    confirm: str = Field(min_length=1)
    # Iter 178 — double-verify. Callers must first hit
    # POST /api/admin/danger/request-otp to receive `challenge_id`
    # then submit that plus the emailed `otp` here.
    challenge_id: str = Field(min_length=1)
    otp: str = Field(min_length=1)


@router.post("/finance/invoices/bulk-delete")
async def bulk_delete_invoices(
    body: InvoiceBulkDeleteIn,
    user: dict = Depends(require_roles(ROLE_SUPERADMIN)),
):
    """SUPERADMIN ONLY — delete selected or all invoices.
    Cascades to linked payouts/transactions owned by the invoice.
    Iter 178 · now requires the caller to complete the danger-zone
    2-step (password re-entry + email OTP) via /admin/danger/*.
    """
    if body.confirm != "DELETE":
        raise HTTPException(400, "confirm must equal 'DELETE' to proceed")
    if not body.all and not body.ids:
        raise HTTPException(400, "Provide ids[] or set all=true")
    from danger_zone_routes import verify_danger_challenge
    await verify_danger_challenge(body.challenge_id, body.otp, user,
                                   action="invoices.bulk_delete")
    tid = user["tenant_id"]
    # Collect invoice_nos before delete so we can cascade to payouts/transactions
    q: dict = {"tenant_id": tid}
    if not body.all:
        q["id"] = {"$in": body.ids}
    invs = await db.invoices.find(q, {"_id": 0, "id": 1, "invoice_no": 1}).to_list(100000)
    ids = [i["id"] for i in invs]
    nos = [i.get("invoice_no") for i in invs if i.get("invoice_no")]
    r = await db.invoices.delete_many(q)
    # Cascade to payouts + transactions that reference these invoices
    if ids:
        await db.payouts.delete_many({"tenant_id": tid, "invoice_id": {"$in": ids}})
        await db.transactions.delete_many({"tenant_id": tid, "invoice_id": {"$in": ids}})
    await audit(tid, user["id"], "finance.invoice.bulk_delete",
                meta={"deleted": r.deleted_count, "all": body.all,
                       "invoice_nos": nos[:10]})
    return {"deleted": r.deleted_count}


@router.get("/finance/invoices/nearby")
async def list_nearby_invoices(
    customer_id: str,
    service_date: str,                # YYYY-MM-DD
    window_days: int = 2,
    user: dict = Depends(require_roles(
        ROLE_SUPERADMIN, ROLE_ADMIN, ROLE_MANAGER, ROLE_OFFICE, ROLE_OFFICE_NEW)),
):
    """Iter 238 · Duplicate-bill guardrail.

    Returns any invoices for the given `customer_id` whose `service_date`
    (or, if absent, `created_at`) falls within `service_date ± window_days`.
    Used by the Manual Invoice builder (and SR-based invoice creation) to
    warn the user before generating a potential duplicate bill.

    Response rows include the fields the heads-up modal needs to display:
    - id, invoice_no, service_date, created_at
    - field_staff_id / field_staff_name (the person who did the work)
    - billed_by_id  / billed_by_name  (the user who created the invoice)
    - package_id    / package_name    / package_lines (readable summary)
    - total, subtotal, payment_status, status
    """
    from datetime import datetime as _dt, timedelta as _td
    try:
        anchor = _dt.strptime(service_date, "%Y-%m-%d").date()
    except ValueError:
        raise HTTPException(400, "service_date must be YYYY-MM-DD")
    window_days = max(0, min(int(window_days or 0), 14))
    lo = (anchor - _td(days=window_days)).isoformat()
    hi = (anchor + _td(days=window_days)).isoformat()

    tid = user["tenant_id"]
    # Match on invoice.service_date when present, else fall back to
    # created_at truncated to date.
    q = {
        "tenant_id": tid,
        "customer_id": customer_id,
        "status": {"$ne": "cancelled"},
        "$or": [
            {"service_date": {"$gte": lo, "$lte": hi}},
            {"$and": [
                {"service_date": {"$exists": False}},
                {"created_at": {"$gte": lo,
                                    "$lte": f"{hi}T23:59:59.999999+00:00"}},
            ]},
        ],
    }
    rows = await db.invoices.find(q, {"_id": 0}).sort("service_date", -1) \
        .to_list(50)

    # Enrich each row with human-friendly names.
    staff_ids = {r.get("field_staff_id") for r in rows if r.get("field_staff_id")}
    billed_ids = {r.get("created_by") for r in rows if r.get("created_by")}
    all_ids = list(staff_ids | billed_ids)
    staff_map: dict[str, str] = {}
    if all_ids:
        async for s in db.staff.find(
            {"id": {"$in": all_ids}, "tenant_id": tid},
            {"_id": 0, "id": 1, "name": 1}):
            staff_map[s["id"]] = s.get("name") or ""
        async for u in db.users.find(
            {"id": {"$in": all_ids}, "tenant_id": tid},
            {"_id": 0, "id": 1, "name": 1}):
            staff_map.setdefault(u["id"], u.get("name") or "")

    pkg_ids = {r.get("package_id") for r in rows if r.get("package_id")}
    pkg_map: dict[str, str] = {}
    if pkg_ids:
        async for p in db.packages.find(
            {"id": {"$in": list(pkg_ids)}, "tenant_id": tid},
            {"_id": 0, "id": 1, "name": 1}):
            pkg_map[p["id"]] = p.get("name") or ""

    def _lines_summary(inv: dict) -> str:
        items = inv.get("items") or []
        parts = []
        for it in items[:6]:
            label = (it.get("label") or "").strip()
            qty = it.get("qty")
            if not label: continue
            if qty:
                parts.append(f"{label} × {qty}")
            else:
                parts.append(label)
        return " · ".join(parts)[:220]

    out = []
    for r in rows:
        anchor_date = r.get("service_date") or (r.get("created_at") or "")[:10]
        try:
            days_off = (
                _dt.strptime(anchor_date, "%Y-%m-%d").date() - anchor
            ).days
        except Exception:
            days_off = None
        out.append({
            "id":                r.get("id"),
            "invoice_no":        r.get("invoice_no"),
            "service_date":      r.get("service_date"),
            "created_at":        r.get("created_at"),
            "days_from_target":  days_off,
            "same_day":          days_off == 0,
            "field_staff_id":    r.get("field_staff_id"),
            "field_staff_name":  staff_map.get(r.get("field_staff_id") or "", ""),
            "billed_by_id":      r.get("created_by"),
            "billed_by_name":    staff_map.get(r.get("created_by") or "", ""),
            "package_id":        r.get("package_id"),
            "package_name":      pkg_map.get(r.get("package_id") or "", ""),
            "package_lines":     _lines_summary(r),
            "subtotal":          r.get("subtotal") or 0,
            "gst_amount":        r.get("gst_amount") or 0,
            "total":             r.get("total") or 0,
            "payment_status":    r.get("payment_status"),
            "status":            r.get("status"),
            "payment_method":    r.get("payment_method"),
            "paid_at":           r.get("paid_at"),
        })
    return {
        "count":       len(out),
        "same_day":    sum(1 for x in out if x["same_day"]),
        "window_days": window_days,
        "target_date": anchor.isoformat(),
        "rows":        out,
    }


@router.get("/finance/invoices/drafts")
async def list_draft_invoices_iter39(user: dict = Depends(require_roles(
        ROLE_SUPERADMIN, ROLE_ADMIN, ROLE_MANAGER, ROLE_OFFICE, ROLE_OFFICE_NEW))):
    """Draft invoices awaiting office verification. Ordered oldest-first
    so front-of-queue drafts are surfaced to office staff.

    NOTE: Must be declared BEFORE `/finance/invoices/{iid}` — FastAPI matches
    routes in registration order and the parameterised route would otherwise
    treat 'drafts' as an invoice-id and return 404.
    """
    rows = await db.invoices.find(
        {"tenant_id": user["tenant_id"], "status": "draft"},
        {"_id": 0},
    ).sort("created_at", 1).to_list(500)
    return rows


@router.get("/finance/invoices/{iid}")
async def get_invoice(iid: str, request: Request,
                       user: dict = Depends(get_current_user)):
    inv = await db.invoices.find_one({"id": iid, "tenant_id": user["tenant_id"]}, {"_id": 0})
    if not inv:
        raise HTTPException(404, "Not found")
    base = await _public_base_url_for_tenant(request, user["tenant_id"])
    inv["ebill_url"] = _build_ebill_url(base, inv["invoice_no"])
    return inv


async def _statement_context(inv: dict, tid: str) -> None:
    """Payments audit, bags (this invoice + remaining stock) and dues for the detailed PDF."""
    staff_logins: dict = {}

    async def login_of(uid):
        if not uid:
            return None
        if uid not in staff_logins:
            u = await db.users.find_one({"id": uid}, {"_id": 0, "email": 1, "username": 1, "phone": 1}) \
                or await db.staff.find_one({"id": uid}, {"_id": 0, "phone": 1, "email": 1, "device_id": 1}) or {}
            staff_logins[uid] = u
        return staff_logins[uid]

    pays = []
    async for t in db.transactions.find({"tenant_id": tid, "invoice_id": inv["id"], "status": {"$in": ["paid", "refunded", "captured"]}},
                                        {"_id": 0}).sort("created_at", 1):
        manual = t.get("provider") == "manual" or t.get("verify_mode") == "manual"
        u = await login_of(t.get("verified_by_id")) if manual else {}
        dev = " / ".join(x for x in [t.get("device_id") or (u or {}).get("device_id"), t.get("client_ip")] if x)
        pays.append({
            "paid_at": t.get("paid_at") or t.get("created_at"), "amount": t.get("amount"),
            "method": t.get("method") or t.get("provider"),
            "txn_type": {"payment": "Payment", "refund": "Refund"}.get(t.get("type"), t.get("type")) + (f" · {t['provider']}" if t.get("provider") else ""),
            "txn_id": " / ".join(x for x in [t.get("txn_no"), t.get("external_txn_no"), t.get("gateway_payment_id") or t.get("razorpay_payment_id")] if x),
            "verify_mode": "Manual" if manual else "System",
            "verified_by": ((t.get("verified_by_name") or "—") if manual else f"System · {str(t.get('provider') or t.get('method') or 'gateway').title()} payment gateway") + (f" ({t['verified_by_role']})" if t.get("verified_by_role") else "")
                           + (f" · collected by {t['staff_in_charge_name']}" if t.get("staff_in_charge_name") else ""),
            "login": t.get("verified_by_login") or (u or {}).get("email") or (u or {}).get("username") or (u or {}).get("phone") or ("payment gateway" if not manual else None),
            "device": dev or ("gateway" if not manual else None),
        })
    async for p in db.payments.find({"tenant_id": tid, "$or": [{"invoice_no": inv["invoice_no"]}, {"invoice_id": inv["id"]}],
                                     "status": {"$in": ["captured", "paid"]}}, {"_id": 0}):
        if any(p.get("razorpay_payment_id") and p["razorpay_payment_id"] in (x["txn_id"] or "") for x in pays):
            continue
        pays.append({"paid_at": p.get("paid_at") or p.get("created_at"), "amount": p.get("amount"), "method": p.get("method") or "online",
                     "txn_type": f"Payment · razorpay ({p.get('purpose') or 'invoice'})", "txn_id": p.get("razorpay_payment_id") or p.get("id"),
                     "verify_mode": "System", "verified_by": "System · Razorpay payment gateway", "login": "payment gateway", "device": "gateway"})
    if not pays and inv.get("payment_status") == "paid":
        manual = bool(inv.get("payment_verified_by_id"))
        u = await login_of(inv.get("payment_verified_by_id")) if manual else {}
        pays.append({"paid_at": inv.get("paid_at"), "amount": float(inv.get("total") or 0) - float(inv.get("balance_due") or 0),
                     "method": inv.get("payment_method"), "txn_type": "Payment", "txn_id": inv.get("payment_txn_no") or inv.get("paid_txn_id"),
                     "verify_mode": "Manual" if manual else "System", "verified_by": inv.get("payment_verified_by") if manual else f"System · {str(inv.get('payment_method') or 'gateway').title()}",
                     "login": (u or {}).get("email") or (u or {}).get("phone"), "device": None})
    if inv.get("prepaid_amount") and not any("prepaid" in (x["txn_type"] or "") for x in pays):
        pays.insert(0, {"paid_at": inv.get("prepaid_at") or inv.get("created_at"), "amount": inv.get("prepaid_amount"), "method": "online",
                        "txn_type": "Prepaid on booking", "txn_id": inv.get("prepaid_txn_id"), "verify_mode": "System",
                        "verified_by": "auto · payment-gateway", "login": "payment gateway", "device": "gateway"})
    inv["_payments"] = pays

    q = {"tenant_id": tid, "$or": [{"invoice_id": inv["id"]}] + ([{"qr_code": {"$in": inv["field_bag_codes"]}}] if inv.get("field_bag_codes") else [])}
    seen = {b.get("qr_code") for b in inv.get("_qr_bags") or []}
    extra = [b async for b in db.qr_bags.find(q, {"_id": 0}).limit(300) if b.get("qr_code") not in seen]
    inv["_qr_bags"] = (inv.get("_qr_bags") or []) + extra
    cid = inv.get("customer_id")
    inv["_remaining_bags"] = await db.qr_bags.find(
        {"tenant_id": tid, "customer_id": cid, "status": {"$in": ["assigned", "delivered"]}},
        {"_id": 0, "qr_code": 1, "waste_category": 1, "status": 1, "assigned_at": 1, "delivered_at": 1, "created_at": 1},
    ).sort("qr_code", 1).to_list(500) if cid else []

    this_due = 0.0 if inv.get("payment_status") == "paid" else payable(inv)
    others = []
    if cid:
        async for o in db.invoices.find({"tenant_id": tid, "customer_id": cid, "id": {"$ne": inv["id"]},
                                         "payment_status": {"$in": ["unpaid", "partial", "overdue"]}, "status": {"$nin": ["draft", "rejected", "cancelled", "void"]}},
                                        {"_id": 0, "invoice_no": 1, "date": 1, "due_date": 1, "total": 1, "balance_due": 1}).sort("date", 1).limit(100):
            o["due"] = payable(o)
            if o["due"] > 0:
                others.append(o)
    cust = await db.customers.find_one({"id": cid, "tenant_id": tid}, {"_id": 0, "wallet_balance": 1}) if cid else None
    other_sum = round(sum(o["due"] for o in others), 2)
    rows = ([{"invoice_no": inv["invoice_no"], "date": inv.get("date"), "due_date": inv.get("due_date"), "total": inv.get("total"), "due": this_due}]
            if this_due > 0 else []) + others
    inv["_dues"] = {"this_invoice": this_due, "others": other_sum, "wallet": float((cust or {}).get("wallet_balance") or 0),
                    "total": round(this_due + other_sum, 2), "invoices": rows}


@router.get("/finance/invoices/{iid}/pdf")
async def invoice_pdf(iid: str, request: Request, detailed: int = 0,
                       paper: str = "a4",
                       user: dict = Depends(get_current_user)):
    """Download the invoice PDF. When `detailed=1` (iter 39), the pipeline
    stamps GPS, QR-bag ids, chain-of-custody, and assigned staff onto the
    invoice document before rendering — the pdf_service falls back to the
    default template if these blocks are absent.

    Iter 138 — `paper=a4|a5|thermal` chooses the layout size."""
    paper = (paper or "a4").lower()
    if paper not in ("a4", "a5", "thermal"):
        raise HTTPException(400, "paper must be one of: a4, a5, thermal")
    inv = await db.invoices.find_one({"id": iid, "tenant_id": user["tenant_id"]}, {"_id": 0})
    if not inv:
        raise HTTPException(404, "Not found")
    tenant = await db.tenants.find_one({"id": user["tenant_id"]}, {"_id": 0}) or {}
    settings = await _get_settings(user["tenant_id"])
    base = await _public_base_url_for_tenant(request, user["tenant_id"])
    verify_url = f"{base}/ebill/{inv['invoice_no']}"
    # Detailed variant — attach extra context so the PDF renderer can
    # include GPS, QR bags, chain-of-custody, and assigned staff blocks.
    if detailed:
        inv.setdefault("_detailed", True)
        # Enrich customer block from the source record (invoice.customer often
        # only holds name/phone; the detailed page wants address, LSGD, ward,
        # haritha mithram etc).
        try:
            src = await db.customers.find_one(
                {"id": inv["customer_id"], "tenant_id": user["tenant_id"]},
                {"_id": 0, "address": 1, "landmark": 1, "house_no": 1, "house_name": 1,
                  "haritha_mithram_id": 1, "lsgd_id": 1, "ward_id": 1,
                  "district_id": 1, "state_id": 1, "customer_code": 1,
                  "property_ownership": 1, "registration_cert_required": 1,
                  "latitude": 1, "longitude": 1, "gps_captured_at": 1},
            )
            if src:
                merged = {**src, **(inv.get("customer") or {})}
                # Prefer real customer address if the invoice snapshot has none
                if not (inv.get("customer") or {}).get("address") and src.get("address"):
                    merged["address"] = src["address"]
                inv["customer"] = merged
                # Resolve LSGD + ward names for display
                if src.get("lsgd_id"):
                    ls = await db.locations.find_one(
                        {"id": src["lsgd_id"]}, {"_id": 0, "name": 1},
                    )
                    if ls: inv["customer"]["lsgd_name"] = ls.get("name")
                if src.get("ward_id"):
                    wd = await db.locations.find_one(
                        {"id": src["ward_id"]}, {"_id": 0, "name": 1},
                    )
                    if wd: inv["customer"]["ward_name"] = wd.get("name")
        except Exception:
            pass
        # Resolve package name from db.packages when the invoice has package_id
        # but no linked SR (typical for manual admin invoices).
        if inv.get("package_id"):
            try:
                pkg = await db.packages.find_one(
                    {"id": inv["package_id"], "tenant_id": user["tenant_id"]},
                    {"_id": 0, "name": 1, "price": 1, "gst_percent": 1},
                )
                if pkg:
                    inv["_package"] = pkg
            except Exception:
                pass
        if inv.get("service_request_id"):
            sr = await db.service_requests.find_one(
                {"id": inv["service_request_id"], "tenant_id": user["tenant_id"]},
                {"_id": 0, "id": 1, "request_no": 1, "package_name": 1,
                  "assigned_staff_id": 1, "assigned_staff_name": 1,
                  "assigned_vehicle_no": 1, "scheduled_date": 1,
                  "scheduled_slot": 1, "completed_at": 1, "created_at": 1,
                  "collection_team_id": 1, "field_gps": 1},
            )
            if sr:
                inv["_sr"] = sr
        if inv.get("field_bag_codes"):
            qr_bags = await db.qr_bags.find(
                {"tenant_id": user["tenant_id"], "qr_code": {"$in": inv["field_bag_codes"]}},
                {"_id": 0},
            ).to_list(200)
            # Enrich bags with waste name/category so the PDF table can
            # print human-readable columns.
            wt_ids = list({b.get("waste_type_id") for b in qr_bags if b.get("waste_type_id")})
            wt_map: dict = {}
            if wt_ids:
                async for w in db.waste_types.find(
                    {"tenant_id": user["tenant_id"], "id": {"$in": wt_ids}},
                    {"_id": 0, "id": 1, "category": 1, "waste_name": 1, "name": 1},
                ):
                    wt_map[w["id"]] = w
            for b in qr_bags:
                wt = wt_map.get(b.get("waste_type_id") or "") or {}
                b["waste_category"] = b.get("waste_category") or wt.get("category")
                b["waste_name"] = b.get("waste_name") or wt.get("waste_name") or wt.get("name")
            inv["_qr_bags"] = qr_bags
        await _statement_context(inv, user["tenant_id"])
    pdf_cfg = await _get_pdf_settings(user["tenant_id"])
    if paper == "thermal":
        from pdf_service import generate_invoice_thermal_pdf
        pdf = generate_invoice_thermal_pdf(inv, tenant, inv["customer"],
                                            verify_url, pdf_cfg=pdf_cfg)
    else:
        pdf = generate_invoice_pdf(inv, tenant, inv["customer"], verify_url,
                                    settings=settings, paper=paper, pdf_cfg=pdf_cfg)
    suffix = "-detailed" if detailed else ""
    if paper != "a4":
        suffix += f"-{paper}"
    return StreamingResponse(
        io.BytesIO(pdf), media_type="application/pdf",
        headers={"Content-Disposition": f'attachment; filename="{inv["invoice_no"]}{suffix}.pdf"'},
    )


@router.get("/finance/verify/{invoice_no}")
async def verify_invoice(invoice_no: str):
    """Public verification endpoint — no auth, returns minimal invoice info."""
    inv = await db.invoices.find_one({"invoice_no": invoice_no}, {"_id": 0})
    if not inv:
        raise HTTPException(404, "Invoice not found")
    return {
        "invoice_no": inv["invoice_no"],
        "date": inv.get("date"),
        "total": inv["total"],
        "customer_name": inv["customer"]["name"],
        "payment_status": inv["payment_status"],
        "verified": True,
    }


# ---------------- Draft invoice verification workflow (iter 39) ----------------


@router.post("/finance/invoices/{iid}/approve")
async def approve_invoice(iid: str, body: InvoiceVerifyIn, request: Request,
                           user: dict = Depends(require_roles(
                               ROLE_SUPERADMIN, ROLE_ADMIN, ROLE_MANAGER,
                               ROLE_OFFICE, ROLE_OFFICE_NEW))):
    """Approve a draft invoice → finalize invoice_no + ebill_url, flip
    payment_status to `unpaid`. Sends the customer WhatsApp/email in a
    downstream step (existing pipeline)."""
    tid = user["tenant_id"]
    inv = await db.invoices.find_one({"id": iid, "tenant_id": tid}, {"_id": 0})
    if not inv:
        raise HTTPException(404, "Invoice not found")
    if inv.get("status") != "draft":
        raise HTTPException(400, f"Invoice is already {inv.get('status')}")
    now = now_iso()
    # Finalise the e-bill URL now that the invoice is going live.
    base = await _public_base_url_for_tenant(request, tid)
    ebill_url = _build_ebill_url(base, inv["invoice_no"])
    upd = {
        "status": "issued",
        "payment_status": "unpaid",
        "verified_at": now,
        "verified_by_id": user["id"],
        "verified_by_name": user.get("name") or user.get("email"),
        "verified_by_role": user["role"],
        "verify_remarks": body.remarks,
        "ebill_url": ebill_url,
    }
    await db.invoices.update_one({"id": iid, "tenant_id": tid}, {"$set": upd})
    await audit(tid, user["id"], "invoice.approve", iid,
                meta={"invoice_no": inv["invoice_no"], "remarks": body.remarks})
    from invoice_prepaid import apply_prepaid
    await apply_prepaid(tid, iid)
    return {"success": True, "invoice_no": inv["invoice_no"], "ebill_url": ebill_url}


@router.post("/finance/invoices/{iid}/reject")
async def reject_invoice(iid: str, body: InvoiceRejectIn,
                          user: dict = Depends(require_roles(
                              ROLE_SUPERADMIN, ROLE_ADMIN, ROLE_MANAGER,
                              ROLE_OFFICE, ROLE_OFFICE_NEW))):
    """Reject a draft invoice → status `rejected`, notification is pushed
    to the field staff so they can revise the collection weight or
    re-attempt via the field app."""
    tid = user["tenant_id"]
    inv = await db.invoices.find_one({"id": iid, "tenant_id": tid}, {"_id": 0})
    if not inv:
        raise HTTPException(404, "Invoice not found")
    if inv.get("status") != "draft":
        raise HTTPException(400, f"Invoice is already {inv.get('status')}")
    now = now_iso()
    await db.invoices.update_one(
        {"id": iid, "tenant_id": tid},
        {"$set": {
            "status": "rejected",
            "rejected_at": now,
            "rejected_by_id": user["id"],
            "rejected_by_name": user.get("name") or user.get("email"),
            "reject_remarks": body.remarks,
            "reject_edit_hint": body.edit_hint,
        }},
    )
    # Notify field staff
    if inv.get("field_staff_id"):
        await db.notifications.insert_one({
            "id": new_id(), "tenant_id": tid,
            "invoice_id": iid, "invoice_no": inv["invoice_no"],
            "recipient_type": "staff", "recipient_id": inv["field_staff_id"],
            "subject": f"Draft invoice {inv['invoice_no']} rejected",
            "body": f"Office review returned this draft. Remarks: {body.remarks}",
            "kind": "invoice_rejected",
            "created_at": now, "read_at": None, "dismissed_at": None,
        })
    await audit(tid, user["id"], "invoice.reject", iid,
                meta={"invoice_no": inv["invoice_no"], "remarks": body.remarks})
    return {"success": True}


@router.get("/ebill/{invoice_no}/pdf")
async def public_ebill_pdf(invoice_no: str, request: Request):
    """Public PDF download — no auth, by invoice_no.

    Generates a real PDF using the same `generate_invoice_pdf` pipeline used
    by the email-send flow, so the saved file matches the e-mailed
    attachment exactly. Returns 404 if the invoice doesn't exist.
    """
    from pdf_service import generate_invoice_pdf
    inv = await db.invoices.find_one({"invoice_no": invoice_no}, {"_id": 0})
    if not inv:
        raise HTTPException(404, "Invoice not found")
    tid = inv["tenant_id"]
    tenant = await db.tenants.find_one({"id": tid}, {"_id": 0}) or {}
    settings = await _get_settings(tid)
    base = await _public_base_url_for_tenant(request, tid)
    ebill_url = _build_ebill_url(base, invoice_no)
    cust = inv.get("customer") or {}
    try:
        pdf_bytes = generate_invoice_pdf(inv, tenant, cust, ebill_url,
                                           settings=settings)
    except Exception as e:  # noqa: BLE001
        raise HTTPException(500, f"PDF generation failed: {e}")
    return StreamingResponse(
        iter([pdf_bytes]),
        media_type="application/pdf",
        headers={
            "Content-Disposition":
            f'attachment; filename="{invoice_no}.pdf"',
            "Cache-Control": "no-store, no-cache, must-revalidate",
        },
    )


@router.get("/ebill/{invoice_no}")
async def public_ebill(invoice_no: str, request: Request, response: Response):
    """Public ebill view — no auth. Returns invoice JSON for downstream PDF/HTML rendering.

    No-store headers are critical here: each invoice_no is a distinct URL, but
    some intermediaries (and aggressive browsers) cache the previous response
    by URL key. Forcing no-store guarantees the e-bill always reflects the
    canonical DB state — never a stale "previous bill" snapshot.
    """
    from num_to_words import amount_in_words
    response.headers["Cache-Control"] = "no-store, no-cache, must-revalidate"
    response.headers["Pragma"] = "no-cache"
    response.headers["Expires"] = "0"
    inv = await db.invoices.find_one({"invoice_no": invoice_no}, {"_id": 0})
    if not inv:
        raise HTTPException(404, "Invoice not found")
    tid = inv["tenant_id"]
    tenant = await db.tenants.find_one({"id": tid},
                                         {"_id": 0, "name": 1, "address": 1, "gstin": 1}) or {}
    settings = await _get_settings(tid)
    ebill_url = inv.get("ebill_url") or ""
    base = await _public_base_url_for_tenant(request, tid)
    ebill_url = _build_ebill_url(base, invoice_no)
    return {
        "invoice_no": inv["invoice_no"],
        "date": inv.get("date"),
        "customer": inv.get("customer"),
        "items": inv.get("items", []),
        "subtotal": inv.get("subtotal"),
        "gst_rate": inv.get("gst_rate"),
        "gst_amount": inv.get("gst_amount"),
        "gst_breakdown": inv.get("gst_breakdown") or [],
        "total": inv.get("total"),
        "total_in_words": amount_in_words(inv.get("total") or 0),
        "payment_status": inv.get("payment_status"),
        "prepaid_amount": inv.get("prepaid_amount"),
        "wallet_paid_amount": inv.get("wallet_paid_amount"),
        "prepaid_paid_at": inv.get("prepaid_paid_at"),
        "prepaid_payment_id": inv.get("prepaid_payment_id"),
        "balance_due": inv.get("balance_due"),
        "package_id": inv.get("package_id"),
        # Service & billing attribution
        "service_date": inv.get("service_date"),
        "due_date": inv.get("due_date"),
        "field_staff_id": inv.get("field_staff_id"),
        "field_staff_name": inv.get("field_staff_name"),
        "consolidated_segments": inv.get("consolidated_segments") or [],
        "created_by_name": inv.get("created_by_name"),
        "created_by_role": inv.get("created_by_role"),
        # Verification trail
        "payment_method": inv.get("payment_method"),
        "payment_txn_no": inv.get("payment_txn_no"),
        "payment_txn_date": inv.get("payment_txn_date"),
        "payment_staff_in_charge_name": inv.get("payment_staff_in_charge_name"),
        "payment_verified_by": inv.get("payment_verified_by"),
        "payment_verified_at": inv.get("payment_verified_at"),
        "paid_at": inv.get("paid_at"),
        "ebill_url": ebill_url,
        "tenant": tenant,
        # Tenant-level UPI / payment helpers for the bill footer
        "upi_qr_image": settings.get("upi_qr_image"),
        "upi_id": settings.get("upi_id"),
        "business_name_for_upi": settings.get("business_name_for_upi"),
        "providers_enabled": settings.get("providers_enabled") or [],
        "default_provider": settings.get("default_provider"),
    }


@router.post("/finance/invoices/{iid}/manual-payment")
async def manual_payment(iid: str, body: ManualPaymentIn, request: Request,
                          user: dict = Depends(require_roles(ROLE_SUPERADMIN, ROLE_ADMIN,
                                                              ROLE_MANAGER))):
    """Mark an invoice paid via cash / UPI / cheque / bank_transfer.
    The currently-logged-in user is recorded as the verifier (auto, server-side)
    so this can't be spoofed from the client.
    """
    tid = user["tenant_id"]
    inv = await db.invoices.find_one({"id": iid, "tenant_id": tid}, {"_id": 0})
    if not inv:
        raise HTTPException(404, "Invoice not found")
    if inv.get("payment_status") == "paid":
        raise HTTPException(400, "Invoice already marked paid")
    # Resolve staff name if id supplied
    staff_name = body.staff_in_charge_name
    if body.staff_in_charge_id and not staff_name:
        s = await db.field_staff.find_one(
            {"id": body.staff_in_charge_id, "tenant_id": tid},
            {"_id": 0, "name": 1},
        )
        staff_name = (s or {}).get("name")
    txn_id = new_id()
    now = now_iso()
    txn_doc = {
        "id": txn_id, "tenant_id": tid,
        "type": "payment", "customer_id": inv.get("customer_id"),
        "invoice_id": iid, "invoice_no": inv["invoice_no"],
        "txn_no": f"MAN-{int(datetime.now(timezone.utc).timestamp())}",
        "amount": body.amount if body.amount is not None else payable(inv),
        "status": "paid",
        "provider": "manual",
        "method": body.method,
        "external_txn_no": body.txn_no,
        "txn_date": body.txn_date,
        "staff_in_charge_id": body.staff_in_charge_id,
        "staff_in_charge_name": staff_name,
        "verified_by_id": user["id"],
        "verified_by_name": user.get("name") or user.get("email"),
        "verified_by_role": user.get("role"),
        "verified_by_login": user.get("email") or user.get("username") or user.get("phone"),
        "verify_mode": "manual",
        "client_ip": (request.headers.get("x-forwarded-for") or (request.client.host if request.client else "") or "").split(",")[0].strip(),
        "device_id": (request.headers.get("x-device-id") or "")[:64] or None,
        "user_agent": (request.headers.get("user-agent") or "")[:200],
        "verified_at": now,
        "paid_at": now,
        "notes": body.notes,
        "created_at": now,
    }
    await db.transactions.insert_one(txn_doc)
    await db.invoices.update_one(
        {"id": iid, "tenant_id": tid},
        {"$set": {
            "payment_status": "paid",
            "balance_due": 0.0,
            "paid_at": now,
            "paid_txn_id": txn_id,
            "payment_method": body.method,
            "payment_txn_no": body.txn_no,
            "payment_txn_date": body.txn_date,
            "payment_staff_in_charge_id": body.staff_in_charge_id,
            "payment_staff_in_charge_name": staff_name,
            "payment_verified_by_id": user["id"],
            "payment_verified_by": user.get("name") or user.get("email"),
            "payment_verified_at": now,
            "payment_notes": body.notes,
        }},
    )
    await audit(tid, user["id"], "finance.payment.manual_verify", inv["invoice_no"],
                meta={"method": body.method, "txn_no": body.txn_no,
                       "amount": txn_doc["amount"]})
    # Referral reward hook — credits referrer 10% on first PACKAGE payment
    inv_after = await db.invoices.find_one({"id": iid, "tenant_id": tid}, {"_id": 0})
    if inv_after:
        from referral_routes import maybe_credit_referral, maybe_credit_partner_commission
        await maybe_credit_referral(tid, inv_after)
        await maybe_credit_partner_commission(tid, inv_after)
    return {"success": True, "txn_id": txn_id, "invoice_no": inv["invoice_no"]}


# ---------- WhatsApp send (invoice notification) ----------
class InvoiceWhatsAppIn(BaseModel):
    mode: Literal["api", "manual"] = "manual"
    message: Optional[str] = None  # override the default template


def _format_inr(amt) -> str:
    try:
        return f"₹{float(amt or 0):,.2f}"
    except Exception:
        return f"₹{amt}"


def _build_invoice_whatsapp_message(inv: dict, tenant: dict, ebill_url: str,
                                       payment_link: Optional[str] = None) -> str:
    """Build the customer-facing WhatsApp text per spec."""
    customer = inv.get("customer") or {}
    name = customer.get("name") or "Customer"
    invoice_no = inv.get("invoice_no") or ""
    service_date = inv.get("service_date") or inv.get("date") or ""
    total = _format_inr(inv.get("total"))
    brand = ((tenant or {}).get("name") or "Rescigo Health").strip()
    pay_line = ""
    if payment_link:
        pay_line = f"Payment link: {payment_link}\n"
    elif inv.get("payment_status") != "paid":
        pay_line = "Payment can be made directly from the e-bill page.\n"
    return (
        f"Dear {name},\n\n"
        f"Your service bill {invoice_no} has been generated.\n"
        f"Service date: {service_date}\n"
        f"Total amount: {total}\n\n"
        f"E-bill: {ebill_url}\n"
        f"{pay_line}"
        f"\nThank you for choosing {brand}."
    )


@router.post("/finance/invoices/{iid}/whatsapp")
async def send_invoice_whatsapp(iid: str, body: InvoiceWhatsAppIn,
                                  request: Request,
                                  user: dict = Depends(require_roles(
                                      ROLE_SUPERADMIN, ROLE_ADMIN, ROLE_MANAGER, ROLE_OFFICE, ROLE_OFFICE_NEW))):
    """Generate the invoice WhatsApp message + wa.me URL for the agent to open
    (mode=manual) or simulate API send (mode=api). Tracks send count + audit.
    Returns {url, message, phone, sent, mode}.

    API mode sends through the WhatsApp CRM (2Factor): free text + PDF inside the
    24h window, otherwise the approved template mapped to the "New invoice" event.
    """
    import urllib.parse
    tid = user["tenant_id"]
    inv = await db.invoices.find_one({"id": iid, "tenant_id": tid}, {"_id": 0})
    if not inv:
        raise HTTPException(404, "Invoice not found")
    customer = inv.get("customer") or {}
    phone = (customer.get("phone") or "").lstrip("+").strip()
    if not phone:
        raise HTTPException(400, "Customer has no phone number on file")

    # Resolve canonical e-bill URL (always fully qualified, tenant-aware)
    base = await _public_base_url_for_tenant(request, tid)
    ebill_url = _build_ebill_url(base, inv["invoice_no"])

    # Cached payment link (if any was previously created) — we don't auto-create
    # one here; the e-bill page itself has a "Pay Now" button.
    payment_link = inv.get("payment_link") or None

    tenant = await db.tenants.find_one({"id": tid}, {"_id": 0}) or {}
    message = body.message or _build_invoice_whatsapp_message(
        inv, tenant, ebill_url, payment_link)
    if len(message) > 1500:
        message = message[:1497] + "..."

    from whatsapp_core import wa_phone
    wa_url = f"https://wa.me/{wa_phone(phone) or phone}?text={urllib.parse.quote(message)}"

    wa_status = None
    if body.mode == "api":
        import whatsapp_core as W
        from whatsapp_crm_routes import _send_event, _check
        conv = await W.upsert_conv(tid, W.wa_phone(phone), customer.get("name"))
        d = await W.invoice_data(inv)
        m = _check(await _send_event(tid, conv, "invoice", d, user, body.message or message,
                                     {"url": d["_doc_url"], "name": d["_doc_name"]}))
        wa_status = m.get("status")
    # Track on the invoice doc
    now = now_iso()
    await db.invoices.update_one(
        {"id": iid, "tenant_id": tid},
        {"$set": {"whatsapp_last_sent_at": now,
                   "whatsapp_last_mode": body.mode},
         "$inc": {"whatsapp_count": 1}},
    )
    await audit(tid, user["id"], f"finance.invoice.whatsapp.{body.mode}",
                inv["invoice_no"],
                meta={"phone": phone, "ebill_url": ebill_url})
    return {"sent": True, "mode": body.mode, "url": wa_url, "status": wa_status,
            "message": message, "phone": phone,
            "ebill_url": ebill_url}


@router.post("/ebill/{invoice_no}/pay")
async def public_create_order(invoice_no: str,
                                provider: Optional[str] = None):
    """Public no-auth endpoint — creates a payment order from the e-bill page so
    customers can click Pay Now directly. Locks to the tenant of the invoice.
    """
    inv = await db.invoices.find_one({"invoice_no": invoice_no}, {"_id": 0})
    if not inv:
        raise HTTPException(404, "Invoice not found")
    if inv["payment_status"] == "paid":
        raise HTTPException(400, "Already paid")
    tid = inv["tenant_id"]
    settings = await _get_settings(tid)
    provider_key = provider or settings["default_provider"]
    if provider_key not in (settings["providers_enabled"] or []):
        raise HTTPException(400, f"Provider '{provider_key}' not enabled")
    provider_impl = get_provider(provider_key)
    if not provider_impl:
        raise HTTPException(400, "Unknown provider")
    order = await provider_impl.create_order(
        amount=round(inv["total"] * 100), currency="INR",
        meta={"invoice_id": inv["id"], "invoice_no": invoice_no},
    )
    txn = {
        "id": new_id(), "tenant_id": tid,
        "txn_no": f"TXN-{new_id()[:10].upper()}",
        "invoice_id": inv["id"], "invoice_no": invoice_no,
        "customer_id": inv.get("customer_id"),
        "amount": inv["total"], "currency": "INR",
        "provider": provider_key,
        "provider_order_id": order["order_id"],
        "status": "created",
        "date": datetime.now(timezone.utc).strftime("%Y-%m-%d"),
        "created_at": now_iso(),
        "source": "ebill_public",
        "demo": True,
    }
    await db.transactions.insert_one(txn)
    txn.pop("_id", None)
    return {"transaction": txn, "checkout": order, "provider": provider_key}


# ---------------- Payments ----------------
@router.post("/finance/orders")
async def create_order(body: CreateOrderIn,
                        user: dict = Depends(require_roles(*FINANCE_OPERATORS))):
    tid = user["tenant_id"]
    inv = await db.invoices.find_one({"id": body.invoice_id, "tenant_id": tid}, {"_id": 0})
    if not inv:
        raise HTTPException(404, "Invoice not found")
    if inv["payment_status"] == "paid":
        raise HTTPException(400, "Already paid")
    settings = await _get_settings(tid)
    provider_key = body.provider or settings["default_provider"]
    if provider_key not in settings["providers_enabled"]:
        raise HTTPException(400, f"Provider '{provider_key}' not enabled for this tenant")
    provider = get_provider(provider_key)
    if not provider:
        raise HTTPException(400, "Unknown provider")
    order = await provider.create_order(
        amount=round(inv["total"] * 100), currency="INR",
        meta={"invoice_id": inv["id"], "invoice_no": inv["invoice_no"]},
    )
    txn = {
        "id": new_id(), "tenant_id": tid,
        "txn_no": f"TXN-{new_id()[:10].upper()}",
        "invoice_id": inv["id"], "invoice_no": inv["invoice_no"],
        "customer_id": inv.get("customer_id"),
        "amount": inv["total"],
        "currency": "INR",
        "provider": provider_key,
        "provider_order_id": order["order_id"],
        "status": "created", "date": datetime.now(timezone.utc).strftime("%Y-%m-%d"),
        "created_at": now_iso(),
        "demo": True,
    }
    await db.transactions.insert_one(txn)
    await audit(tid, user["id"], "finance.order.create", txn["txn_no"],
                meta={"provider": provider_key})
    txn.pop("_id", None)
    return {"transaction": txn, "checkout": order}


@router.post("/finance/orders/{txn_id}/confirm-demo")
async def confirm_demo_payment(txn_id: str,
                                 user: dict = Depends(require_roles(*FINANCE_OPERATORS))):
    """Simulate a successful gateway webhook (DEMO only)."""
    tid = user["tenant_id"]
    txn = await db.transactions.find_one({"id": txn_id, "tenant_id": tid}, {"_id": 0})
    if not txn:
        raise HTTPException(404, "Not found")
    if txn["status"] == "paid":
        return {"already": True}
    await db.transactions.update_one(
        {"id": txn_id, "tenant_id": tid},
        {"$set": {"status": "paid", "paid_at": now_iso(),
                   "verified_by_name": "auto · payment-gateway",
                   "verified_at": now_iso()}},
    )
    await db.invoices.update_one(
        {"id": txn["invoice_id"], "tenant_id": tid},
        {"$set": {"payment_status": "paid", "paid_at": now_iso(),
                   "paid_txn_id": txn_id,
                   "payment_method": txn.get("provider"),
                   "payment_verified_by": "auto · payment-gateway",
                   "payment_verified_at": now_iso()}},
    )
    await audit(tid, user["id"], "finance.payment.demo_confirm", txn["txn_no"])
    # Referral reward hook
    inv_after = await db.invoices.find_one(
        {"id": txn["invoice_id"], "tenant_id": tid}, {"_id": 0})
    if inv_after:
        from referral_routes import maybe_credit_referral, maybe_credit_partner_commission
        await maybe_credit_referral(tid, inv_after)
        await maybe_credit_partner_commission(tid, inv_after)
    return {"success": True}


@router.get("/finance/transactions")
async def list_transactions(
    status: Optional[str] = None,
    q: Optional[str] = None,              # free-text: customer name / phone / txn / invoice
    type: Optional[str] = None,           # transaction "type" (payment / refund / ...)
    date_from: Optional[str] = None,      # ISO date, inclusive
    date_to: Optional[str] = None,        # ISO date, inclusive
    sort: str = "-created_at",            # `created_at` / `-created_at`
    limit: int = 200,
    user: dict = Depends(get_current_user),
):
    """List transactions with joined customer name/phone plus
    optional status / type / date filters. Powers the new Transactions
    module UI."""
    match: dict = {"tenant_id": user["tenant_id"]}
    if status:
        match["status"] = status
    if type:
        match["type"] = type
    if date_from:
        match.setdefault("created_at", {})["$gte"] = date_from
    if date_to:
        match.setdefault("created_at", {})["$lte"] = date_to + "T23:59:59"

    direction = -1 if sort.startswith("-") else 1
    key = sort.lstrip("-") or "created_at"

    rows = await db.transactions.find(match, {"_id": 0}) \
        .sort(key, direction).to_list(max(1, min(limit, 2000)))

    # Iter 255 · legacy rows (manual payments) had no customer_id — resolve via invoice
    missing_inv = list({r["invoice_id"] for r in rows if not r.get("customer_id") and r.get("invoice_id")})
    if missing_inv:
        inv_cust = {i["id"]: i.get("customer_id") async for i in db.invoices.find(
            {"tenant_id": user["tenant_id"], "id": {"$in": missing_inv}}, {"_id": 0, "id": 1, "customer_id": 1})}
        for r in rows:
            if not r.get("customer_id") and r.get("invoice_id"):
                r["customer_id"] = inv_cust.get(r["invoice_id"])
    # Join customer name / phone once per unique customer_id
    cust_ids = list({r.get("customer_id") for r in rows if r.get("customer_id")})
    lookup: dict = {}
    if cust_ids:
        async for c in db.customers.find(
            {"tenant_id": user["tenant_id"], "id": {"$in": cust_ids}},
            {"_id": 0, "id": 1, "name": 1, "phone": 1, "customer_code": 1},
        ):
            lookup[c["id"]] = c
    for r in rows:
        c = lookup.get(r.get("customer_id")) or {}
        r["customer_name"] = c.get("name")
        r["customer_phone"] = c.get("phone")
        r["customer_code"] = c.get("customer_code")
        r["type"] = r.get("type") or "payment"

    ql = (q or "").strip().lower()
    if ql:
        rows = [r for r in rows if
                ql in (r.get("customer_name") or "").lower()
                or ql in (r.get("customer_phone") or "").lower()
                or ql in (r.get("customer_code") or "").lower()
                or ql in (r.get("invoice_no") or "").lower()
                or ql in (r.get("txn_no") or "").lower()
                or ql in (r.get("type") or "").lower()]
    return rows


# ---------------- Dues ----------------
@router.get("/finance/dues")
async def dues(user: dict = Depends(get_current_user)):
    pipeline = [
        {"$match": {"tenant_id": user["tenant_id"], "payment_status": "unpaid"}},
        {"$group": {
            "_id": "$customer_id",
            "customer_name": {"$first": "$customer.name"},
            "outstanding": {"$sum": {"$ifNull": ["$balance_due", "$total"]}},
            "invoices": {"$sum": 1},
            "last_date": {"$max": "$date"},
        }},
        {"$sort": {"outstanding": -1}},
    ]
    rows = await db.invoices.aggregate(pipeline).to_list(500)
    out = []
    for r in rows:
        out.append({
            "customer_id": r["_id"], "customer_name": r["customer_name"],
            "outstanding": round(r["outstanding"], 2), "invoices": r["invoices"],
            "last_date": r["last_date"],
        })
    return out


# ---------------- Revenue ----------------
@router.get("/finance/revenue")
async def revenue(user: dict = Depends(get_current_user)):
    tid = user["tenant_id"]
    pipeline_paid = [
        {"$match": {"tenant_id": tid, "status": "paid"}},
        {"$group": {"_id": "$date", "amount": {"$sum": "$amount"}, "count": {"$sum": 1}}},
        {"$sort": {"_id": 1}},
    ]
    by_day = [{"date": r["_id"], "amount": round(r["amount"], 2), "count": r["count"]}
              for r in await db.transactions.aggregate(pipeline_paid).to_list(365)]

    pipeline_prov = [
        {"$match": {"tenant_id": tid, "status": "paid"}},
        {"$group": {"_id": "$provider", "amount": {"$sum": "$amount"}, "count": {"$sum": 1}}},
    ]
    by_provider = [{"provider": r["_id"], "amount": round(r["amount"], 2), "count": r["count"]}
                   for r in await db.transactions.aggregate(pipeline_prov).to_list(20)]

    total_paid = await db.transactions.aggregate([
        {"$match": {"tenant_id": tid, "status": "paid"}},
        {"$group": {"_id": None, "amount": {"$sum": "$amount"}, "count": {"$sum": 1}}},
    ]).to_list(1)
    # Iter 54 — exclude drafts + rejected from "invoiced" totals. Draft
    # invoices are still in the office verification queue and rejected
    # ones will never bill; counting them inflates the finance dashboard.
    invoiced_status_filter = {"$nin": ["draft", "rejected"]}
    total_invoiced = await db.invoices.aggregate([
        {"$match": {"tenant_id": tid, "status": invoiced_status_filter,
                     "payment_status": invoiced_status_filter}},
        {"$group": {"_id": None, "amount": {"$sum": "$total"}, "count": {"$sum": 1}}},
    ]).to_list(1)
    outstanding = await db.invoices.aggregate([
        {"$match": {"tenant_id": tid, "payment_status": "unpaid",
                     "status": invoiced_status_filter}},
        {"$group": {"_id": None, "amount": {"$sum": "$total"}}},
    ]).to_list(1)

    return {
        "total_paid": total_paid[0]["amount"] if total_paid else 0,
        "total_invoiced": total_invoiced[0]["amount"] if total_invoiced else 0,
        "outstanding": outstanding[0]["amount"] if outstanding else 0,
        "invoice_count": total_invoiced[0]["count"] if total_invoiced else 0,
        "paid_count": total_paid[0]["count"] if total_paid else 0,
        "by_day": by_day,
        "by_provider": by_provider,
    }


# ---------------- Refunds ----------------
@router.post("/finance/transactions/{txn_id}/refund")
async def refund(txn_id: str, body: RefundIn,
                  user: dict = Depends(require_roles(ROLE_SUPERADMIN, ROLE_ADMIN))):
    tid = user["tenant_id"]
    txn = await db.transactions.find_one({"id": txn_id, "tenant_id": tid}, {"_id": 0})
    if not txn:
        raise HTTPException(404, "Not found")
    if txn["status"] != "paid":
        raise HTTPException(400, "Only paid transactions can be refunded")
    if body.amount > txn["amount"]:
        raise HTTPException(400, "Refund amount exceeds transaction")
    refund_doc = {
        "id": new_id(), "tenant_id": tid,
        "txn_id": txn_id, "invoice_id": txn.get("invoice_id"),
        "amount": body.amount, "reason": body.reason,
        "status": "processed",  # demo — real gateway would be "pending"
        "created_by": user["id"], "created_at": now_iso(),
    }
    await db.refunds.insert_one(refund_doc)
    await db.transactions.update_one(
        {"id": txn_id, "tenant_id": tid},
        {"$set": {"status": "refunded", "refunded_at": now_iso()}},
    )
    await db.invoices.update_one(
        {"id": txn["invoice_id"], "tenant_id": tid},
        {"$set": {"payment_status": "refunded"}},
    )
    await audit(tid, user["id"], "finance.refund", txn["txn_no"],
                meta={"amount": body.amount})
    refund_doc.pop("_id", None)
    return refund_doc



# ============================================================
# INVOICE PENDING — service requests COMPLETED without an invoice
# ============================================================
@router.get("/finance/pending-invoices")
async def list_pending_invoices(
    user: dict = Depends(require_roles(*FINANCE_OPERATORS)),
):
    """All COMPLETED service requests that have not yet had an invoice generated.
    Drives the new "Finance → Invoice Pending" submodule."""
    tid = user["tenant_id"]
    rows = await db.service_requests.find(
        {
            "tenant_id": tid,
            "status": "COMPLETED",
            # Iter 136 — hide SRs that already have EITHER a finalised
            # invoice OR an open draft; opening the SR pencil again now
            # returns the existing draft instead of spawning a duplicate,
            # but the pending list should reflect the "already handled"
            # state so office staff don't accidentally re-touch it.
            "$and": [
                {"$or": [
                    {"invoice_id": {"$exists": False}},
                    {"invoice_id": None},
                ]},
                {"$or": [
                    {"draft_invoice_id": {"$exists": False}},
                    {"draft_invoice_id": None},
                ]},
            ],
        },
        {"_id": 0},
    ).sort("completed_at", -1).to_list(100000)
    cids = list({r.get("customer_id") for r in rows if r.get("customer_id")})
    sids = list({r.get("assigned_staff_id") for r in rows if r.get("assigned_staff_id")})
    custs = {c["id"]: c async for c in db.customers.find({"id": {"$in": cids}}, {"_id": 0, "id": 1, "name": 1, "phone": 1, "customer_code": 1})}
    staff = {s["id"]: s.get("name") async for s in db.field_staff.find({"id": {"$in": sids}}, {"_id": 0, "id": 1, "name": 1})}
    for r in rows:
        c = custs.get(r.get("customer_id")) or {}
        r["customer_name"] = r.get("customer_name") or c.get("name")
        r["customer_phone"] = r.get("customer_phone") or c.get("phone")
        r["customer_code"] = r.get("customer_code") or c.get("customer_code")
        r["assigned_staff_name"] = r.get("assigned_staff_name") or staff.get(r.get("assigned_staff_id"))
    out = []
    for r in rows:
        out.append({
            "id": r["id"],
            "request_no": r.get("request_no"),
            "customer_id": r.get("customer_id"),
            "customer_name": r.get("customer_name"),
            "customer_code": r.get("customer_code"),
            "customer_phone": r.get("customer_phone"),
            "service_category": r.get("service_category"),
            "service_category_type": r.get("service_category_type"),
            "waste_category": r.get("waste_category"),
            "package_id": r.get("package_id"),
            "package_name": r.get("package_name"),
            "priority": r.get("priority"),
            "preferred_date": r.get("preferred_date"),
            "scheduled_date": r.get("scheduled_date"),
            "completed_at": r.get("completed_at"),
            "assigned_staff_id": r.get("assigned_staff_id"),
            "assigned_staff_name": r.get("assigned_staff_name"),
            "extra_charge_ids": r.get("extra_charge_ids") or [],
            "address": r.get("address"),
            "actuals": r.get("actuals") or {},
            "draft_invoice_id": r.get("draft_invoice_id"),
            "draft_invoice_no": r.get("draft_invoice_no"),
            "field_completed_by_staff_name": r.get("field_completed_by_staff_name"),
        })
    return out


@router.get("/finance/draft-invoices")
async def list_draft_invoices(
    user: dict = Depends(require_roles(*FINANCE_OPERATORS)),
):
    """Field-staff-generated DRAFT invoices awaiting admin approval/finalisation."""
    tid = user["tenant_id"]
    rows = await db.invoices.find(
        {"tenant_id": tid, "$or": [
            {"payment_status": "draft"},
            {"status": "draft"},
        ]},
        {"_id": 0},
    ).sort("created_at", -1).to_list(500)
    from invoice_prepaid import booking_warning
    for r in rows:
        r["booking_warning"] = await booking_warning(tid, r)
    return rows


@router.get("/finance/invoices/{iid}/audit-trail")
async def invoice_audit_trail(
    iid: str,
    user: dict = Depends(require_roles(*FINANCE_OPERATORS)),
):
    """Returns the chronological audit trail for a single invoice.
    Includes:
      - creation actor (from invoice.created_by_*)
      - reject / approve / finalize entries from audit_logs
      - reject_remarks / verify_remarks stamped on the invoice itself
    """
    tid = user["tenant_id"]
    inv = await db.invoices.find_one({"id": iid, "tenant_id": tid}, {"_id": 0})
    if not inv:
        raise HTTPException(404, "Invoice not found")

    trail: list[dict] = []
    # 1. Creation
    trail.append({
        "at": inv.get("created_at"),
        "action": "invoice.create",
        "actor_name": inv.get("created_by_name") or inv.get("field_staff_name") or "System",
        "actor_role": inv.get("created_by_role") or ("field_staff" if inv.get("field_staff_id") else "office"),
        "meta": {
            "source": inv.get("source"),
            "total": inv.get("total"),
            "bags": len(inv.get("field_bag_codes") or []),
        },
    })
    # 2. Audit_logs entries for this invoice_id / invoice_no
    async for row in db.audit_logs.find(
        {"tenant_id": tid,
         "$or": [
             {"target": iid},
             {"target": inv.get("invoice_no", "")},
         ],
         "action": {"$in": [
             "finance.invoice.finalize_draft", "invoice.approve",
             "invoice.reject", "staff.pos.invoice_create",
         ]}},
        {"_id": 0},
    ).sort("at", 1):
        # Enrich with user name if possible
        actor_name = None; actor_role = None
        if row.get("user_id"):
            u = await db.users.find_one(
                {"id": row["user_id"]}, {"_id": 0, "name": 1, "email": 1, "role": 1},
            )
            actor_name = (u or {}).get("name") or (u or {}).get("email")
            actor_role = (u or {}).get("role")
            if not actor_name:
                s = await db.field_staff.find_one(
                    {"id": row["user_id"]}, {"_id": 0, "name": 1, "role": 1},
                )
                actor_name = (s or {}).get("name")
                actor_role = (s or {}).get("role") or "field_staff"
        trail.append({
            "at": row.get("at"),
            "action": row.get("action"),
            "actor_name": actor_name or "—",
            "actor_role": actor_role or "—",
            "meta": row.get("meta") or {},
        })
    # 3. Terminal state markers from the invoice document
    if inv.get("rejected_at"):
        trail.append({
            "at": inv["rejected_at"],
            "action": "invoice.reject_state",
            "actor_name": inv.get("rejected_by_name") or "—",
            "actor_role": "office",
            "meta": {"remarks": inv.get("reject_remarks"),
                       "edit_hint": inv.get("reject_edit_hint")},
        })
    if inv.get("finalized_at"):
        trail.append({
            "at": inv["finalized_at"],
            "action": "invoice.finalized_state",
            "actor_name": inv.get("finalized_by_name") or "—",
            "actor_role": "office",
            "meta": {"notes": inv.get("finalize_notes")},
        })
    if inv.get("verified_at"):
        trail.append({
            "at": inv["verified_at"],
            "action": "invoice.verified_state",
            "actor_name": inv.get("verified_by_name") or "—",
            "actor_role": inv.get("verified_by_role") or "office",
            "meta": {"remarks": inv.get("verify_remarks")},
        })
    # Sort strictly by timestamp (falls back to insertion order)
    trail.sort(key=lambda x: (x.get("at") or ""))
    return {
        "invoice_id": iid,
        "invoice_no": inv.get("invoice_no"),
        "status": inv.get("status"),
        "trail": trail,
    }



class FinalizeDraftIn(BaseModel):
    items: Optional[List[dict]] = None  # full replacement of items if provided
    extra_charge_ids: Optional[List[str]] = None
    notes: Optional[str] = None


# iter47 · Draft-invoice edit (weights, extras, notes) with full recompute.
class DraftEditIn(BaseModel):
    """Edit a draft invoice before approval. Server re-runs _calc_items so
    quota / excess / GST all update deterministically."""
    waste_lines: List[WasteItem] = Field(default_factory=list)
    product_lines: List[ProductItem] = Field(default_factory=list)
    extra_charge_ids: List[str] = Field(default_factory=list)
    distance_km: float = 0
    notes: Optional[str] = None


@router.get("/finance/draft-invoices/{iid}")
async def get_draft_invoice_for_edit(
    iid: str, user: dict = Depends(require_roles(*FINANCE_OPERATORS)),
):
    """Fetch a single draft invoice + all lookups needed by the office
    edit UI (waste-type catalogue, extra charges, current field bags,
    SR meta such as assigned staff / vehicle / date, and the customer's
    primary waste tag names)."""
    tid = user["tenant_id"]
    inv = await db.invoices.find_one({"id": iid, "tenant_id": tid}, {"_id": 0})
    if not inv:
        raise HTTPException(404, "Invoice not found")
    if inv.get("status") != "draft" and inv.get("payment_status") != "draft":
        raise HTTPException(400, "Invoice is not a draft")

    # Rebuild waste_lines from items — split into "covered" (package
    # allowance categories, editable as weight only) and "adhoc" (added
    # ad-hoc via the picker, editable as a full row).
    current_waste_lines = []
    current_adhoc_waste_lines = []
    current_product_lines = []
    for it in inv.get("items", []):
        if it.get("section_header") or it.get("package_quota_summary"):
            continue
        if it.get("waste_type_id") and it.get("qty_kg") is not None:
            row = {
                "waste_type_id": it["waste_type_id"],
                "quantity_kg": float(it.get("qty_kg") or 0),
                "transaction_type": it.get("transaction_type") or "CHARGE",
                "label": it.get("label"),
                "category": it.get("category"),
            }
            if it.get("package_covered"):
                current_waste_lines.append(row)
            else:
                current_adhoc_waste_lines.append(row)
        elif it.get("product_id"):
            current_product_lines.append({
                "product_id": it["product_id"],
                "quantity": int(it.get("qty") or 1),
                "label": it.get("label"),
            })

    # Package + waste-type roster (categories covered by the package) so
    # the UI can pre-populate the covered-weights table.
    pkg = None
    included_types: list[dict] = []
    covered_categories: list[str] = []
    if inv.get("package_id"):
        pkg = await db.packages.find_one(
            {"id": inv["package_id"], "tenant_id": tid}, {"_id": 0},
        )
        if pkg and pkg.get("items"):
            covered_categories = list({it.get("category") for it in pkg["items"]
                            if it.get("kind") == "waste" and it.get("category")})
            if covered_categories:
                async for w in db.waste_types.find(
                    {"status": {"$ne": "inactive"}, "tenant_id": tid, "category": {"$in": covered_categories}},
                    {"_id": 0, "id": 1, "category": 1, "waste_name": 1,
                     "customer_rate": 1, "transaction_type": 1},
                ):
                    included_types.append({
                        "waste_type_id": w["id"],
                        "waste_name": w.get("waste_name"),
                        "category": w.get("category"),
                        "customer_rate": float(w.get("customer_rate") or 0),
                        "transaction_type": w.get("transaction_type") or "CHARGE",
                    })

    extras = await db.extra_charges.find(
        {"tenant_id": tid, "status": {"$ne": "inactive"}}, {"_id": 0},
    ).to_list(200)

    # Full catalogues so the office UI can append ad-hoc items to the
    # draft invoice (products + any waste type NOT covered by the package
    # allowance). Only lightweight fields are projected.
    all_waste_types: list[dict] = []
    async for w in db.waste_types.find(
        {"status": {"$ne": "inactive"}, "tenant_id": tid},
        {"_id": 0, "id": 1, "category": 1, "waste_name": 1,
         "customer_rate": 1, "transaction_type": 1},
    ):
        if w.get("category") in covered_categories:
            continue  # already in included_types above
        all_waste_types.append({
            "waste_type_id": w["id"],
            "waste_name": w.get("waste_name"),
            "category": w.get("category"),
            "customer_rate": float(w.get("customer_rate") or 0),
            "transaction_type": w.get("transaction_type") or "CHARGE",
        })

    all_products: list[dict] = []
    async for p in db.products.find(
        {"tenant_id": tid, "status": {"$ne": "inactive"}},
        {"_id": 0, "id": 1, "name": 1, "price": 1, "sku": 1, "unit": 1,
         "gst_enabled": 1, "gst_percent": 1, "gst_inclusive": 1},
    ):
        all_products.append({
            "id": p["id"],
            "name": p.get("name"),
            "price": float(p.get("price") or 0),
            "sku": p.get("sku"),
            "unit": p.get("unit"),
            "gst_enabled": bool(p.get("gst_enabled")),
            "gst_percent": float(p.get("gst_percent") or 0),
            "gst_inclusive": p.get("gst_inclusive", True) is not False,
        })

    # Enrich customer with primary waste tag names (e.g. Baby Diaper,
    # Adult Diaper, Sanitary Pads) so the editor can show the tag chip
    # row without a second round-trip.
    customer_meta: dict = {}
    primary_waste_tags: list[dict] = []
    if inv.get("customer_id"):
        cust = await db.customers.find_one(
            {"id": inv["customer_id"], "tenant_id": tid},
            {"_id": 0, "id": 1, "name": 1, "phone": 1, "customer_code": 1,
             "primary_waste_types": 1, "address": 1},
        )
        if cust:
            customer_meta = {
                "id": cust.get("id"),
                "name": cust.get("name"),
                "phone": cust.get("phone"),
                "customer_code": cust.get("customer_code"),
                "address": cust.get("address"),
            }
            pw_ids = cust.get("primary_waste_types") or []
            if pw_ids:
                async for w in db.waste_types.find(
                    {"tenant_id": tid, "id": {"$in": pw_ids}},
                    {"_id": 0, "id": 1, "waste_name": 1, "category": 1},
                ):
                    primary_waste_tags.append({
                        "id": w["id"],
                        "waste_name": w.get("waste_name"),
                        "category": w.get("category"),
                    })

    # Service Request context — assigned/completed field staff, vehicle,
    # scheduled + completed dates. Falls back to invoice-level fields
    # already on the doc when no SR is linked (e.g. manual invoices).
    from invoice_prepaid import merge_booked_extras, sr_prepaid_info
    sr_meta: dict = {}
    booked_extra_ids: list = []
    prepaid_info = await sr_prepaid_info(tid, inv.get("service_request_id"))
    if inv.get("service_request_id"):
        sr = await db.service_requests.find_one(
            {"id": inv["service_request_id"], "tenant_id": tid},
            {"_id": 0, "id": 1, "request_no": 1,
             "assigned_staff_id": 1, "assigned_staff_name": 1,
             "field_completed_by_staff_id": 1,
             "field_completed_by_staff_name": 1,
             "assigned_vehicle_no": 1, "assigned_vehicle_id": 1,
             "scheduled_date": 1, "scheduled_slot": 1,
             "completed_at": 1, "created_at": 1, "extra_charge_ids": 1},
        )
        if sr:
            booked_extra_ids = sr.get("extra_charge_ids") or []
            sr_meta = {
                "request_no": sr.get("request_no"),
                "assigned_staff_name": sr.get("assigned_staff_name"),
                "field_completed_by_staff_name":
                    sr.get("field_completed_by_staff_name")
                    or sr.get("assigned_staff_name"),
                "vehicle_no": sr.get("assigned_vehicle_no"),
                "scheduled_date": sr.get("scheduled_date"),
                "scheduled_slot": sr.get("scheduled_slot"),
                "completed_at": sr.get("completed_at"),
            }
    # Invoice-level fallback (fields stamped when the field-staff app
    # finalised the visit).
    if not sr_meta.get("vehicle_no") and inv.get("field_vehicle_no"):
        sr_meta["vehicle_no"] = inv.get("field_vehicle_no")
    if not sr_meta.get("field_completed_by_staff_name") \
            and inv.get("field_completed_by_staff_name"):
        sr_meta["field_completed_by_staff_name"] = \
            inv.get("field_completed_by_staff_name")
    if not sr_meta.get("completed_at") and inv.get("service_completed_at"):
        sr_meta["completed_at"] = inv.get("service_completed_at")

    return {
        "invoice": inv,
        "customer": customer_meta,
        "primary_waste_tags": primary_waste_tags,
        "sr_meta": sr_meta,
        "current_waste_lines": current_waste_lines,
        "current_adhoc_waste_lines": current_adhoc_waste_lines,
        "current_product_lines": current_product_lines,
        "current_extra_charge_ids": merge_booked_extras(
            inv.get("extra_charge_ids"), booked_extra_ids),
        "booked_extra_charge_ids": booked_extra_ids,
        "prepaid_amount": (prepaid_info or {}).get("amount"),
        "current_distance_km": float(inv.get("distance_km") or 0),
        "package": pkg,
        "included_types": included_types,
        "extra_charges": extras,
        "all_waste_types": all_waste_types,
        "all_products": all_products,
    }



@router.post("/finance/draft-invoices/{iid}/preview")
async def preview_draft_invoice(
    iid: str, body: DraftEditIn,
    user: dict = Depends(require_roles(*FINANCE_OPERATORS)),
):
    """Dry-run the edit calc — returns the recomputed items + totals
    WITHOUT touching the invoice. Used by the office editor to show a
    live preview as the user tweaks weights / extras."""
    tid = user["tenant_id"]
    inv = await db.invoices.find_one({"id": iid, "tenant_id": tid}, {"_id": 0})
    if not inv:
        raise HTTPException(404, "Invoice not found")
    settings = await _get_settings(tid)
    calc_body = ManualInvoiceIn(
        customer_id=inv.get("customer_id"),
        package_id=inv.get("package_id"),
        waste_lines=body.waste_lines,
        product_lines=body.product_lines,
        extra_charge_ids=body.extra_charge_ids,
        distance_km=float(body.distance_km or 0),
    )
    calc = await _calc_items(tid, calc_body)
    gst_rate = float(settings["gst_rate"])
    # Iter 137 — per-line GST (see _aggregate_gst) instead of a single
    # tenant-wide rate. Package base + excess lines are taxed at their
    # own configured %/mode.
    _agg = _aggregate_gst(calc["items"], gst_rate)
    subtotal = _agg["subtotal"]
    gst_amount = _agg["gst_amount"]
    total = _agg["total"]
    return {
        "items": calc["items"],
        "subtotal": round(subtotal, 2),
        "gst_amount": gst_amount,
        "gst_added": _agg["gst_added"],
        "gst_embedded": _agg["gst_embedded"],
        "gst_breakdown": _agg["breakdown"],
        "gst_rate": gst_rate,
        "total": total,
        "delta_total": round(total - float(inv.get("total") or 0), 2),
    }



@router.get("/finance/customers/{cid}/prepaid-srs")
async def customer_prepaid_srs(cid: str, user: dict = Depends(get_current_user)):
    from invoice_prepaid import unapplied_prepaid_srs
    return {"items": await unapplied_prepaid_srs(user["tenant_id"], cid)}


class ApplyPrepaidIn(BaseModel):
    sr_id: str


@router.post("/finance/invoices/{iid}/apply-prepaid")
async def apply_prepaid_to_invoice(iid: str, body: ApplyPrepaidIn,
                                   user: dict = Depends(require_roles(ROLE_SUPERADMIN, ROLE_ADMIN, ROLE_MANAGER, "accountant"))):
    """Iter 258 · link a customer's prepaid SR to an existing unpaid invoice."""
    from invoice_prepaid import apply_prepaid, unapplied_prepaid_srs
    tid = user["tenant_id"]
    inv = await db.invoices.find_one({"id": iid, "tenant_id": tid}, {"_id": 0})
    if not inv:
        raise HTTPException(404, "Invoice not found")
    if inv.get("payment_status") in ("paid", "refunded") or inv.get("status") == "draft":
        raise HTTPException(400, "Only issued, unpaid invoices can take a prepaid amount")
    if float(inv.get("prepaid_amount") or 0) > 0:
        raise HTTPException(400, "A prepaid amount is already applied to this invoice")
    if body.sr_id not in {x["sr_id"] for x in await unapplied_prepaid_srs(tid, inv.get("customer_id") or "")}:
        raise HTTPException(400, "That prepaid SR is not available for this customer")
    await db.invoices.update_one({"id": iid}, {"$set": {"prepaid_sr_id": body.sr_id}})
    res = await apply_prepaid(tid, iid)
    await audit(tid, user["id"], "finance.invoice.apply_prepaid", inv["invoice_no"],
                meta={"sr_id": body.sr_id, "amount": (res or {}).get("prepaid_amount")})
    return await db.invoices.find_one({"id": iid}, {"_id": 0})


@router.get("/finance/sr-prepaid/{rid}")
async def get_sr_prepaid(rid: str, user: dict = Depends(get_current_user)):
    """Iter 257 · Prepaid (Pay & Book) info for an SR — shown in every invoicing UI."""
    from invoice_prepaid import sr_prepaid_info
    return {"prepaid": await sr_prepaid_info(user["tenant_id"], rid)}


@router.put("/finance/draft-invoices/{iid}")
async def edit_draft_invoice(
    iid: str, body: DraftEditIn,
    user: dict = Depends(require_roles(*FINANCE_OPERATORS)),
):
    """Rewrite a draft invoice with new weights / extras. Runs the full
    calc pipeline (same as manual creation) so quota + excess + GST all
    reflect the new inputs. Records an edit audit row."""
    tid = user["tenant_id"]
    inv = await db.invoices.find_one({"id": iid, "tenant_id": tid}, {"_id": 0})
    if not inv:
        raise HTTPException(404, "Invoice not found")
    if inv.get("status") != "draft" and inv.get("payment_status") != "draft":
        raise HTTPException(400, "Only draft invoices can be edited")

    settings = await _get_settings(tid)
    calc_body = ManualInvoiceIn(
        customer_id=inv.get("customer_id"),
        package_id=inv.get("package_id"),
        waste_lines=body.waste_lines,
        product_lines=body.product_lines,
        extra_charge_ids=body.extra_charge_ids,
        distance_km=float(body.distance_km or 0),
    )
    calc = await _calc_items(tid, calc_body)
    gst_rate = float(settings["gst_rate"])
    # Iter 137 — per-line GST aggregation. Package base + excess honour
    # their configured %/mode; other lines use the tenant default.
    _agg = _aggregate_gst(calc["items"], gst_rate)
    subtotal = _agg["subtotal"]
    gst_amount = _agg["gst_amount"]
    total = _agg["total"]

    upd = {
        "items": calc["items"],
        "subtotal": round(subtotal, 2),
        "gst_amount": gst_amount,
        "gst_added": _agg["gst_added"],
        "gst_embedded": _agg["gst_embedded"],
        "gst_breakdown": _agg["breakdown"],
        "total": total,
        "extra_charge_ids": body.extra_charge_ids,
        "distance_km": float(body.distance_km or 0),
        "field_notes": body.notes if body.notes is not None else inv.get("field_notes"),
        "edited_at": now_iso(),
        "edited_by": user["id"],
        "edited_by_name": user.get("name") or user.get("email"),
    }
    # Snapshot the ORIGINAL items on the first edit so the PDF can diff
    # weights and paint changed rows green. Subsequent edits keep the same
    # baseline so the "green" always compares against what the field staff
    # originally submitted, not the previous office edit.
    if not inv.get("pre_edit_items"):
        upd["pre_edit_items"] = inv.get("items") or []
        upd["pre_edit_total"] = float(inv.get("total") or 0)
    await db.invoices.update_one({"id": iid, "tenant_id": tid}, {"$set": upd})
    await audit(
        tid, user["id"], "finance.invoice.edit_draft", target=iid,
        meta={"new_total": total, "waste_lines_count": len(body.waste_lines),
                "extras_count": len(body.extra_charge_ids)},
    )
    updated = await db.invoices.find_one({"id": iid, "tenant_id": tid}, {"_id": 0})
    return updated



@router.post("/finance/draft-invoices/{iid}/finalize")
async def finalize_draft_invoice(
    iid: str,
    body: FinalizeDraftIn,
    request: Request,
    user: dict = Depends(require_roles(*FINANCE_OPERATORS)),
):
    """Approve/finalize a field-draft invoice — flips status to 'unpaid' and
    stamps the public ebill URL. Optional admin overrides."""
    tid = user["tenant_id"]
    inv = await db.invoices.find_one({"id": iid, "tenant_id": tid}, {"_id": 0})
    if not inv:
        raise HTTPException(404, "Invoice not found")
    if inv.get("payment_status") not in ("draft", None) and inv.get("status") != "draft":
        raise HTTPException(400, f"Invoice is not in draft state (currently {inv.get('payment_status')})")
    base = await _public_base_url_for_tenant(request, tid)
    # Iter 199 — invoices auto-generated from a paid-upfront SR (Pay &
    # Book) should carry `payment_status=paid` when finalised, so the
    # office doesn't have to click "record payment" for a bill the
    # customer already settled.
    prepaid = bool(inv.get("prepaid"))
    upd = {
        "payment_status": "unpaid",
        # Iter 136 fix — canonical terminal status is "issued" (matches
        # the manual approve path). "active" was inherited from older
        # POS code and caused list filters to treat finalised drafts as
        # a separate bucket.
        "status": "issued",
        "ebill_url": _build_ebill_url(base, inv["invoice_no"]),
        "ebill_base_url": base,
        "finalized_by": user["id"],
        "finalized_by_name": user.get("name") or user.get("email"),
        "finalized_at": now_iso(),
        # Iter 48 — alias so the PDF's audit block can read a single set
        # of "verified" fields regardless of which endpoint approved.
        "verified_by_id": user["id"],
        "verified_by_name": user.get("name") or user.get("email"),
        "verified_by_role": user.get("role"),
        "verified_at": now_iso(),
    }
    if body.items is not None:
        upd["items"] = body.items
        # Recompute via the shared per-line aggregator so package + excess
        # GST use their configured rates.
        gst_rate = float(inv.get("gst_rate") or 0)
        _agg = _aggregate_gst(body.items, gst_rate)
        upd["subtotal"] = _agg["subtotal"]
        upd["gst_amount"] = _agg["gst_amount"]
        upd["gst_added"] = _agg["gst_added"]
        upd["gst_embedded"] = _agg["gst_embedded"]
        upd["gst_breakdown"] = _agg["breakdown"]
        upd["total"] = _agg["total"]
    if body.notes is not None:
        upd["finalize_notes"] = body.notes
    await db.invoices.update_one({"id": iid, "tenant_id": tid}, {"$set": upd})
    # Iter 257 · prepaid only covers what was actually paid; balance stays due
    from invoice_prepaid import apply_prepaid
    if prepaid or inv.get("service_request_id"):
        await apply_prepaid(tid, iid)
    # Back-link on the SR
    if inv.get("service_request_id"):
        await db.service_requests.update_one(
            {"id": inv["service_request_id"], "tenant_id": tid},
            {"$set": {
                "invoice_id": inv["id"],
                "invoice_no": inv["invoice_no"],
                "invoiced_at": now_iso(),
                "invoiced_by": user["id"],
                "invoiced_by_name": user.get("name") or user.get("email"),
            }},
        )
    await audit(tid, user["id"], "finance.invoice.finalize_draft",
                inv["invoice_no"], meta={"total": upd.get("total", inv.get("total"))})
    out = await db.invoices.find_one({"id": iid, "tenant_id": tid}, {"_id": 0})
    # Auto-email the finalized invoice (best-effort)
    try:
        await _auto_email_invoice(out, request, user)
    except Exception:  # noqa: BLE001
        pass
    return out


@router.post("/finance/invoices/from-request/{rid}")
async def create_invoice_from_request(
    rid: str,
    request: Request,
    user: dict = Depends(require_roles(*FINANCE_OPERATORS)),
):
    """Auto-prefill + create an invoice from a COMPLETED service request.

    Pulls package + extra charges + (if present) actual collected weights from
    the request, runs them through `_calc_items`, then writes the invoice and
    back-links it on the SR (so it disappears from "Invoice Pending")."""
    tid = user["tenant_id"]
    sr = await db.service_requests.find_one(
        {"id": rid, "tenant_id": tid}, {"_id": 0},
    )
    if not sr:
        raise HTTPException(404, "Service request not found")
    if sr.get("status") != "COMPLETED":
        raise HTTPException(400, f"Request must be COMPLETED (currently {sr.get('status')})")
    if sr.get("invoice_id"):
        raise HTTPException(409, "Invoice already generated for this request")
    # Iter 136 fix — idempotency for the draft-edit flow. Second click
    # on the same SR pencil should re-open the existing draft instead of
    # spawning a duplicate.
    if sr.get("draft_invoice_id"):
        existing = await db.invoices.find_one(
            {"id": sr["draft_invoice_id"], "tenant_id": tid,
              "status": "draft"}, {"_id": 0},
        )
        if existing:
            existing["_reused_existing_draft"] = True
            return existing

    # Build a ManualInvoiceIn-shaped body from the SR
    actuals = sr.get("actuals") or {}
    waste_lines = []
    for line in (actuals.get("waste_lines") or []):
        if line.get("waste_type_id") and line.get("quantity_kg") is not None:
            waste_lines.append({
                "waste_type_id": line["waste_type_id"],
                "quantity_kg": float(line.get("quantity_kg") or 0),
            })
    body = ManualInvoiceIn(
        customer_id=sr.get("customer_id"),
        package_id=sr.get("package_id"),
        waste_lines=waste_lines,
        product_lines=[],
        extra_charge_ids=sr.get("extra_charge_ids") or [],
        distance_km=float(actuals.get("distance_km") or 0),
    )
    invoice = await create_manual_invoice(body, request, user)  # reuse existing logic
    # Iter 136 fix — create_manual_invoice produces an issued/unpaid
    # invoice; the "edit pending" flow expects a DRAFT that the
    # DraftInvoiceEditor can load and finalise. Flip it to draft
    # in-place so both /finance/draft-invoices lists include it and
    # PUT /finance/draft-invoices/{id} passes its guard.
    await db.invoices.update_one(
        {"id": invoice["id"], "tenant_id": tid},
        {"$set": {"status": "draft", "payment_status": "draft"}},
    )
    invoice["status"] = "draft"
    invoice["payment_status"] = "draft"
    # Stamp source linkage on the invoice + back-link on the request
    # Iter 199 — if the customer paid upfront (Pay & Book flow), stamp
    # the invoice as paid immediately so the draft finalise step retains
    # payment status when marking it issued.
    paid_upfront = bool(sr.get("paid_upfront"))
    linkage_upd = {
        "service_request_id": sr["id"],
        "service_request_no": sr.get("request_no"),
        "service_completed_at": sr.get("completed_at"),
        "service_assigned_staff_name": sr.get("assigned_staff_name"),
        "auto_from_request": True,
        "prepaid": paid_upfront,
        "prepaid_source": "pay_and_book" if paid_upfront else None,
    }
    await db.invoices.update_one(
        {"id": invoice["id"], "tenant_id": tid},
        {"$set": linkage_upd},
    )
    await db.service_requests.update_one(
        {"id": sr["id"], "tenant_id": tid},
        {"$set": {
            # Iter 136 — mark the SR with a draft_invoice_id so the
            # pending list can filter it out, but keep invoice_id NULL
            # until the draft is finalised. This lets the office user
            # abandon the draft without leaving the SR "invoiced".
            "draft_invoice_id": invoice["id"],
            "draft_invoice_no": invoice["invoice_no"],
            "draft_invoiced_at": now_iso(),
            "draft_invoiced_by": user["id"],
            "draft_invoiced_by_name": user.get("name") or user.get("email"),
        }},
    )
    await audit(tid, user["id"], "finance.invoice.from_request", invoice["invoice_no"],
                meta={"request_no": sr.get("request_no"),
                       "customer_id": sr.get("customer_id"),
                       "total": invoice["total"]})
    # Iter 199 — re-read the invoice so the response reflects the
    # prepaid / service_request_id linkage $set above; otherwise the
    # HTTP response omits those fields even though they are persisted.
    fresh = await db.invoices.find_one(
        {"id": invoice["id"], "tenant_id": tid}, {"_id": 0},
    )
    return fresh or invoice
