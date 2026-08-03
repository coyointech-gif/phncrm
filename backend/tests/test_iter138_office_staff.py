"""Iter 138 — Office staff list expansion + hard-delete + diagnostic lookup.

These tests exercise the module-level helpers so they don't require a
FastAPI + auth stack; end-to-end coverage is deferred to the testing
agent.
"""
import sys
import os
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from office_staff_routes import ALLOWED_OFFICE_ROLES, EXTRA_ASSIGNABLE_BUILTIN_ROLES


def test_role_allow_list_covers_common_office_roles():
    """The role allow-list used to build the tabs/filters must include
    every canonical office role. Regression guard so we don't drop one."""
    combined = set(ALLOWED_OFFICE_ROLES) | set(EXTRA_ASSIGNABLE_BUILTIN_ROLES)
    for expected in ("office", "office_staff", "manager", "hr", "admin", "service_coordinator"):
        assert expected in combined, f"missing role {expected!r} from office allow-list"


def test_role_allow_list_excludes_sensitive_roles():
    """Hidden roles that should never appear in the office staff list."""
    combined = set(ALLOWED_OFFICE_ROLES) | set(EXTRA_ASSIGNABLE_BUILTIN_ROLES)
    for hidden in ("customer", "field_staff", "public", "superadmin"):
        assert hidden not in combined, f"role {hidden!r} leaked into office allow-list"
