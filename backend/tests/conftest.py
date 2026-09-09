"""Shared pytest fixtures and credentials for the Rescigo backend test suite.

**No real secrets live in source.** Test credentials are loaded from (in order):
  1) `/app/backend/tests/.env.test`  (git-ignored, developer-provided)
  2) shell environment variables
  3) safe `CHANGE_ME_*` fallbacks — tests using these will 401 in CI and
     surface a clear signal that the runner forgot to inject creds.

Source of truth for the actual values is `/app/memory/test_credentials.md`.
"""
import os
from pathlib import Path

# Load env layers eagerly so pytest picks up REACT_APP_BACKEND_URL, MONGO_URL etc.
_ENV_FILES = [
    "/app/backend/tests/.env.test",  # test-only overrides (git-ignored)
    "/app/backend/.env",
    "/app/frontend/.env",
]
try:
    from dotenv import load_dotenv  # type: ignore
    for _p in _ENV_FILES:
        load_dotenv(_p, override=False)
except Exception:  # dotenv optional
    for _p in _ENV_FILES:
        path = Path(_p)
        if not path.exists():
            continue
        for line in path.read_text().splitlines():
            line = line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            k, v = line.split("=", 1)
            os.environ.setdefault(k.strip(), v.strip().strip('"').strip("'"))


def _env(key: str, fallback: str) -> str:
    return os.environ.get(key, fallback)


# ---- Public credential accessors ---------------------------------------
# NOTE: fallbacks are intentionally invalid so a CI run that forgets to inject
# the .env.test file fails loudly (401) rather than silently using real creds.
TEST_ADMIN_EMAIL = _env("TEST_ADMIN_EMAIL", "CHANGE_ME_ADMIN@example.invalid")
TEST_ADMIN_PASSWORD = _env("TEST_ADMIN_PASSWORD", "CHANGE_ME_ADMIN_PW")
TEST_COORD_EMAIL = _env("TEST_COORD_EMAIL", "CHANGE_ME_COORD@example.invalid")
TEST_COORD_PASSWORD = _env("TEST_COORD_PASSWORD", "CHANGE_ME_COORD_PW")
TEST_HR_EMAIL = _env("TEST_HR_EMAIL", "CHANGE_ME_HR@example.invalid")
TEST_HR_PASSWORD = _env("TEST_HR_PASSWORD", "CHANGE_ME_HR_PW")
TEST_GOV_EMAIL = _env("TEST_GOV_EMAIL", "CHANGE_ME_GOV@example.invalid")
TEST_GOV_PASSWORD = _env("TEST_GOV_PASSWORD", "CHANGE_ME_GOV_PW")
TEST_SUPERADMIN_EMAIL = _env("TEST_SUPERADMIN_EMAIL", "CHANGE_ME_SUPER@example.invalid")
TEST_SUPERADMIN_PASSWORD = _env("TEST_SUPERADMIN_PASSWORD", "CHANGE_ME_SUPER_PW")
TEST_TENANT_ID = _env("TEST_TENANT_ID", "tenant_rescigo_default")
TEST_JWT_SECRET = _env("TEST_JWT_SECRET", "CHANGE_ME_JWT_SECRET")
TEST_OFFICE_STAFF_PASSWORD = _env("TEST_OFFICE_STAFF_PASSWORD", "CHANGE_ME_OFFICE_PW")


# ---- Auto-reset ambulance fleet between iter222/iter223 tests ---------
# Some tests dispatch ambulances and don't clean up; the `nearest`
# endpoint only returns idle/returning vehicles. Reset before each test
# so the dispatch pool is always full.
import pytest as _pytest   # noqa: E402


@_pytest.fixture(autouse=True)
def _reset_ambulance_fleet():
    try:
        from pymongo import MongoClient
        c = MongoClient(os.environ.get("MONGO_URL") or "mongodb://localhost:27017")
        db = c[os.environ.get("DB_NAME") or "test_database"]
        db.ambulances.update_many({}, {"$set": {"status": "idle",
                                                   "active_mission_id": None}})
    except Exception:
        pass
    yield
