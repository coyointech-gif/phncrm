"""Core utilities: JWT, password hashing, DB client, audit logging, RBAC."""
import os
import uuid
import bcrypt
import jwt
from datetime import datetime, timezone, timedelta
from typing import Optional
from fastapi import Request, HTTPException, Depends
from motor.motor_asyncio import AsyncIOMotorClient

# ---------- Database ----------
mongo_url = os.environ["MONGO_URL"]
# Iter 182 · Production RCA (2026-08-31) — default motor pool of 5 was
# exhausted by the un-debounced Assignments typeahead (1 req/keystroke)
# + background pollers, parking every read for the 10 s pool wait then
# tripping the 20 s axios timeout. Raise to 100 to give room for
# realistic concurrency on the assignments/customers hot paths.
_client = AsyncIOMotorClient(
    mongo_url,
    maxPoolSize=100,
    minPoolSize=5,
    waitQueueTimeoutMS=8000,
    serverSelectionTimeoutMS=8000,
)
db = _client[os.environ["DB_NAME"]]


def get_db():
    return db


# ---------- Constants ----------
JWT_ALGORITHM = "HS256"
ACCESS_TOKEN_MINUTES = 60 * 12  # 12h for operational use
REFRESH_TOKEN_DAYS = 7

ROLE_SUPERADMIN = "superadmin"
ROLE_ADMIN = "admin"
ROLE_MANAGER = "manager"
ROLE_COORDINATOR = "service_coordinator"
ROLE_OFFICE = "office_staff"
ROLE_OFFICE_NEW = "office"
ROLE_HR = "hr"
ROLE_GOVT = "govt"
ROLE_ONBOARDING_MGR = "onboarding_manager"
ROLE_COMPLIANCE = "compliance_officer"
ALL_ROLES = [ROLE_SUPERADMIN, ROLE_ADMIN, ROLE_MANAGER, ROLE_COORDINATOR,
             ROLE_OFFICE, ROLE_OFFICE_NEW, ROLE_HR, ROLE_GOVT,
             ROLE_ONBOARDING_MGR, ROLE_COMPLIANCE]
# Roles that punch-in time on the admin panel
DUTY_TRACKED_ROLES = [ROLE_OFFICE, ROLE_OFFICE_NEW, ROLE_MANAGER, ROLE_HR]


def now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def new_id() -> str:
    return str(uuid.uuid4())


# ---------- Password ----------
def hash_password(password: str) -> str:
    return bcrypt.hashpw(password.encode("utf-8"), bcrypt.gensalt()).decode("utf-8")


def verify_password(plain: str, hashed: str) -> bool:
    try:
        return bcrypt.checkpw(plain.encode("utf-8"), hashed.encode("utf-8"))
    except Exception:
        return False


# ---------- JWT ----------
def _secret() -> str:
    return os.environ["JWT_SECRET"]


def create_access_token(user_id: str, email: str, role: str, tenant_id: str) -> str:
    payload = {
        "sub": user_id,
        "email": email,
        "role": role,
        "tenant_id": tenant_id,
        "type": "access",
        "exp": datetime.now(timezone.utc) + timedelta(minutes=ACCESS_TOKEN_MINUTES),
    }
    return jwt.encode(payload, _secret(), algorithm=JWT_ALGORITHM)


CUSTOMER_TOKEN_DAYS = 30


def create_customer_token(customer_id: str, phone: str, tenant_id: str) -> str:
    payload = {
        "sub": customer_id,
        "phone": phone,
        "tenant_id": tenant_id,
        "type": "customer",
        "exp": datetime.now(timezone.utc) + timedelta(days=CUSTOMER_TOKEN_DAYS),
    }
    return jwt.encode(payload, _secret(), algorithm=JWT_ALGORITHM)


STAFF_TOKEN_DAYS = 30


def create_staff_token(staff_id: str, phone: str, tenant_id: str, device_id: str = "") -> str:
    payload = {
        "sub": staff_id,
        "phone": phone,
        "tenant_id": tenant_id,
        "device_id": device_id,
        "type": "staff",
        "exp": datetime.now(timezone.utc) + timedelta(days=STAFF_TOKEN_DAYS),
    }
    return jwt.encode(payload, _secret(), algorithm=JWT_ALGORITHM)


_CUSTOMER_OK = ("approved", "active", "pending", "pending_verification", "rejected", "health_only")


def account_disabled(kind: str, doc: dict) -> bool:
    """True when a soft-deleted / deactivated account must lose access."""
    if doc.get("deleted_at"):
        return True
    st = doc.get("status")
    if kind == "customer":
        return st is not None and st not in _CUSTOMER_OK
    return st in ("inactive", "deleted", "suspended", "terminated")


