"""Iter 44 — Retest of two iter43 findings:

  (1) POST /staff-app/tasks/{tid}/draft-invoice must write a qr_chain_of_custody
      document per QR bag processed (source='task_draft_invoice').
  (2) GET /staff-app/qr/{code}?task_id=... must fall back to the task's
      service_request.package_id when customer.package_id is orphan.

The suite seeds an ON_DUTY workforce session for the sample staff, flips
the sample task to in_progress, exercises the endpoints, then restores
state (QR back to delivered, task back to pending, invoice/COC deleted,
duty session removed).
"""
import os
import uuid
from datetime import datetime, timezone
import pytest
import requests
from dotenv import load_dotenv
from pymongo import MongoClient

load_dotenv("/app/backend/.env")

BASE_URL = os.environ["REACT_APP_BACKEND_URL"].rstrip("/")
API = f"{BASE_URL}/api"
TENANT_ID = os.environ.get("TEST_TENANT_ID", "tenant_rescigo_default")
STAFF_PHONE = "9447739059"
TASK_ID = "17fa39f8-3636-414b-8249-f44cc59695d8"
QR_CODE = "RB000020"
EXPECTED_SR_PACKAGE_ID = "30072fe4-af87-4e6b-bd92-802d347bfdeb"


def _mongo():
    return MongoClient(os.environ["MONGO_URL"].strip().strip('"'))[
        os.environ["DB_NAME"].strip().strip('"')
    ]


def _hdr(t):
    return {"Authorization": f"Bearer {t}", "Content-Type": "application/json"}


@pytest.fixture(scope="module")
def db():
    return _mongo()


@pytest.fixture(scope="module")
def staff_token(db):
    st = db.field_staff.find_one({"phone": STAFF_PHONE, "tenant_id": TENANT_ID})
    if not st:
        pytest.skip("staff not seeded")
    device_id = f"iter44-{uuid.uuid4().hex[:8]}"
    db.field_staff.update_one({"id": st["id"]}, {"$unset": {"device_id": ""}})
    r = requests.post(f"{API}/public/staff/login/otp",
                      json={"phone": STAFF_PHONE}, timeout=15)
    assert r.status_code == 200, r.text
    otp = r.json()["dev_otp"]
    v = requests.post(f"{API}/public/staff/login/verify",
                      json={"phone": STAFF_PHONE, "otp": otp,
                            "device_id": device_id}, timeout=15)
    assert v.status_code == 200, v.text
    return v.json()["token"]


@pytest.fixture(scope="module")
def staff_id(db):
    return db.field_staff.find_one({"phone": STAFF_PHONE})["id"]


@pytest.fixture(scope="module", autouse=True)
def prepare_and_restore(db, staff_id):
    """Seed ON_DUTY session; flip task→in_progress; QR→delivered.
    After tests: restore task→pending, QR→delivered w/ cleared fields,
    remove created invoice + COC rows + duty session."""
    # Seed ON_DUTY session
    now = datetime.now(timezone.utc).isoformat()
    session_id = f"TEST_iter44_{uuid.uuid4().hex[:8]}"
    db.staff_duty_sessions.insert_one({
        "id": session_id, "tenant_id": TENANT_ID, "staff_id": staff_id,
        "start_time": now, "end_time": None,
        "events": [{"ts": now, "type": "start_duty"}],
        "last_activity_ts": now,
        "status": "ON_DUTY_ACTIVE",
        "break_ms": 0, "inactive_ms": 0, "active_ms": 0, "inactive_ms_accum": 0,
    })
    # Snapshot original QR + task state
    orig_qr = db.qr_bags.find_one({"qr_code": QR_CODE}, {"_id": 0})
    orig_task = db.tasks.find_one({"id": TASK_ID}, {"_id": 0})
    # Reset QR to delivered (in case a prior run left it collected)
    db.qr_bags.update_one(
        {"qr_code": QR_CODE},
        {"$set": {"status": "delivered"},
         "$unset": {"task_id": "", "collected_at": "", "collected_by": "",
                    "collected_weight_kg": "", "manual_flag": "",
                    "collected_latitude": "", "collected_longitude": ""}},
    )
    # Task to in_progress
    db.tasks.update_one({"id": TASK_ID}, {"$set": {"status": "in_progress"}})

    yield

    # Restore
    db.staff_duty_sessions.delete_one({"id": session_id})
    # Delete any invoices/COC/task_logs created by this run
    db.qr_chain_of_custody.delete_many({"qr_code": QR_CODE,
                                         "source": "task_draft_invoice"})
    db.invoices.delete_many({"task_id": TASK_ID,
                             "created_by": staff_id,
                             "created_at": {"$gte": now}})
    db.task_logs.delete_many({"task_id": TASK_ID, "timestamp": {"$gte": now}})
    db.alerts.delete_many({"type": "qr.manual_entry",
                           "target_id": orig_qr.get("id"),
                           "created_at": {"$gte": now}})
    # Restore task to original state
    db.tasks.update_one({"id": TASK_ID}, {"$set": {
        "status": orig_task.get("status", "pending"),
    }, "$unset": {"end_time": "", "completed_at": "",
                   "completed_by_staff_id": "", "draft_invoice_id": "",
                   "draft_invoice_no": "", "field_total": "",
                   "field_subtotal": "", "field_bag_count": "",
                   "field_gps": ""}})
    # Restore QR to original state
    db.qr_bags.update_one({"qr_code": QR_CODE}, {"$set": {
        "status": orig_qr.get("status", "delivered"),
    }, "$unset": {"task_id": "", "collected_at": "", "collected_by": "",
                   "collected_weight_kg": "", "weight_kg": "",
                   "manual_flag": "", "collected_latitude": "",
                   "collected_longitude": ""}})


