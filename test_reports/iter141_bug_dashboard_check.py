#!/usr/bin/env python3
"""Focused Playwright check for iter141 dashboard AI coverage sparkline.

This file mirrors the script executed through the browser automation tool:
inject the isolated verification user's bearer token, load /dashboard, verify
the AI coverage tile uses the seeded data and that the Recharts surface has
positive dimensions with no width(-1)/height(-1) warning.
"""

import json
from pathlib import Path


async def run(page):
    fixture = json.loads(Path("/app/test_reports/iter141_bug_fixture.json").read_text())
    console_messages = []
    page.on("console", lambda msg: console_messages.append(f"{msg.type}: {msg.text}"))
    await page.set_viewport_size({"width": 1920, "height": 1080})
    user = {
        "id": fixture["user_id"],
        "tenant_id": fixture["tenant_id"],
        "email": fixture["user_email"],
        "name": "Iter141 Bug Verifier",
        "role": "superadmin",
        "status": "active",
        "permissions": ["*"],
    }
    await page.evaluate(
        f"""() => {{
            window.localStorage.setItem('rescigo_token', {json.dumps(fixture['token'])});
            window.localStorage.setItem('rescigo_user', JSON.stringify({json.dumps(user)}));
        }}"""
    )
    api_statuses = []
    page.on("response", lambda r: api_statuses.append(r.status) if "/api/analytics/ai-coverage?days=7" in r.url else None)
    await page.goto("http://localhost:3000/dashboard", wait_until="domcontentloaded")
    await page.get_by_test_id("ai-coverage-tile").wait_for(state="visible", timeout=20000)
    await page.wait_for_timeout(1000)
    tile_box = await page.get_by_test_id("ai-coverage-tile").bounding_box()
    container_box = await page.locator('[data-testid="ai-coverage-tile"] .recharts-responsive-container').first.bounding_box()
    surface_box = await page.locator('[data-testid="ai-coverage-tile"] .recharts-surface').first.bounding_box()
    error_text = await page.evaluate("""() => {
        const errorElements = Array.from(document.querySelectorAll('.error, [class*="error"], [id*="error"]'));
        return errorElements.map(el => el.textContent).join(", ");
    }""")
    return {
        "analytics_statuses": api_statuses,
        "tile_box": tile_box,
        "container_box": container_box,
        "surface_box": surface_box,
        "recharts_dimension_warnings": [m for m in console_messages if "width(-1)" in m or "height(-1)" in m],
        "error_text": error_text,
    }