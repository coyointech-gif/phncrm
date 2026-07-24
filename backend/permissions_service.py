"""Effective-permission resolution for a logged-in user.

Given `user.role` and `user.tenant_id`, return the flat list of
permission wildcards / keys that apply to them right now.

Resolution order:
  1. If role is a built-in role (present in `PERMISSION_MATRIX`) →
     look for a tenant-scoped override in `builtin_role_overrides`.
     If present, use that.  Otherwise fall back to the shipped defaults.
  2. Else, look for a custom-role definition in `custom_roles`
     collection matching `tenant_id + key = user.role`.
  3. Else, empty list.

`superadmin` always resolves to ["*"] regardless of override state so we
can never brick the system by editing/deleting its permissions.
"""
from __future__ import annotations

from typing import Iterable, List

from core import db
from office_staff_routes import PERMISSION_MATRIX


async def effective_permissions(user: dict) -> List[str]:
    role = (user or {}).get("role") or ""
    tid = (user or {}).get("tenant_id") or ""
    if role == "superadmin":
        return ["*"]
    if role in PERMISSION_MATRIX:
        override = await db.builtin_role_overrides.find_one(
            {"tenant_id": tid, "role": role}, {"_id": 0, "permissions": 1},
        )
        if override and isinstance(override.get("permissions"), list):
            return list(override["permissions"])
        return list(PERMISSION_MATRIX[role])
    # Custom role
    custom = await db.custom_roles.find_one(
        {"tenant_id": tid, "key": role, "is_active": {"$ne": False}},
        {"_id": 0, "permissions": 1},
    )
    if custom and isinstance(custom.get("permissions"), list):
        return list(custom["permissions"])
    return []


def has_permission(perms: Iterable[str], key: str) -> bool:
    """`key` can be either a module scope (e.g. "master") or a fully-qualified
    permission (e.g. "master.view").  A user is deemed to have access when:
      * they hold "*"
      * they hold "<key>.*" (or the exact key if fully qualified)
      * they hold any permission that starts with "<key>."
        (i.e. any child capability under that module)
    """
    perms = list(perms or [])
    if "*" in perms:
        return True
    if key in perms:
        return True
    scope = key.split(".", 1)[0]
    if f"{scope}.*" in perms:
        return True
    prefix = f"{scope}."
    return any(p == scope or p.startswith(prefix) for p in perms)
