import json
from pathlib import Path


report = {
    "verdict": "fixed",
    "user_reported_bug": "iter 71 backend follow-ups: (a) POST /api/routes/jobs with a customer whose zone is on holiday for the scheduled_date must drop that customer from stops (or 400 if the whole list is holiday-scoped). (b) POST/PUT /api/holidays with an impossible calendar date like 2026-99-99 must return 400 instead of persisting.",
    "summary": "No relevant testing skill found. Focused backend verification passed: route jobs now drop scoped holiday customers and persist skipped_holiday_customer_ids, all-holiday route inputs return 400 mentioning the scheduled date, impossible holiday dates are rejected on POST/PUT without persistence, leap-day remains accepted, and no-matching-holiday route jobs keep all requested customers.",
    "backend_issues": {"critical": [], "minor": []},
    "frontend_issues": {"ui_bugs": [], "integration_issues": [], "design_issues": []},
    "test_report_links": [
        "/app/backend/tests/test_iter71_followups_bug_verification.py",
        "/app/backend/tests/test_holidays.py",
        "/app/test_reports/pytest/bug_verification_iter71_followups.xml",
        "/app/test_reports/pytest/bug_verification_iter71_existing_holidays.xml",
    ],
    "action_items": [],
    "critical_code_review_comments": [
        "Reviewed uncommitted fixes in /app/backend/master_routes.py and /app/backend/route_routes.py. _validate_holiday now calls date.fromisoformat; POST /routes/jobs now calls is_customer_holiday before stop loading/optimization, rejects empty filtered input, and stores skipped_holiday_customer_ids.",
        "Focused test plan: verify exact user-reported route-job holiday filtering/rejection and holiday date validation via real backend API using minted admin JWT and Mongo persistence checks; edge cases included POST invalid dates 2026-99-99/2026-13-01/2026-02-30, PUT invalid date preservation, valid 2028-02-29, and no-holiday route regression.",
    ],
    "updated_files": [
        "/app/backend/tests/test_iter71_followups_bug_verification.py",
        "/app/test_reports/write_bug_verification_iter71.py",
        "/app/test_reports/bug_verification_71.json",
        "/app/test_reports/iteration_71.json",
    ],
    "success_rate": {"backend": "100% (15/15 focused+existing holiday tests passed)", "frontend": "not tested - backend only request"},
    "seed_data_creation": "Created isolated BUGVERIFY_ITER71_* customers, holidays, and draft route jobs during pytest; fixture cleanup removed those rows plus related tasks/audit logs.",
    "retest_needed": False,
    "should_main_agent_self_test": False,
    "context_for_next_testing_agent": "Backend-only verification. Commands run: pytest -q backend/tests/test_iter71_followups_bug_verification.py --junitxml=/app/test_reports/pytest/bug_verification_iter71_followups.xml (8 passed); pytest -q backend/tests/test_holidays.py --junitxml=/app/test_reports/pytest/bug_verification_iter71_existing_holidays.xml (7 passed).",
    "rca_of_the_issue": "Previously, route job creation did not check schedule_holidays before loading/optimizing customers, and holiday validation accepted shape-compatible impossible dates. The tested fix adds prefiltering via is_customer_holiday and date.fromisoformat validation.",
}

for target in ["/app/test_reports/bug_verification_71.json", "/app/test_reports/iteration_71.json"]:
    Path(target).write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")

print(json.dumps(report, indent=2))