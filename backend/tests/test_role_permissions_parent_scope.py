"""Focused permission parent-scope tests for staff-management RBAC fixes."""
from __future__ import annotations

import os
import sys
from pathlib import Path


for env_path in ("/app/backend/.env", "/app/frontend/.env"):
    p = Path(env_path)
    if p.exists():
        for line in p.read_text().splitlines():
            if "=" in line and not line.strip().startswith("#"):
                k, v = line.split("=", 1)
                os.environ.setdefault(k.strip(), v.strip().strip('"').strip("'"))

sys.path.insert(0, "/app/backend")

from permissions_service import has_permission  # noqa: E402


def test_child_scope_does_not_grant_sibling_email_log():
    perms = ["finance.invoices.*"]
    assert has_permission(perms, "finance") is True
    assert has_permission(perms, "finance.invoices") is True
    assert has_permission(perms, "finance.invoices.view") is True
    assert has_permission(perms, "finance.emails") is False
    assert has_permission(perms, "finance.emails.view") is False


def test_parent_wildcard_grants_nested_email_log():
    perms = ["finance.*"]
    assert has_permission(perms, "finance") is True
    assert has_permission(perms, "finance.emails") is True
    assert has_permission(perms, "finance.emails.view") is True


def test_submodule_wildcard_grants_capability_only_under_that_submodule():
    perms = ["finance.emails.*"]
    assert has_permission(perms, "finance") is True
    assert has_permission(perms, "finance.emails") is True
    assert has_permission(perms, "finance.emails.view") is True
    assert has_permission(perms, "finance.invoices") is False
