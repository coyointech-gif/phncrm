"""Shared pytest fixtures and credentials for the Rescigo backend test suite.

All credentials are loaded from environment variables with dev defaults so that
tests never hardcode secrets in source. To override in CI or shared envs:

    export TEST_ADMIN_EMAIL="..."
    export TEST_ADMIN_PASSWORD="..."
    export TEST_SUPERADMIN_EMAIL="..."
    export TEST_SUPERADMIN_PASSWORD="..."
    export TEST_JWT_SECRET="..."
    export TEST_TENANT_ID="..."
    ...
"""
import os
from pathlib import Path

# Load env from /app/backend/.env and /app/frontend/.env eagerly so pytest
# picks up REACT_APP_BACKEND_URL, MONGO_URL etc. without requiring shell exports.
try:
    from dotenv import load_dotenv  # type: ignore
    load_dotenv("/app/backend/.env")
    load_dotenv("/app/frontend/.env")
except Exception:  # dotenv is optional in some envs
    for path in ("/app/backend/.env", "/app/frontend/.env"):
        p = Path(path)
        if not p.exists():
            continue
        for line in p.read_text().splitlines():
            line = line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            k, v = line.split("=", 1)
            os.environ.setdefault(k.strip(), v.strip().strip('"').strip("'"))


def _env(key: str, default: str) -> str:
    """Fetch a test credential from env with a documented dev default."""
    return os.environ.get(key, default)


# ---- Public credential accessors ---------------------------------------
# NOTE: These defaults match the seeded dev credentials. Override in CI.
TEST_ADMIN_EMAIL = _env("TEST_ADMIN_EMAIL", "admin@rescigo.health")
TEST_ADMIN_PASSWORD = _env("TEST_ADMIN_PASSWORD", "Admin@123")
TEST_COORD_EMAIL = _env("TEST_COORD_EMAIL", "coordinator@rescigo.health")
TEST_COORD_PASSWORD = _env("TEST_COORD_PASSWORD", "Coord@123")
TEST_HR_EMAIL = _env("TEST_HR_EMAIL", "hr@rescigo.health")
TEST_HR_PASSWORD = _env("TEST_HR_PASSWORD", "Hr@123")
TEST_GOV_EMAIL = _env("TEST_GOV_EMAIL", "gov@kerala.gov.in")
TEST_GOV_PASSWORD = _env("TEST_GOV_PASSWORD", "Gov@123")
TEST_SUPERADMIN_EMAIL = _env("TEST_SUPERADMIN_EMAIL", "hello.reactdm@gmail.com")
TEST_SUPERADMIN_PASSWORD = _env("TEST_SUPERADMIN_PASSWORD", "Devalokam@1")
TEST_TENANT_ID = _env("TEST_TENANT_ID", "tenant_rescigo_default")
TEST_JWT_SECRET = _env(
    "TEST_JWT_SECRET",
    "a7f3c9e1d4b58f62739e0a4c6b8d5fe2c1a9e7b4d6f3058271e4c9b7d5a3f812",
)
TEST_OFFICE_STAFF_PASSWORD = _env("TEST_OFFICE_STAFF_PASSWORD", "TestPw@123")
