#!/usr/bin/env python3
"""
Focused bug verification for: Staff Management > Roles & Permissions module catalog completeness.
Tests backend catalog shape, permission validation, built-in role matrix compatibility,
and a frontend modal smoke test seeded with a real superadmin JWT.
"""
import asyncio
import json
import os
import sys
import time
import uuid
from pathlib import Path

import httpx
from dotenv import load_dotenv

ROOT = Path('/app')
BACKEND = ROOT / 'backend'
load_dotenv(BACKEND / '.env')
sys.path.insert(0, str(BACKEND))

from core import create_access_token, db  # noqa: E402

BACKEND_URL = os.environ.get('TEST_BACKEND_URL') or 'https://rescigo-master-panel.preview.emergentagent.com'
API = f"{BACKEND_URL.rstrip('/')}/api"
FRONTEND_URL = os.environ.get('TEST_FRONTEND_URL') or 'https://rescigo-master-panel.preview.emergentagent.com'
REPORT_PATH = ROOT / 'test_reports' / 'roles_catalog_verification_details.json'

EXPECTED_MODULES = ['master', 'workforce', 'customers', 'crm', 'operations', 'finance', 'reports', 'certificates', 'settings', 'commerce', 'fleet', 'gov']
EXPECTED_SUBMODULES = {
    'master': ['locations', 'zones', 'schedules', 'drop_locations', 'service_categories', 'services', 'waste_types', 'waste_report', 'distance_pricing', 'priority_charges', 'products', 'packages', 'calculator', 'lsgd', 'wards', 'districts', 'states', 'holidays', 'pricing'],
    'workforce': ['staff_list', 'staff_create', 'attendance', 'break_logs', 'performance', 'payroll', 'roles', 'field_staff', 'leaderboard', 'shifts', 'fleet'],
    'customers': ['list', 'verify', 'referrals_affiliate', 'referrals_partners', 'referrals_performance', 'rewards'],
    'crm': ['leads', 'contact_submissions', 'tickets', 'chats', 'followups'],
    'operations': ['planning', 'service_requests', 'service_requests_daily', 'routes_daily', 'routes_new', 'routes_optimized', 'routes_jobs', 'live_ops', 'qr_inventory', 'disposal'],
    'finance': ['fraud', 'invoices', 'invoices_pending', 'transactions', 'razorpay', 'manual_upi', 'emails', 'revenue', 'rollup', 'settings'],
    'certificates': ['list', 'institutional', 'lms_config', 'training_partners', 'training_public'],
    'settings': ['general', 'printer', 'scale', 'chat_bot', 'otp', 'data_sync', 'audit_logs', 'service_partners', 'gov_users', 'franchise', 'publications', 'about_editor', 'nav_menus', 'careers', 'agencies', 'registration_certs', 'media', 'site_pages'],
}


def assert_true(cond, msg):
    if not cond:
        raise AssertionError(msg)


async def make_superadmin_token():
    user = await db.users.find_one({'email': 'hello.reactdm@gmail.com'}, {'_id': 0})
    if not user:
        raise RuntimeError('superadmin fixture hello.reactdm@gmail.com not found')
    token = create_access_token(user['id'], user['email'], user['role'], user['tenant_id'])
    return user, token


