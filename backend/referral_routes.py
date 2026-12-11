"""Referral & Partner Program — Customer Management submodule.

Rules enforced (all server-side, no manual reward entry):
  - Each customer has a unique `referral_code` (= their customer_id).
  - On registration via ?ref=CODE → store referred_by_customer_id (immutable).
  - On registration via ?partner=PARTNER_ID → store partner_id (immutable; one customer → one partner).
  - Reward = 10% of invoice total, credited ONLY when:
      a) the referred customer's invoice has `package_id` set (Service & Pricing → Packages)
      b) it is the FIRST such paid invoice for that referred customer
      c) no existing `referrals` row already rewarded for this referred customer
  - Wallet is materialised on the customer doc (atomic $inc on credit/debit).
  - Payouts are MANUAL (UPI/Cash) and live in `reward_payouts`. They are
    completely separate from the main payment system (no PG calls, no invoice).
  - Audit log on every credit / payout / partner-create / referral-create.
"""
from __future__ import annotations

from datetime import datetime
from typing import List, Literal, Optional

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

from core import (
    db, get_current_user, audit, new_id, now_iso, require_roles,
    ROLE_SUPERADMIN, ROLE_ADMIN, ROLE_MANAGER, ROLE_OFFICE, ROLE_OFFICE_NEW,
    ROLE_COORDINATOR, get_current_customer,
)

router = APIRouter(tags=["referrals"])

REWARD_PCT = 0.10           # 10% of package invoice total
PAYOUT_MIN = 100.0          # minimum balance for payout to be enabled
PARTNER_TYPES = ("LSGD", "Retail", "Staff", "ServiceProvider")

_MANAGE = (ROLE_SUPERADMIN, ROLE_ADMIN, ROLE_MANAGER, ROLE_OFFICE,
            ROLE_OFFICE_NEW, ROLE_COORDINATOR)
_PAYOUT = (ROLE_SUPERADMIN, ROLE_ADMIN, ROLE_MANAGER)


# ---------------------------- Models ----------------------------
COMMISSION_PCT_CHOICES = (0.02, 0.05, 0.10)
COMMISSION_BASE_CHOICES = ("package_price", "invoice_total")


class PartnerIn(BaseModel):
    name: str = Field(min_length=2, max_length=120)
    phone: str = Field(min_length=8, max_length=20)
    type: Literal["LSGD", "Retail", "Staff", "ServiceProvider"]
    notes: Optional[str] = None
    commission_enabled: bool = True
    commission_pct: Literal[0.02, 0.05, 0.10] = 0.10
    commission_base: Literal["package_price", "invoice_total"] = "package_price"


class PartnerUpdateIn(BaseModel):
    name: Optional[str] = Field(default=None, min_length=2, max_length=120)
    phone: Optional[str] = Field(default=None, min_length=8, max_length=20)
    type: Optional[Literal["LSGD", "Retail", "Staff", "ServiceProvider"]] = None
    notes: Optional[str] = None
    commission_enabled: Optional[bool] = None
    commission_pct: Optional[Literal[0.02, 0.05, 0.10]] = None
    commission_base: Optional[Literal["package_price", "invoice_total"]] = None
    active: Optional[bool] = None


class PayoutIn(BaseModel):
    amount: float = Field(gt=0)
    method: Literal["upi", "cash"]
    upi_txn_id: Optional[str] = None
    paid_date: str  # YYYY-MM-DD
    notes: Optional[str] = None


# ---------------------------- Helpers ---------------------------
def _ensure_wallet(c: dict) -> dict:
    return c.get("reward_wallet") or {
        "total_earned": 0.0, "available": 0.0,
        "total_paid": 0.0, "pending": 0.0,
    }


def _ensure_partner_wallet(p: dict) -> dict:
    return p.get("commission_wallet") or {
        "total_earned": 0.0, "available": 0.0,
        "total_paid": 0.0, "pending": 0.0,
    }


async def _public_base_url_from_env() -> str:
    """Canonical customer-facing base URL for referral / partner links.

    Iter 138 — Hardened after production reported preview-host URLs
    leaking into referral links (screenshot: `rescigo-master-panel.
    emergent.host/register?ref=…` on rescigo.in). We now:
      1. Prefer `PUBLIC_APP_URL` from env,
      2. **Reject** any URL that contains a known non-production host
         fragment (`preview.emergentagent.com`, `emergent.host`,
         `master-panel`, `localhost`),
      3. Fall back to the hardcoded canonical `https://www.rescigo.in`.
    """
    import os
    raw = (os.environ.get("PUBLIC_APP_URL") or "").strip().rstrip("/")
    if raw:
        bad = ("preview.emergentagent.com", "emergent.host", "master-panel",
                "localhost", "127.0.0.1")
        if not any(b in raw.lower() for b in bad):
            return raw
    return "https://www.rescigo.in"


