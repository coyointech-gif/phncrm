# Iter 288 UI helper: seed one deleted TEST_ draft and one deleted TEST_ SR via bulk-delete confirm; prints ids + tokens.
# Usage: python seed_iter288_ui.py seed | cleanup <json>
import json
from dotenv import load_dotenv
load_dotenv("/app/backend/.env")
import sys

sys.path.insert(0, "/app/backend/tests")
import test_iter288_pending_restore_report as t  # noqa: E402

if sys.argv[1] == "seed":
    admin = t._active_user("superadmin")
    office = t._active_user("office_staff")
    h = t._tok(admin)
    sr = t._seed_sr()
    iid, no = t._seed_draft(sr)
    t._delete(admin, h, "drafts", [iid])
    sr2 = t._seed_sr()
    t._delete(admin, h, "sr_pending", [sr2])
    sr3 = t._seed_sr()
    t._delete(admin, h, "sr_pending", [sr3])
    print(json.dumps({"draft": iid, "draft_no": no, "sr_of_draft": sr, "sr": sr2, "sr_cancel": sr3,
                      "admin_tok": h["Authorization"][7:], "admin": {k: admin.get(k) for k in ("id", "name", "email", "role", "tenant_id")},
                      "office_tok": t._tok(office)["Authorization"][7:],
                      "office": {k: office.get(k) for k in ("id", "name", "email", "role", "tenant_id")},
                      "created": t.CREATED}))
else:
    c = json.loads(open(sys.argv[2]).read())["created"]
    m = t.mdb
    m.service_requests.delete_many({"id": {"$in": c["srs"]}})
    m.invoices.delete_many({"id": {"$in": c["invoices"]}})
    m.deleted_invoices.delete_many({"id": {"$in": c["invoices"]}})
    m.bulk_delete_otps.delete_many({"id": {"$in": c["otps"]}})
    m.audit_logs.delete_many({"tenant_id": t.TID, "target": {"$in": c["srs"] + c["inv_nos"]}})
    print("cleaned")
