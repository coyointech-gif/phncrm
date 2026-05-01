"""Auth endpoints: login, logout, me, refresh, register."""
from fastapi import APIRouter, Request, Response, HTTPException, Depends
from pydantic import BaseModel, EmailStr
from datetime import datetime, timezone, timedelta
from core import (
    db, hash_password, verify_password, create_access_token, create_refresh_token,
    decode_token, set_auth_cookies, clear_auth_cookies, get_current_user,
    audit, new_id, now_iso, ROLE_ADMIN, ALL_ROLES,
)

router = APIRouter(prefix="/auth", tags=["auth"])


class LoginIn(BaseModel):
    email: EmailStr
    password: str


class RegisterIn(BaseModel):
    email: EmailStr
    password: str
    name: str
    role: str = ROLE_ADMIN
    # Government jurisdiction (only relevant when role=govt)
    gov_state_id: str | None = None
    gov_district_id: str | None = None
    gov_lsgd_id: str | None = None
    gov_department: str | None = None
    phone: str | None = None


def _sanitize_user(user: dict) -> dict:
    user = {k: v for k, v in user.items() if k not in ("_id", "password_hash")}
    return user


async def _brute_force_guard(identifier: str):
    now = datetime.now(timezone.utc)
    doc = await db.login_attempts.find_one({"identifier": identifier})
    if doc:
        locked_until = doc.get("locked_until")
        if locked_until:
            locked_dt = datetime.fromisoformat(locked_until)
            if locked_dt > now:
                raise HTTPException(status_code=429, detail="Too many attempts. Try later.")


async def _record_failed(identifier: str):
    now = datetime.now(timezone.utc)
    doc = await db.login_attempts.find_one({"identifier": identifier})
    attempts = (doc.get("attempts", 0) if doc else 0) + 1
    update = {"identifier": identifier, "attempts": attempts, "last_attempt": now.isoformat()}
    if attempts >= 5:
        update["locked_until"] = (now + timedelta(minutes=15)).isoformat()
    await db.login_attempts.update_one({"identifier": identifier}, {"$set": update}, upsert=True)


async def _clear_attempts(identifier: str):
    await db.login_attempts.delete_one({"identifier": identifier})


def _client_ip(request: Request) -> str:
    """Extract real client IP behind reverse proxy / k8s ingress."""
    xff = request.headers.get("x-forwarded-for", "")
    if xff:
        return xff.split(",")[0].strip()
    xri = request.headers.get("x-real-ip", "")
    if xri:
        return xri.strip()
    return request.client.host if request.client else "?"


@router.post("/login")
async def login(body: LoginIn, request: Request, response: Response):
    email = body.email.lower().strip()
    ip = _client_ip(request)
    identifier = f"{ip}:{email}"
    await _brute_force_guard(identifier)
    user = await db.users.find_one({"email": email})
    if not user or not verify_password(body.password, user.get("password_hash", "")):
        await _record_failed(identifier)
        raise HTTPException(status_code=401, detail="Invalid credentials")
    await _clear_attempts(identifier)
    access = create_access_token(user["id"], user["email"], user["role"], user["tenant_id"])
    refresh = create_refresh_token(user["id"], user["tenant_id"])
    set_auth_cookies(response, access, refresh)
    await audit(user["tenant_id"], user["id"], "auth.login", user["email"], ip=ip)
    return {"user": _sanitize_user(user), "access_token": access}


@router.post("/logout")
async def logout(response: Response, user: dict = Depends(get_current_user), request: Request = None):
    clear_auth_cookies(response)
    ip = _client_ip(request) if request else "?"
    await audit(user["tenant_id"], user["id"], "auth.logout", user["email"], ip=ip)
    return {"success": True}


@router.get("/me")
async def me(user: dict = Depends(get_current_user)):
    return user


@router.post("/refresh")
async def refresh_token(request: Request, response: Response):
    token = request.cookies.get("refresh_token")
    if not token:
        raise HTTPException(status_code=401, detail="No refresh token")
    try:
        payload = decode_token(token)
        if payload.get("type") != "refresh":
            raise HTTPException(status_code=401, detail="Invalid token type")
        user = await db.users.find_one({"id": payload["sub"]}, {"_id": 0})
        if not user:
            raise HTTPException(status_code=401, detail="User not found")
        access = create_access_token(user["id"], user["email"], user["role"], user["tenant_id"])
        refresh = create_refresh_token(user["id"], user["tenant_id"])
        set_auth_cookies(response, access, refresh)
        return {"success": True}
    except Exception:
        raise HTTPException(status_code=401, detail="Invalid refresh token")


@router.post("/register")
async def register(body: RegisterIn, request: Request, response: Response,
                   actor: dict = Depends(get_current_user)):
    """Only admins can register new users within their tenant."""
    if actor["role"] not in ("superadmin", "admin"):
        raise HTTPException(status_code=403, detail="Only admin can register users")
    if body.role not in ALL_ROLES:
        raise HTTPException(status_code=400, detail="Invalid role")
    email = body.email.lower().strip()
    if await db.users.find_one({"email": email}):
        raise HTTPException(status_code=400, detail="Email already registered")
    user = {
        "id": new_id(),
        "tenant_id": actor["tenant_id"],
        "email": email,
        "password_hash": hash_password(body.password),
        "name": body.name,
        "role": body.role,
        "gov_state_id": body.gov_state_id,
        "gov_district_id": body.gov_district_id,
        "gov_lsgd_id": body.gov_lsgd_id,
        "gov_department": body.gov_department,
        "phone": body.phone,
        "created_at": now_iso(),
    }
    await db.users.insert_one(user)
    ip = request.client.host if request.client else "?"
    await audit(actor["tenant_id"], actor["id"], "auth.register_user", email, ip=ip)

    # Best-effort welcome email with login credentials.
    # Never fail user creation if email infra is down.
    try:
        from email_service import send_email, render_login_credentials_html
        proto = request.headers.get("x-forwarded-proto") or request.url.scheme or "https"
        host = (request.headers.get("x-forwarded-host")
                or request.headers.get("host")
                or request.url.netloc)
        login_path = "/gov/login" if body.role == "govt" else "/adentry"
        login_url = f"{proto}://{host}{login_path}"
        # Tenant-aware override
        b = await db.branding.find_one(
            {"tenant_id": actor["tenant_id"]},
            {"_id": 0, "public_app_url": 1},
        )
        if b and (b.get("public_app_url") or "").strip():
            login_url = f"{b['public_app_url'].rstrip('/')}{login_path}"
        html = render_login_credentials_html(
            name=body.name, email=email, password=body.password,
            login_url=login_url, role=body.role,
        )
        await send_email(
            to=email,
            subject=f"Your Rescigo Health account is ready ({body.role})",
            html=html,
            template_kind="login_credentials",
            tenant_id=actor["tenant_id"],
            related_id=user["id"], related_kind="user",
            actor=actor["id"], actor_name=actor.get("name") or actor["email"],
            tags=[{"name": "kind", "value": "welcome"},
                  {"name": "role", "value": body.role}],
        )
    except Exception:  # noqa: BLE001
        # email failures are logged inside send_email; never block registration
        pass

    return _sanitize_user(user)


@router.get("/users")
async def list_users(user: dict = Depends(get_current_user)):
    users = await db.users.find(
        {"tenant_id": user["tenant_id"]},
        {"_id": 0, "password_hash": 0},
    ).to_list(1000)
    return users