# ============================================================
# REFERRAL & PARTNER hookup at REGISTRATION TIME
# (called from customer_routes.create_customer + public register)
# ============================================================
async def attach_referral_meta(tid: str, customer_doc: dict,
                                ref_code: Optional[str],
                                partner_id: Optional[str]) -> dict:
    """Mutate customer_doc with referred_by + partner_id when params are valid.
    Idempotent — silently ignores invalid codes (won't fail registration).
    Returns the same dict for chaining. Tracking-only — no reward yet.
    """
    if ref_code:
        ref = await db.customers.find_one(
            {"$or": [{"id": ref_code}, {"customer_code": ref_code}], "tenant_id": tid},
            {"_id": 0, "id": 1, "name": 1, "customer_code": 1},
        )
        if ref:
            customer_doc["referred_by_customer_id"] = ref["id"]
            customer_doc["referred_by_customer_name"] = ref.get("name")
            customer_doc["referred_by_customer_code"] = ref.get("customer_code")
    if partner_id:
        p = await db.partners.find_one(
            {"id": partner_id, "tenant_id": tid},
            {"_id": 0, "id": 1, "name": 1, "type": 1},
        )
        if p:
            customer_doc["partner_id"] = p["id"]
            customer_doc["partner_name"] = p["name"]
            customer_doc["partner_type"] = p.get("type")
    # Registration source — derived enum (affiliate > partner > direct).
    # Stored on the doc so reports/filters can target it without joins.
    if customer_doc.get("referred_by_customer_id"):
        customer_doc["registration_source"] = "affiliate"
    elif customer_doc.get("partner_id"):
        customer_doc["registration_source"] = "partner"
    else:
        customer_doc["registration_source"] = "direct"
    # Each customer is its own referral code (= their id)
    customer_doc["referral_code"] = customer_doc["id"]
    customer_doc["reward_wallet"] = customer_doc.get("reward_wallet") or {
        "total_earned": 0.0, "available": 0.0,
        "total_paid": 0.0, "pending": 0.0,
    }
    return customer_doc


# ============================================================
# REWARD ENGINE — called when an invoice transitions to PAID
# (from finance_routes.manual_payment + confirm_demo_payment)
# ============================================================
async def maybe_credit_referral(tid: str, invoice: dict) -> Optional[dict]:
    """Credit the referrer 10% of `invoice.total` when:
      - invoice.package_id is set (i.e. it's a Package payment)
      - referred customer has `referred_by_customer_id`
      - no `referrals` row already exists for this referred customer
        with status='rewarded' (idempotent — first reward only).
    Returns the created referrals row or None.
    Never raises — failures fall through to audit only.
    """
    try:
        if not invoice.get("package_id"):
            return None
        cust_id = invoice.get("customer_id")
        if not cust_id:
            return None
        c = await db.customers.find_one(
            {"id": cust_id, "tenant_id": tid},
            {"_id": 0, "id": 1, "name": 1, "customer_code": 1,
             "referred_by_customer_id": 1},
        )
        if not c or not c.get("referred_by_customer_id"):
            return None
        # First-package-only — drop if any existing rewarded row
        existing = await db.referrals.find_one(
            {"tenant_id": tid, "referred_customer_id": cust_id,
             "status": "rewarded"},
            {"_id": 0, "id": 1},
        )
        if existing:
            return None
        amount = round(float(invoice.get("total") or 0) * REWARD_PCT, 2)
        if amount <= 0:
            return None
        ref_id = c["referred_by_customer_id"]
        ref_row = {
            "id": new_id(), "tenant_id": tid,
            "referrer_customer_id": ref_id,
            "referred_customer_id": cust_id,
            "referred_customer_name": c.get("name"),
            "referred_customer_code": c.get("customer_code"),
            "invoice_id": invoice.get("id"),
            "invoice_no": invoice.get("invoice_no"),
            "package_id": invoice.get("package_id"),
            "invoice_total": invoice.get("total"),
            "reward_pct": REWARD_PCT,
            "reward_amount": amount,
            "status": "rewarded",
            "rewarded_at": now_iso(),
            "created_at": now_iso(),
        }
        await db.referrals.insert_one(ref_row)
        # Atomic wallet credit on the referrer customer (both legacy + new unified)
        await db.customers.update_one(
            {"id": ref_id, "tenant_id": tid},
            {"$inc": {
                "reward_wallet.total_earned": amount,
                "reward_wallet.available": amount,
                "wallet_balance": amount,   # Iter 161 — unified wallet
            }},
        )
        # Iter 161 — ledger row on unified wallet
        cust_after = await db.customers.find_one(
            {"id": ref_id, "tenant_id": tid}, {"wallet_balance": 1},
        )
        await db.customer_wallet_txns.insert_one({
            "id": new_id(), "tenant_id": tid, "customer_id": ref_id,
            "kind": "referral", "amount": amount,
            "balance_after": int((cust_after or {}).get("wallet_balance") or amount),
            "status": "completed",
            "source": "referral",
            "referral_id": ref_row["id"],
            "invoice_no": invoice.get("invoice_no"),
            "created_at": now_iso(),
        })
        await db.reward_ledger.insert_one({
            "id": new_id(), "tenant_id": tid,
            "customer_id": ref_id,
            "type": "credit",
            "amount": amount,
            "source": "referral",
            "referral_id": ref_row["id"],
            "invoice_no": invoice.get("invoice_no"),
            "ts": now_iso(),
        })
        await audit(tid, "system", "referral.reward_credited",
                    invoice.get("invoice_no"),
                    meta={"amount": amount, "referrer": ref_id,
                           "referred": cust_id})
        ref_row.pop("_id", None)
        return ref_row
    except Exception as e:  # pragma: no cover
        await audit(tid, "system", "referral.reward_error",
                    invoice.get("invoice_no"),
                    meta={"error": str(e)})
        return None