async def backend_tests():
    user, token = await make_superadmin_token()
    headers = {'Authorization': f'Bearer {token}'}
    detail = {'api_base': API, 'superadmin_role': user.get('role')}
    async with httpx.AsyncClient(timeout=30.0, follow_redirects=True) as client:
        r = await client.get(f'{API}/modules-catalog', headers=headers)
        detail['catalog_status'] = r.status_code
        assert_true(r.status_code == 200, f'GET /modules-catalog returned {r.status_code}: {r.text[:500]}')
        catalog = r.json()
        modules = catalog.get('modules') or []
        all_keys = catalog.get('all_keys') or []
        by_key = {m.get('key'): m for m in modules}
        detail['module_keys'] = list(by_key)
        detail['all_keys_count'] = len(all_keys)
        detail['submodule_counts'] = {k: len((by_key.get(k) or {}).get('submodules') or []) for k in by_key}
        assert_true(len(modules) == 12, f'Expected 12 top-level modules, got {len(modules)}')
        assert_true(set(EXPECTED_MODULES) == set(by_key), f'Module keys mismatch. got={sorted(by_key)}')
        assert_true(len(all_keys) >= 300, f'Expected >=300 permission keys, got {len(all_keys)}')
        for mk, m in by_key.items():
            child_keys = {c.get('key') for c in m.get('children') or []}
            for cap in ('view', 'edit', 'add'):
                assert_true(f'{mk}.{cap}' in child_keys, f'Missing canonical child {mk}.{cap}')
            assert_true('submodules' in m and isinstance(m['submodules'], list), f'{mk} missing submodules list')
        missing = {}
        for mk, suffixes in EXPECTED_SUBMODULES.items():
            got = {s.get('key') for s in by_key[mk].get('submodules') or []}
            expected = {f'{mk}.{s}' for s in suffixes}
            if not expected.issubset(got):
                missing[mk] = sorted(expected - got)
            for sm_key in expected & got:
                sm = next(s for s in by_key[mk]['submodules'] if s['key'] == sm_key)
                child_keys = {c.get('key') for c in sm.get('children') or []}
                for cap in ('view', 'edit', 'add'):
                    assert_true(f'{sm_key}.{cap}' in child_keys, f'Missing submodule cap {sm_key}.{cap}')
        assert_true(not missing, f'Missing expected submodules: {missing}')

        # Custom role validation accepts a new submodule permission and rejects invalid keys.
        role_key = f'qa_catalog_{uuid.uuid4().hex[:8]}'
        payload = {'key': role_key, 'label': 'QA Catalog Role', 'description': 'temp bug verification', 'permissions': ['master.locations.view']}
        cr = await client.post(f'{API}/custom-roles', headers=headers, json=payload)
        detail['custom_role_create_status'] = cr.status_code
        assert_true(cr.status_code == 200, f'POST /custom-roles valid submodule returned {cr.status_code}: {cr.text[:500]}')
        created = cr.json()
        detail['custom_role_permissions'] = created.get('permissions')
        assert_true(created.get('permissions') == ['master.locations.view'], f'Custom role permissions mismatch: {created.get("permissions")}')
        bad_payload = {'key': f'bad_{uuid.uuid4().hex[:8]}', 'label': 'Bad Role', 'permissions': ['nonexistent.foo']}
        bad = await client.post(f'{API}/custom-roles', headers=headers, json=bad_payload)
        detail['invalid_key_status'] = bad.status_code
        detail['invalid_key_body'] = bad.text[:200]
        assert_true(bad.status_code == 400, f'Invalid permission key should return 400, got {bad.status_code}: {bad.text[:500]}')
        await client.delete(f'{API}/custom-roles/{created["id"]}', headers=headers)

        # Built-in role default reset and new-catalog override compatibility.
        reset = await client.delete(f'{API}/roles/matrix/manager', headers=headers)
        detail['manager_reset_status'] = reset.status_code
        assert_true(reset.status_code == 200, f'DELETE /roles/matrix/manager returned {reset.status_code}: {reset.text[:500]}')
        matrix = await client.get(f'{API}/roles/matrix', headers=headers)
        assert_true(matrix.status_code == 200, f'GET /roles/matrix returned {matrix.status_code}: {matrix.text[:500]}')
        matrix_json = matrix.json()
        default_manager = ['operations.*', 'customers.*', 'crm.*', 'finance.view', 'workforce.view']
        detail['manager_after_reset'] = matrix_json.get('roles', {}).get('manager')
        assert_true(matrix_json.get('roles', {}).get('manager') == default_manager, 'Manager role did not reset to shipped default list')
        new_perms = ['master.locations.view', 'crm.chats.view', 'operations.live_ops.*']
        put = await client.put(f'{API}/roles/matrix/manager', headers=headers, json={'permissions': new_perms})
        detail['manager_put_status'] = put.status_code
        detail['manager_put_body'] = put.text[:300]
        assert_true(put.status_code == 200, f'PUT /roles/matrix/manager with new catalog keys returned {put.status_code}: {put.text[:500]}')
        assert_true(put.json().get('permissions') == new_perms, 'Manager override response did not preserve new-catalog permission mix')
        # Restore manager default to avoid leaving seeded state modified.
        await client.delete(f'{API}/roles/matrix/manager', headers=headers)
    return token, user, detail