async def get_current_staff(request: Request) -> dict:
    auth_header = request.headers.get("Authorization", "")
    token = auth_header[7:] if auth_header.startswith("Bearer ") else None
    if not token:
        raise HTTPException(status_code=401, detail="Not authenticated")
    try:
        payload = decode_token(token)
        if payload.get("type") != "staff":
            raise HTTPException(status_code=401, detail="Invalid token type")
        staff = await db.field_staff.find_one({"id": payload["sub"]}, {"_id": 0})
        if not staff:
            raise HTTPException(status_code=401, detail="Staff not found")
        if account_disabled("staff", staff):
            raise HTTPException(status_code=401, detail="Account disabled")
        return staff
    except jwt.ExpiredSignatureError:
        raise HTTPException(status_code=401, detail="Token expired")
    except jwt.InvalidTokenError:
        raise HTTPException(status_code=401, detail="Invalid token")


async def get_current_customer(request: Request) -> dict:
    auth_header = request.headers.get("Authorization", "")
    token = auth_header[7:] if auth_header.startswith("Bearer ") else None
    if not token:
        raise HTTPException(status_code=401, detail="Not authenticated")
    try:
        payload = decode_token(token)
        if payload.get("type") != "customer":
            raise HTTPException(status_code=401, detail="Invalid token type")
        cust = await db.customers.find_one({"id": payload["sub"]}, {"_id": 0})
        if not cust:
            raise HTTPException(status_code=401, detail="Customer not found")
        if account_disabled("customer", cust):
            raise HTTPException(status_code=401, detail="Account disabled")
        return cust
    except jwt.ExpiredSignatureError:
        raise HTTPException(status_code=401, detail="Token expired")
    except jwt.InvalidTokenError:
        raise HTTPException(status_code=401, detail="Invalid token")


def create_refresh_token(user_id: str, tenant_id: str) -> str:
    payload = {
        "sub": user_id,
        "tenant_id": tenant_id,
        "type": "refresh",
        "exp": datetime.now(timezone.utc) + timedelta(days=REFRESH_TOKEN_DAYS),
    }
    return jwt.encode(payload, _secret(), algorithm=JWT_ALGORITHM)


def decode_token(token: str) -> dict:
    return jwt.decode(token, _secret(), algorithms=[JWT_ALGORITHM])


def set_auth_cookies(response, access: str, refresh: str):
    response.set_cookie("access_token", access, httponly=True, secure=True,
                        samesite="lax", max_age=ACCESS_TOKEN_MINUTES * 60, path="/")
    response.set_cookie("refresh_token", refresh, httponly=True, secure=True,
                        samesite="lax", max_age=REFRESH_TOKEN_DAYS * 86400, path="/")


def clear_auth_cookies(response):
    response.delete_cookie("access_token", path="/")
    response.delete_cookie("refresh_token", path="/")


# ---------- Auth Dependencies ----------
async def get_current_user(request: Request) -> dict:
    token = request.cookies.get("access_token")
    if not token:
        auth_header = request.headers.get("Authorization", "")
        if auth_header.startswith("Bearer "):
            token = auth_header[7:]
    if not token:
        raise HTTPException(status_code=401, detail="Not authenticated")
    try:
        payload = decode_token(token)
        if payload.get("type") != "access":
            raise HTTPException(status_code=401, detail="Invalid token type")
        user = await db.users.find_one({"id": payload["sub"]}, {"_id": 0, "password_hash": 0})
        if not user:
            raise HTTPException(status_code=401, detail="User not found")
        if account_disabled("user", user):
            raise HTTPException(status_code=401, detail="Account disabled")
        return user
    except jwt.ExpiredSignatureError:
        raise HTTPException(status_code=401, detail="Token expired")
    except jwt.InvalidTokenError:
        raise HTTPException(status_code=401, detail="Invalid token")


def require_roles(*allowed_roles: str):
    async def _checker(user: dict = Depends(get_current_user)) -> dict:
        if user.get("role") not in allowed_roles:
            raise HTTPException(status_code=403, detail="Insufficient role")
        return user
    return _checker


async def get_tenant_id(user: dict = Depends(get_current_user)) -> str:
    tid = user.get("tenant_id")
    if not tid:
        raise HTTPException(status_code=403, detail="Tenant missing")
    return tid


# ---------- Audit Log ----------
async def audit(tenant_id: str, user_id: str, action: str, target: str = "",
                meta: Optional[dict] = None, ip: str = ""):
    doc = {
        "id": new_id(),
        "tenant_id": tenant_id,
        "user_id": user_id,
        "action": action,
        "target": target,
        "meta": meta or {},
        "ip": ip,
        "timestamp": now_iso(),
    }
    await db.audit_logs.insert_one(doc)


def csv_safe_row(row):
    """Neutralise spreadsheet formulas in user-supplied CSV cells (CWE-1236)."""
    return [("'" + v) if isinstance(v, str) and v[:1] in ("=", "+", "-", "@", "\t", "\r") else v for v in row]


class SafeCsvWriter:
    def __init__(self, f):
        import csv as _csv
        self._w = _csv.writer(f)

    def writerow(self, row):
        self._w.writerow(csv_safe_row(row))

    def writerows(self, rows):
        for r in rows:
            self.writerow(r)