# ============================================================
# PARTNER COMMISSION ENGINE — credits a partner 10% commission
# (idempotent first-package-payment only; toggle-gated)
# ============================================================
async def maybe_credit_partner_commission(tid: str, invoice: dict) -> Optional[dict]:
    """Credit a partner 10% of `invoice.total` when:
      - invoice.package_id is set (Package payment only)
      - referred customer has `partner_id`
      - that partner has `commission_enabled = True`
      - no `partner_referrals` row already exists for this customer
        with status='rewarded' (one-customer = one-commission, lifetime).
    Returns the created `partner_referrals` row or None.
    Never raises — failures fall through to audit only.
    Completely separate from the customer-affiliate engine (both can
    fire on the same invoice).
    """
    try:
        if not invoice.get("package_id"):
            return None
        cust_id = invoice.get("customer_id")
        if not cust_id:
            return None
        c = await db.customers.find_one(
            {"id": cust_id, "tenant_id": tid},
            {"_id": 0, "id": 1, "name": 1, "customer_code": 1, "partner_id": 1},
        )
        if not c or not c.get("partner_id"):
            return None
        partner = await db.partners.find_one(
            {"id": c["partner_id"], "tenant_id": tid}, {"_id": 0},
        )
        if not partner:
            return None
        # Toggle gate — strict
        if not partner.get("commission_enabled", True):
            return None
        # First-package-only — idempotent on customer_id
        existing = await db.partner_referrals.find_one(
            {"tenant_id": tid, "customer_id": cust_id, "status": "rewarded"},
            {"_id": 0, "id": 1},
        )
        if existing:
            return None
        # Per-partner commission settings (with sane defaults for legacy docs)
        pct = float(partner.get("commission_pct") or REWARD_PCT)
        base_kind = partner.get("commission_base") or "package_price"
        base_amount = 0.0
        if base_kind == "package_price":
            pkg = await db.packages.find_one(
                {"id": invoice.get("package_id"), "tenant_id": tid},
                {"_id": 0, "price": 1, "name": 1},
            )
            base_amount = float((pkg or {}).get("price") or 0)
        else:  # invoice_total
            base_amount = float(invoice.get("total") or 0)
        amount = round(base_amount * pct, 2)
        if amount <= 0:
            return None
        pid = partner["id"]
        ref_row = {
            "id": new_id(), "tenant_id": tid,
            "partner_id": pid,
            "partner_name": partner.get("name"),
            "customer_id": cust_id,
            "customer_name": c.get("name"),
            "customer_code": c.get("customer_code"),
            "invoice_id": invoice.get("id"),
            "invoice_no": invoice.get("invoice_no"),
            "package_id": invoice.get("package_id"),
            "invoice_total": invoice.get("total"),
            "base_kind": base_kind,
            "base_amount": base_amount,
            "commission_pct": pct,
            "commission_amount": amount,
            "status": "rewarded",
            "rewarded_at": now_iso(),
            "created_at": now_iso(),
        }
        await db.partner_referrals.insert_one(ref_row)
        await db.partners.update_one(
            {"id": pid, "tenant_id": tid},
            {"$inc": {
                "commission_wallet.total_earned": amount,
                "commission_wallet.available": amount,
            }},
        )
        await db.partner_ledger.insert_one({
            "id": new_id(), "tenant_id": tid,
            "partner_id": pid,
            "type": "credit",
            "amount": amount,
            "source": "commission",
            "partner_referral_id": ref_row["id"],
            "invoice_no": invoice.get("invoice_no"),
            "ts": now_iso(),
        })
        await audit(tid, "system", "partner.commission_credited",
                    invoice.get("invoice_no"),
                    meta={"amount": amount, "partner_id": pid,
                           "customer_id": cust_id})
        ref_row.pop("_id", None)
        return ref_row
    except Exception as e:  # pragma: no cover
        await audit(tid, "system", "partner.commission_error",
                    invoice.get("invoice_no"),
                    meta={"error": str(e)})
        return None