async def frontend_smoke(token, user):
    # Import Playwright lazily so backend-only evidence can still run if browser packages are absent.
    from playwright.async_api import async_playwright

    detail = {'frontend_url': FRONTEND_URL}
    async with async_playwright() as p:
        browser = await p.chromium.launch(headless=True)
        page = await browser.new_page(viewport={'width': 1920, 'height': 1080})
        console_errors = []
        page.on('console', lambda msg: console_errors.append(msg.text) if msg.type == 'error' else None)
        await page.goto(f'{FRONTEND_URL}/admin/staff-mgmt/roles', wait_until='domcontentloaded')
        await page.evaluate("""([token, user]) => {
            localStorage.setItem('rescigo_token', token);
            localStorage.setItem('rescigo_user', JSON.stringify(user));
            localStorage.removeItem('rescigo.sidebar.openGroup');
        }""", [token, {k: v for k, v in user.items() if k not in ('password_hash', '_id')}])
        await page.goto(f'{FRONTEND_URL}/admin/staff-mgmt/roles', wait_until='networkidle')
        await page.get_by_test_id('builtin-roles-matrix').wait_for(timeout=20000)
        await page.get_by_test_id('edit-builtin-manager').click()
        await page.get_by_test_id('role-editor-modal').wait_for(timeout=10000)
        top_count = await page.locator('[data-testid^="cap-"][data-testid$="-view"]').count()
        detail['top_level_rows_by_view_checkboxes'] = top_count
        assert_true(top_count >= 12, f'Expected at least 12 top-level rows in modal, got {top_count}')
        checks = {
            'master': {'min': 15, 'must': ['master.locations', 'master.drop_locations']},
            'workforce': {'min': 10, 'must': ['workforce.roles', 'workforce.fleet']},
            'settings': {'min': 15, 'must': ['settings.nav_menus', 'settings.site_pages']},
            'finance': {'min': 8, 'must': ['finance.razorpay', 'finance.manual_upi']},
            'crm': {'min': 4, 'must': ['crm.chats']},
            'operations': {'min': 8, 'must': ['operations.qr_inventory', 'operations.disposal']},
            'customers': {'min': 5, 'must': ['customers.referrals_partners']},
            'certificates': {'min': 4, 'must': ['certificates.training_public']},
        }
        detail['expanded_counts'] = {}
        for module_key, spec in checks.items():
            await page.get_by_test_id(f'sub-toggle-{module_key}').scroll_into_view_if_needed()
            await page.get_by_test_id(f'sub-toggle-{module_key}').click()
            await page.wait_for_timeout(150)
            count = await page.locator(f'[data-testid^="submod-{module_key}."]').count()
            detail['expanded_counts'][module_key] = count
            assert_true(count >= spec['min'], f'{module_key} expected >= {spec["min"]} submodule rows, got {count}')
            for sm in spec['must']:
                visible = await page.get_by_test_id(f'submod-{sm}').is_visible()
                assert_true(visible, f'Missing visible submodule row {sm}')
                for cap in ('view', 'edit', 'add', 'all'):
                    exists = await page.get_by_test_id(f'sub-cap-{sm}-{cap}').count()
                    assert_true(exists == 1, f'Missing {cap} checkbox for {sm}')
        detail['console_errors'] = console_errors[:10]
        await browser.close()
    return detail


async def main():
    result = {'started_at': time.strftime('%Y-%m-%dT%H:%M:%SZ', time.gmtime())}
    token, user, backend_detail = await backend_tests()
    result['backend'] = backend_detail
    try:
        result['frontend'] = await frontend_smoke(token, user)
    except Exception as e:
        result['frontend_error'] = repr(e)
        raise
    finally:
        REPORT_PATH.parent.mkdir(parents=True, exist_ok=True)
        REPORT_PATH.write_text(json.dumps(result, indent=2, sort_keys=True))
    print(json.dumps(result, indent=2, sort_keys=True))


if __name__ == '__main__':
    asyncio.run(main())