# =============== (2) /qr package fallback ===============
class TestQrPackageFallback:
    def test_qr_returns_sr_package_when_customer_package_orphan(self, db, staff_token):
        # Confirm precondition: customer.package_id points to a missing package.
        t = db.tasks.find_one({"id": TASK_ID}, {"_id": 0, "customer_id": 1})
        cu = db.customers.find_one({"id": t["customer_id"]},
                                    {"_id": 0, "package_id": 1})
        pk = db.packages.find_one({"id": cu.get("package_id")}, {"_id": 0}) \
            if cu.get("package_id") else None
        if pk is not None:
            pytest.skip("Customer.package_id is not orphan — can't validate fallback")
        r = requests.get(
            f"{API}/staff-app/qr/{QR_CODE}?task_id={TASK_ID}",
            headers=_hdr(staff_token), timeout=15,
        )
        assert r.status_code == 200, r.text
        j = r.json()
        assert j["customer"] and j["customer"]["name"] == "manju nath s a"
        assert j["package"] is not None, "package fallback failed"
        assert j["package"]["id"] == EXPECTED_SR_PACKAGE_ID
        assert j["package"]["name"] == "RED STAR"
        assert float(j["package"]["price"]) == 380.0

    def test_qr_without_task_id_still_returns_null_package(self, db, staff_token):
        """Without task_id there's no SR to fall back to → package is None
        when customer.package_id is orphan."""
        r = requests.get(
            f"{API}/staff-app/qr/{QR_CODE}",
            headers=_hdr(staff_token), timeout=15,
        )
        assert r.status_code == 200, r.text
        assert r.json().get("package") is None


# =============== (1) draft-invoice writes COC ===============
class TestDraftInvoiceCoc:
    def test_draft_invoice_writes_chain_of_custody(self, db, staff_token, staff_id):
        # Pull included_types → pick first waste_type_id
        ctx = requests.get(
            f"{API}/staff-app/tasks/{TASK_ID}/collection-context",
            headers=_hdr(staff_token), timeout=15,
        ).json()
        included = ctx["included_types"]
        assert included, "no included_types on sample task"
        # Prefer the waste_type_id already stamped on the QR (auto-corrected)
        qr = db.qr_bags.find_one({"qr_code": QR_CODE},
                                  {"_id": 0, "waste_type_id": 1})
        chosen_wtid = qr.get("waste_type_id") or included[0]["waste_type_id"]

        # Pre-count COC rows for this QR (source scoped)
        pre_count = db.qr_chain_of_custody.count_documents(
            {"qr_code": QR_CODE, "source": "task_draft_invoice"}
        )

        payload = {
            "bag_type": "qr",
            "primary": {
                "package_id": EXPECTED_SR_PACKAGE_ID,
                "waste_lines": [{
                    "waste_type_id": chosen_wtid,
                    "quantity_kg": 2.5,
                    "qr_code": QR_CODE,
                    "manual": True,
                }],
            },
            "cross_sells": [], "extra_charge_ids": [],
            "notes": "iter44 test",
            "distance_km": 0,
            "latitude": 10.5, "longitude": 76.2,
            "gps_accuracy": 12.0, "gps_address": "iter44 test",
        }
        r = requests.post(
            f"{API}/staff-app/tasks/{TASK_ID}/draft-invoice",
            headers=_hdr(staff_token), json=payload, timeout=30,
        )
        assert r.status_code == 200, r.text
        j = r.json()
        assert j["success"] is True
        assert QR_CODE in j["bag_codes"]

        # COC assertions
        rows = list(db.qr_chain_of_custody.find(
            {"qr_code": QR_CODE, "source": "task_draft_invoice"},
        ).sort("timestamp", -1))
        assert len(rows) == pre_count + 1, (
            f"expected 1 new COC row, got {len(rows) - pre_count}"
        )
        row = rows[0]
        # Field-level assertions per iter44 spec
        assert row["tenant_id"] == TENANT_ID
        assert row["qr_code"] == QR_CODE
        assert row["qr_id"]  # non-empty
        assert row["event"] == "collected"
        assert row["actor_type"] == "field_staff"
        assert row["actor_id"] == staff_id
        assert row["actor_name"] == "sam"
        assert row["task_id"] == TASK_ID
        assert row["customer_id"]
        assert float(row["weight_kg"]) == 2.5
        assert row["waste_type_id"] == chosen_wtid
        assert row["manual"] is True
        assert row["source"] == "task_draft_invoice"
        assert row["timestamp"]
        gps = row.get("gps")
        assert gps and float(gps["latitude"]) == 10.5 and float(gps["longitude"]) == 76.2

        # Task now completed, QR now collected
        tafter = db.tasks.find_one({"id": TASK_ID}, {"_id": 0, "status": 1})
        assert tafter["status"] == "completed"
        qafter = db.qr_bags.find_one({"qr_code": QR_CODE},
                                      {"_id": 0, "status": 1,
                                       "collected_weight_kg": 1,
                                       "manual_flag": 1, "task_id": 1})
        assert qafter["status"] == "collected"
        assert float(qafter["collected_weight_kg"]) == 2.5
        assert qafter["manual_flag"] is True
        assert qafter["task_id"] == TASK_ID