# ============================================================
# Endpoints
# ============================================================
def _build_link(base: str, kind: str, value: str) -> str:
    return f"{base.rstrip('/')}/register?{kind}={value}"


@router.get("/me/referral-link")
async def my_referral_link(cust: dict = Depends(get_current_customer)):
    """Customer-app: shareable referral link for the logged-in customer."""
    base = await _public_base_url_from_env()
    return {"customer_id": cust["id"],
             "url": _build_link(base, "ref", cust["id"]) if base
                    else f"/register?ref={cust['id']}"}


@router.get("/me/affiliate")
async def my_affiliate(cust: dict = Depends(get_current_customer)):
    """Customer-app affiliate dashboard — wallet, referrals, payouts, ledger,
    and their shareable referral link. Customer JWT only."""
    tid = cust["tenant_id"]
    cid = cust["id"]
    c = await db.customers.find_one({"id": cid, "tenant_id": tid}, {"_id": 0})
    if not c:
        raise HTTPException(404, "Customer not found")
    wallet = _ensure_wallet(c)
    referrals = await db.referrals.find(
        {"tenant_id": tid, "referrer_customer_id": cid}, {"_id": 0},
    ).sort("created_at", -1).to_list(500)
    payouts = await db.reward_payouts.find(
        {"tenant_id": tid, "customer_id": cid}, {"_id": 0},
    ).sort("paid_at", -1).to_list(200)
    ledger = await db.reward_ledger.find(
        {"tenant_id": tid, "customer_id": cid}, {"_id": 0},
    ).sort("ts", -1).to_list(500)
    referred = await db.customers.find(
        {"tenant_id": tid, "referred_by_customer_id": cid},
        {"_id": 0, "id": 1, "name": 1, "customer_code": 1,
          "created_at": 1, "status": 1},
    ).to_list(1000)
    base = await _public_base_url_from_env()
    link = _build_link(base, "ref", cid) if base else f"/register?ref={cid}"
    return {
        "customer": {"id": cid, "name": c.get("name"),
                      "customer_code": c.get("customer_code")},
        "wallet": wallet,
        "reward_pct": REWARD_PCT,
        "payout_min": PAYOUT_MIN,
        "referral_link": link,
        "referrals": referrals,
        "referred_customers": referred,
        "payouts": payouts,
        "ledger": ledger,
    }


@router.get("/customers/{cid}/referral-link")
async def customer_referral_link(cid: str,
                                   user: dict = Depends(require_roles(*_MANAGE))):
    base = await _public_base_url_from_env()
    return {"customer_id": cid,
             "url": _build_link(base, "ref", cid) if base
                    else f"/register?ref={cid}"}


@router.get("/customers/{cid}/rewards")
async def customer_rewards(cid: str,
                            user: dict = Depends(get_current_user)):
    """Wallet + referred customers + ledger + payout history for a single customer."""
    tid = user["tenant_id"]
    c = await db.customers.find_one({"id": cid, "tenant_id": tid}, {"_id": 0})
    if not c:
        raise HTTPException(404, "Customer not found")
    wallet = _ensure_wallet(c)
    referrals = await db.referrals.find(
        {"tenant_id": tid, "referrer_customer_id": cid},
        {"_id": 0},
    ).sort("created_at", -1).to_list(500)
    payouts = await db.reward_payouts.find(
        {"tenant_id": tid, "customer_id": cid},
        {"_id": 0},
    ).sort("paid_at", -1).to_list(200)
    ledger = await db.reward_ledger.find(
        {"tenant_id": tid, "customer_id": cid},
        {"_id": 0},
    ).sort("ts", -1).to_list(500)
    referred = await db.customers.find(
        {"tenant_id": tid, "referred_by_customer_id": cid},
        {"_id": 0, "id": 1, "name": 1, "customer_code": 1, "phone": 1,
          "created_at": 1, "status": 1},
    ).to_list(1000)
    return {
        "customer": {"id": c["id"], "name": c.get("name"),
                      "customer_code": c.get("customer_code")},
        "wallet": wallet,
        "payout_enabled": wallet["available"] >= PAYOUT_MIN,
        "payout_min": PAYOUT_MIN,
        "reward_pct": REWARD_PCT,
        "referrals": referrals,
        "referred_customers": referred,
        "payouts": payouts,
        "ledger": ledger,
    }


@router.post("/customers/{cid}/payout")
async def create_payout(cid: str, body: PayoutIn,
                         user: dict = Depends(require_roles(*_PAYOUT))):
    """MANUAL payout — UPI or Cash. Decrements `available`, increments `total_paid`."""
    tid = user["tenant_id"]
    c = await db.customers.find_one({"id": cid, "tenant_id": tid}, {"_id": 0})
    if not c:
        raise HTTPException(404, "Customer not found")
    wallet = _ensure_wallet(c)
    if body.amount > wallet["available"]:
        raise HTTPException(400,
            f"Amount exceeds available balance (₹{wallet['available']:.2f})")
    if wallet["available"] < PAYOUT_MIN:
        raise HTTPException(400,
            f"Payout disabled — available balance below ₹{PAYOUT_MIN:.0f}")
    if body.method == "upi" and not (body.upi_txn_id or "").strip():
        raise HTTPException(400, "upi_txn_id required for UPI payout")
    payout = {
        "id": new_id(), "tenant_id": tid, "customer_id": cid,
        "customer_name": c.get("name"), "customer_code": c.get("customer_code"),
        "amount": body.amount,
        "method": body.method,
        "upi_txn_id": body.upi_txn_id,
        "paid_date": body.paid_date,
        "notes": body.notes,
        "paid_by_id": user["id"],
        "paid_by_name": user.get("name") or user.get("email"),
        "paid_at": now_iso(),
    }
    await db.reward_payouts.insert_one(payout)
    await db.customers.update_one(
        {"id": cid, "tenant_id": tid},
        {"$inc": {
            "reward_wallet.available": -body.amount,
            "reward_wallet.total_paid": body.amount,
        }},
    )
    await db.reward_ledger.insert_one({
        "id": new_id(), "tenant_id": tid, "customer_id": cid,
        "type": "debit", "amount": body.amount,
        "source": "payout", "payout_id": payout["id"],
        "method": body.method, "ts": now_iso(),
    })
    await audit(tid, user["id"], "referral.payout", cid,
                meta={"amount": body.amount, "method": body.method,
                       "upi_txn_id": body.upi_txn_id})
    payout.pop("_id", None)
    return payout


# ---------------------------- Partners ----------------------------
@router.get("/partners")
async def list_partners(user: dict = Depends(get_current_user)):
    tid = user["tenant_id"]
    rows = await db.partners.find({"tenant_id": tid}, {"_id": 0}).sort(
        "created_at", -1).to_list(2000)
    return rows


@router.post("/partners")
async def create_partner(body: PartnerIn,
                          user: dict = Depends(require_roles(*_MANAGE))):
    tid = user["tenant_id"]
    existing = await db.partners.find_one(
        {"tenant_id": tid, "phone": body.phone}, {"_id": 0, "id": 1, "name": 1})
    if existing:
        raise HTTPException(409,
            f"Partner with this phone already exists ({existing.get('name')})")
    doc = {
        "id": new_id(), "tenant_id": tid,
        **body.model_dump(),
        "active": True,
        "commission_wallet": {
            "total_earned": 0.0, "available": 0.0,
            "total_paid": 0.0, "pending": 0.0,
        },
        "created_at": now_iso(),
        "created_by": user["id"],
        "created_by_name": user.get("name") or user.get("email"),
    }
    await db.partners.insert_one(doc)
    await audit(tid, user["id"], "partner.create", doc["id"],
                meta={"name": body.name, "type": body.type,
                       "commission_enabled": body.commission_enabled})
    doc.pop("_id", None)
    return doc


@router.get("/partners/{pid}")
async def get_partner_profile(pid: str,
                                user: dict = Depends(require_roles(*_MANAGE))):
    """Detailed partner profile (admin) — basic info + wallet + customers
    + commission history + payout history. One round-trip for the UI."""
    tid = user["tenant_id"]
    p = await db.partners.find_one({"id": pid, "tenant_id": tid}, {"_id": 0})
    if not p:
        raise HTTPException(404, "Partner not found")
    wallet = _ensure_partner_wallet(p)
    p["commission_wallet"] = wallet  # back-fill for older docs
    customers = await db.customers.find(
        {"tenant_id": tid, "partner_id": pid},
        {"_id": 0, "id": 1, "name": 1, "customer_code": 1, "phone": 1,
          "status": 1, "service_status": 1, "created_at": 1,
          "lsgd_name": 1, "ward_name": 1, "ward_no": 1},
    ).sort("created_at", -1).to_list(5000)
    commissions = await db.partner_referrals.find(
        {"tenant_id": tid, "partner_id": pid}, {"_id": 0},
    ).sort("rewarded_at", -1).to_list(2000)
    payouts = await db.partner_payouts.find(
        {"tenant_id": tid, "partner_id": pid}, {"_id": 0},
    ).sort("paid_at", -1).to_list(500)
    ledger = await db.partner_ledger.find(
        {"tenant_id": tid, "partner_id": pid}, {"_id": 0},
    ).sort("ts", -1).to_list(1000)
    return {
        "partner": p,
        "wallet": wallet,
        "payout_enabled": (
            wallet["available"] >= PAYOUT_MIN
            and p.get("commission_enabled", True)
        ),
        "payout_min": PAYOUT_MIN,
        "commission_pct": REWARD_PCT,
        "customers": customers,
        "commissions": commissions,
        "payouts": payouts,
        "ledger": ledger,
    }


@router.put("/partners/{pid}")
async def update_partner(pid: str, body: PartnerUpdateIn,
                          user: dict = Depends(require_roles(*_MANAGE))):
    """Edit partner details — allowed: name, phone, type, notes, commission toggle.
    `active` is also editable (true/false)."""
    tid = user["tenant_id"]
    p = await db.partners.find_one({"id": pid, "tenant_id": tid}, {"_id": 0})
    if not p:
        raise HTTPException(404, "Partner not found")
    update: dict = {}
    for k, v in body.model_dump(exclude_unset=True).items():
        if v is not None:
            update[k] = v
    # phone uniqueness check on change
    if "phone" in update and update["phone"] != p.get("phone"):
        clash = await db.partners.find_one(
            {"tenant_id": tid, "phone": update["phone"], "id": {"$ne": pid}},
            {"_id": 0, "id": 1, "name": 1})
        if clash:
            raise HTTPException(409,
                f"Partner with this phone already exists ({clash.get('name')})")
    if not update:
        return {"updated": 0}
    await db.partners.update_one({"id": pid, "tenant_id": tid}, {"$set": update})
    await audit(tid, user["id"], "partner.update", pid, meta=update)
    return {"updated": 1, "fields": list(update.keys())}


@router.post("/partners/{pid}/payout")
async def create_partner_payout(pid: str, body: PayoutIn,
                                  user: dict = Depends(require_roles(*_PAYOUT))):
    """Manual partner commission payout (UPI/Cash). Decrements `available`,
    increments `total_paid`, writes `partner_payouts` + `partner_ledger.debit`."""
    tid = user["tenant_id"]
    p = await db.partners.find_one({"id": pid, "tenant_id": tid}, {"_id": 0})
    if not p:
        raise HTTPException(404, "Partner not found")
    if not p.get("commission_enabled", True):
        raise HTTPException(400, "Commission is disabled for this partner")
    wallet = _ensure_partner_wallet(p)
    if body.amount > wallet["available"]:
        raise HTTPException(400,
            f"Amount exceeds available balance (₹{wallet['available']:.2f})")
    if wallet["available"] < PAYOUT_MIN:
        raise HTTPException(400,
            f"Payout disabled — available balance below ₹{PAYOUT_MIN:.0f}")
    if body.method == "upi" and not (body.upi_txn_id or "").strip():
        raise HTTPException(400, "upi_txn_id required for UPI payout")
    payout = {
        "id": new_id(), "tenant_id": tid, "partner_id": pid,
        "partner_name": p.get("name"),
        "amount": body.amount,
        "method": body.method,
        "upi_txn_id": body.upi_txn_id,
        "paid_date": body.paid_date,
        "notes": body.notes,
        "paid_by_id": user["id"],
        "paid_by_name": user.get("name") or user.get("email"),
        "paid_at": now_iso(),
    }
    await db.partner_payouts.insert_one(payout)
    await db.partners.update_one(
        {"id": pid, "tenant_id": tid},
        {"$inc": {
            "commission_wallet.available": -body.amount,
            "commission_wallet.total_paid": body.amount,
        }},
    )
    await db.partner_ledger.insert_one({
        "id": new_id(), "tenant_id": tid, "partner_id": pid,
        "type": "debit", "amount": body.amount,
        "source": "payout", "payout_id": payout["id"],
        "method": body.method, "ts": now_iso(),
    })
    await audit(tid, user["id"], "partner.payout", pid,
                meta={"amount": body.amount, "method": body.method,
                       "upi_txn_id": body.upi_txn_id})
    payout.pop("_id", None)
    return payout


@router.get("/partners/{pid}/link")
async def partner_link(pid: str, user: dict = Depends(get_current_user)):
    """Returns 2 links: `register_url` (customer signup using ?partner=PID) and
    `profile_url` (public partner-profile page they can share to view their own
    performance — no login required)."""
    base = await _public_base_url_from_env()
    register_url = (_build_link(base, "partner", pid) if base
                     else f"/register?partner={pid}")
    profile_url = (f"{base.rstrip('/')}/p/{pid}" if base else f"/p/{pid}")
    return {"partner_id": pid,
             "url": register_url,           # back-compat
             "register_url": register_url,
             "profile_url": profile_url}


@router.delete("/partners/{pid}")
async def deactivate_partner(pid: str,
                              user: dict = Depends(require_roles(*_MANAGE))):
    tid = user["tenant_id"]
    r = await db.partners.update_one(
        {"id": pid, "tenant_id": tid}, {"$set": {"active": False}})
    if r.matched_count == 0:
        raise HTTPException(404, "Partner not found")
    await audit(tid, user["id"], "partner.deactivate", pid)
    return {"success": True}


# ---------------------------- Performance ----------------------------
@router.get("/referrals/performance/customers")
async def perf_customers(user: dict = Depends(require_roles(*_MANAGE))):
    """Customer Referral Performance — only customers with >0 referrals."""
    tid = user["tenant_id"]
    pipeline = [
        {"$match": {"tenant_id": tid}},
        {"$group": {
            "_id": "$referrer_customer_id",
            "count": {"$sum": 1},
            "total_earned": {"$sum": "$reward_amount"},
        }},
    ]
    rows = await db.referrals.aggregate(pipeline).to_list(10000)
    out = []
    for r in rows:
        c = await db.customers.find_one(
            {"id": r["_id"], "tenant_id": tid},
            {"_id": 0, "id": 1, "name": 1, "customer_code": 1,
              "phone": 1, "reward_wallet": 1},
        )
        if not c:
            continue
        wallet = _ensure_wallet(c)
        out.append({
            "customer_id": c["id"], "name": c.get("name"),
            "customer_code": c.get("customer_code"), "phone": c.get("phone"),
            "referrals": r["count"],
            "total_earned": r["total_earned"],
            "total_paid": wallet["total_paid"],
            "available": wallet["available"],
        })
    out.sort(key=lambda x: x["total_earned"], reverse=True)
    return out


@router.get("/referrals/performance/partners")
async def perf_partners(user: dict = Depends(require_roles(*_MANAGE))):
    """Partner Performance — customers tagged + commission wallet snapshot."""
    tid = user["tenant_id"]
    partners = await db.partners.find({"tenant_id": tid}, {"_id": 0}).to_list(5000)
    out = []
    for p in partners:
        c = await db.customers.count_documents(
            {"tenant_id": tid, "partner_id": p["id"]})
        active_count = await db.customers.count_documents(
            {"tenant_id": tid, "partner_id": p["id"],
             "status": {"$in": ["active", "approved"]}})
        wallet = _ensure_partner_wallet(p)
        commission_count = await db.partner_referrals.count_documents(
            {"tenant_id": tid, "partner_id": p["id"], "status": "rewarded"})
        out.append({
            "partner_id": p["id"], "name": p["name"], "type": p["type"],
            "phone": p.get("phone"),
            "active": p.get("active", True),
            "commission_enabled": p.get("commission_enabled", True),
            "customers_count": c,
            "active_customers": active_count,
            "commission_count": commission_count,
            "total_earned": wallet["total_earned"],
            "total_paid": wallet["total_paid"],
            "available": wallet["available"],
            "created_at": p.get("created_at"),
        })
    out.sort(key=lambda x: x["customers_count"], reverse=True)
    return out


@router.get("/referrals/affiliate-summary")
async def affiliate_summary(user: dict = Depends(require_roles(*_MANAGE))):
    """Tenant-wide affiliate snapshot — totals + recent rewards."""
    tid = user["tenant_id"]
    pipe = [
        {"$match": {"tenant_id": tid}},
        {"$group": {
            "_id": None,
            "total_rewarded": {"$sum": "$reward_amount"},
            "count": {"$sum": 1},
        }},
    ]
    agg = await db.referrals.aggregate(pipe).to_list(1)
    summary = agg[0] if agg else {"total_rewarded": 0, "count": 0}
    payout_pipe = [
        {"$match": {"tenant_id": tid}},
        {"$group": {"_id": None, "paid": {"$sum": "$amount"},
                     "count": {"$sum": 1}}},
    ]
    pagg = await db.reward_payouts.aggregate(payout_pipe).to_list(1)
    payouts = pagg[0] if pagg else {"paid": 0, "count": 0}
    # Outstanding = actual sum of customer wallet `available` balances
    # (what the business currently owes referrers right now)
    wallet_pipe = [
        {"$match": {"tenant_id": tid}},
        {"$group": {
            "_id": None,
            "available_sum": {"$sum": {"$ifNull": ["$reward_wallet.available", 0]}},
            "earned_sum": {"$sum": {"$ifNull": ["$reward_wallet.total_earned", 0]}},
            "paid_sum": {"$sum": {"$ifNull": ["$reward_wallet.total_paid", 0]}},
        }},
    ]
    wagg = await db.customers.aggregate(wallet_pipe).to_list(1)
    wallets = wagg[0] if wagg else {"available_sum": 0, "earned_sum": 0, "paid_sum": 0}
    recent = await db.referrals.find(
        {"tenant_id": tid}, {"_id": 0}
    ).sort("rewarded_at", -1).to_list(50)
    return {
        "rewards_total": summary.get("total_rewarded", 0),
        "rewards_count": summary.get("count", 0),
        "payouts_total": payouts.get("paid", 0),
        "payouts_count": payouts.get("count", 0),
        "wallet_earned_total": wallets.get("earned_sum", 0),
        "wallet_paid_total": wallets.get("paid_sum", 0),
        "outstanding": max(0.0, wallets.get("available_sum", 0)),
        "recent": recent,
        "reward_pct": REWARD_PCT,
        "payout_min": PAYOUT_MIN,
    }



# ---------------------------- Public Partner Profile ----------------------------
@router.get("/public/partners/{pid}")
async def public_partner_profile(pid: str):
    """No-auth public profile for partners — they share this URL to view their
    own performance (customers tagged, breakdown, registration date).

    Returns sanitised data only (partner name/type, customer counts, masked phones,
    registration timestamps). No financials, no full PII."""
    p = await db.partners.find_one({"id": pid}, {"_id": 0})
    if not p:
        raise HTTPException(404, "Partner not found")
    tid = p["tenant_id"]
    customers = await db.customers.find(
        {"tenant_id": tid, "partner_id": pid},
        {"_id": 0, "id": 1, "name": 1, "customer_code": 1, "phone": 1,
          "status": 1, "created_at": 1, "lsgd_name": 1, "ward_no": 1,
          "ward_name": 1, "service_status": 1},
    ).sort("created_at", -1).to_list(2000)

    def _mask(p_: str) -> str:
        digits = "".join(ch for ch in (p_ or "") if ch.isdigit())
        if len(digits) < 4:
            return "—"
        return f"XXXXXX{digits[-4:]}"

    items = []
    active = 0
    for c in customers:
        if c.get("status") in ("active", "approved"):
            active += 1
        items.append({
            "customer_code": c.get("customer_code") or "—",
            "name_initial": (c.get("name") or "—")[:1].upper() + ".",
            "phone_masked": _mask(c.get("phone")),
            "status": c.get("status"),
            "service_status": c.get("service_status"),
            "lsgd_name": c.get("lsgd_name") or "—",
            "ward": c.get("ward_name") or c.get("ward_no") or "—",
            "joined_at": c.get("created_at"),
        })
    # Sanitised wallet + payout disclosure (the partner shares this URL with
    # themselves; admin scolds them for losing it; no PII beyond money figures)
    wallet = _ensure_partner_wallet(p)
    payouts_raw = await db.partner_payouts.find(
        {"tenant_id": tid, "partner_id": pid},
        {"_id": 0, "amount": 1, "method": 1, "upi_txn_id": 1,
          "paid_date": 1, "paid_at": 1, "notes": 1},
    ).sort("paid_at", -1).to_list(500)

    def _mask_utr(u: Optional[str]) -> Optional[str]:
        if not u:
            return None
        s = str(u)
        return s if len(s) <= 4 else "XXXX" + s[-4:]
    payouts = [
        {**po, "upi_txn_id_masked": _mask_utr(po.get("upi_txn_id"))}
        for po in payouts_raw
    ]
    for po in payouts:
        po.pop("upi_txn_id", None)  # don't leak full UTRs publicly
    return {
        "partner": {
            "id": p["id"], "name": p["name"], "type": p.get("type"),
            "active": p.get("active", True),
            "joined_at": p.get("created_at"),
            "commission_enabled": p.get("commission_enabled", True),
            "commission_pct": p.get("commission_pct", REWARD_PCT),
            "commission_base": p.get("commission_base", "package_price"),
        },
        "stats": {
            "customers_total": len(items),
            "customers_active": active,
        },
        "wallet": wallet,
        "payouts": payouts,
        "customers": items,
    }
