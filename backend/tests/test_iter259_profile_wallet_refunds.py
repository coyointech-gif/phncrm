# Iter 259 · Customer profile tab data + wallet refund workflow (request -> superadmin approve/reject)
import json
import os
import pytest
import requests

BASE_URL = os.environ.get("REACT_APP_BACKEND_URL").rstrip("/")
CID = "8769131f-db26-4a8c-b8e3-564634ef5e17"
TOK = json.load(open("/tmp/tok.json"))


def h(role):
    return {"Authorization": f"Bearer {TOK[role]}", "Content-Type": "application/json"}


def wallet_balance():
    r = requests.get(f"{BASE_URL}/api/crm/customers/{CID}/wallet", headers=h("superadmin"))
    assert r.status_code == 200, r.text
    d = r.json()
    return d.get("balance", d.get("wallet_balance")), d


# ---- Profile endpoint ----
class TestProfile:
    @pytest.fixture(scope="class")
    def prof(self):
        r = requests.get(f"{BASE_URL}/api/customers/{CID}/profile", headers=h("superadmin"))
        assert r.status_code == 200, r.text
        return r.json()

    def test_activity(self, prof):
        act = prof["activity"]
        assert len(act) >= 50
        assert all(a.get("at") for a in act)
        assert all(a.get("target") == CID or a.get("target_id") == CID for a in act)

    def test_services_merge(self, prof):
        items = prof["services"]["items"]
        srs = [i for i in items if i.get("source") == "service_request"]
        assert len(srs) >= 50
        allowed = {"pending", "in_progress", "completed", "cancelled", "missed"}
        bad = [i["status"] for i in items if i["status"] not in allowed]
        assert not bad, f"unnormalized statuses {set(bad)}"
        assert any(i.get("request_no") for i in srs)
        assert all(i.get("date") is not None for i in srs)
        dates = [i.get("date") or "" for i in items]
        assert dates == sorted(dates, reverse=True)

    def test_counts(self, prof):
        c = prof["services"]["counts"]
        assert "cancelled" in c
        print("counts", c, "staff names:", sum(1 for i in prof["services"]["items"] if i.get("assigned_staff_name")),
              "invoices:", sum(1 for i in prof["services"]["items"] if i.get("invoice_no")))

    def test_total_due(self, prof):
        p = prof["payments"]
        unpaid = [i for i in p["invoices"] if i.get("payment_status") not in ("paid", "draft", "cancelled", "void")]
        exp = round(sum(float(i["balance_due"]) if i.get("balance_due") is not None else float(i.get("total") or 0) for i in unpaid), 2)
        assert p["total_due"] == exp

    def test_other_sections(self, prof):
        for k in ("waste", "qr_bags", "complaints", "risk", "customer"):
            assert k in prof


# ---- Wallet refunds ----
class TestRefunds:
    def test_office_staff_forbidden(self):
        r = requests.post(f"{BASE_URL}/api/crm/customers/{CID}/wallet/refunds", headers=h("office_staff"),
                          json={"amount": 1, "refund_mode": "cash", "payment_date": "2026-01-10", "reason": "TEST_x"})
        assert r.status_code == 403
        r = requests.get(f"{BASE_URL}/api/crm/customers/{CID}/wallet/refunds", headers=h("office_staff"))
        assert r.status_code == 403

    def test_txn_required_for_pg_upi(self):
        for mode in ("pg", "upi"):
            r = requests.post(f"{BASE_URL}/api/crm/customers/{CID}/wallet/refunds", headers=h("admin"),
                              json={"amount": 1, "refund_mode": mode, "transaction_id": "  ", "payment_date": "2026-01-10", "reason": "TEST_x"})
            assert r.status_code == 422, r.text

    def test_invalid_payloads(self):
        base = {"amount": 1, "refund_mode": "cash", "payment_date": "2026-01-10", "reason": "TEST_x"}
        for bad in ({**base, "amount": 0}, {**base, "refund_mode": "card"}, {**base, "reason": "ab"}, {**base, "payment_date": "2026-1-1"}):
            r = requests.post(f"{BASE_URL}/api/crm/customers/{CID}/wallet/refunds", headers=h("admin"), json=bad)
            assert r.status_code == 422, (bad, r.status_code)

    def test_payment_date_garbage_accepted(self):
        # Observational: payment_date only length-validated
        r = requests.post(f"{BASE_URL}/api/crm/customers/{CID}/wallet/refunds", headers=h("admin"),
                          json={"amount": 1, "refund_mode": "cash", "payment_date": "abcdefghij", "reason": "TEST_garbage_date"})
        print("garbage date status", r.status_code)
        if r.status_code == 200:
            rid = r.json()["id"]
            requests.post(f"{BASE_URL}/api/crm/wallet/refunds/{rid}/reject", headers=h("superadmin"), json={"note": "TEST_cleanup"})
        assert r.status_code == 422, "payment_date not validated as YYYY-MM-DD"

    def test_exceeds_balance(self):
        bal, _ = wallet_balance()
        r = requests.post(f"{BASE_URL}/api/crm/customers/{CID}/wallet/refunds", headers=h("admin"),
                          json={"amount": bal + 1, "refund_mode": "cash", "payment_date": "2026-01-10", "reason": "TEST_over"})
        assert r.status_code == 400

    def test_full_flow_approve(self):
        bal0, _ = wallet_balance()
        r = requests.post(f"{BASE_URL}/api/crm/customers/{CID}/wallet/refunds", headers=h("admin"),
                          json={"amount": 10, "refund_mode": "upi", "transaction_id": "TEST_UPI123",
                                "payment_date": "2026-01-10", "reason": "TEST_refund approve"})
        assert r.status_code == 200, r.text
        d = r.json()
        assert d["status"] == "pending_approval" and d["amount"] == 10 and d["refund_mode_label"] == "UPI"
        rid = d["id"]
        assert wallet_balance()[0] == bal0
        # pending reduces available
        r2 = requests.post(f"{BASE_URL}/api/crm/customers/{CID}/wallet/refunds", headers=h("admin"),
                           json={"amount": bal0 - 5, "refund_mode": "cash", "payment_date": "2026-01-10", "reason": "TEST_over2"})
        assert r2.status_code == 400
        # list
        lst = requests.get(f"{BASE_URL}/api/crm/customers/{CID}/wallet/refunds", headers=h("admin")).json()
        assert any(x["id"] == rid for x in lst)
        # admin cannot approve
        assert requests.post(f"{BASE_URL}/api/crm/wallet/refunds/{rid}/approve", headers=h("admin"), json={"note": ""}).status_code == 403
        ap = requests.post(f"{BASE_URL}/api/crm/wallet/refunds/{rid}/approve", headers=h("superadmin"), json={"note": "TEST ok"})
        assert ap.status_code == 200, ap.text
        assert ap.json()["status"] == "approved"
        bal1, w = wallet_balance()
        assert bal1 == bal0 - 10
        txns = w.get("txns") or w.get("transactions") or w.get("recent") or []
        t = [x for x in txns if x.get("refund_request_id") == rid]
        assert t and t[0]["kind"] == "refund" and t[0]["transaction_id"] == "TEST_UPI123" and t[0]["refund_mode"] == "upi" and t[0]["payment_date"] == "2026-01-10"
        assert requests.post(f"{BASE_URL}/api/crm/wallet/refunds/{rid}/approve", headers=h("superadmin"), json={}).status_code == 400
        assert requests.post(f"{BASE_URL}/api/crm/wallet/refunds/{rid}/reject", headers=h("superadmin"), json={"note": "late"}).status_code == 400
        assert w.get("wallet_closed") in (None, False) or w.get("closed") in (None, False)

    def test_reject_flow(self):
        bal0, _ = wallet_balance()
        r = requests.post(f"{BASE_URL}/api/crm/customers/{CID}/wallet/refunds", headers=h("admin"),
                          json={"amount": 5, "refund_mode": "cash", "payment_date": "2026-01-10", "reason": "TEST_refund reject"})
        assert r.status_code == 200
        rid = r.json()["id"]
        assert requests.post(f"{BASE_URL}/api/crm/wallet/refunds/{rid}/reject", headers=h("superadmin"), json={"note": "ab"}).status_code == 422
        assert requests.post(f"{BASE_URL}/api/crm/wallet/refunds/{rid}/reject", headers=h("admin"), json={"note": "abc"}).status_code == 403
        rj = requests.post(f"{BASE_URL}/api/crm/wallet/refunds/{rid}/reject", headers=h("superadmin"), json={"note": "TEST no"})
        assert rj.status_code == 200 and rj.json()["status"] == "rejected"
        assert wallet_balance()[0] == bal0

    def test_unknown(self):
        assert requests.post(f"{BASE_URL}/api/crm/wallet/refunds/nope/approve", headers=h("superadmin"), json={}).status_code == 404
        assert requests.post(f"{BASE_URL}/api/crm/customers/nope/wallet/refunds", headers=h("admin"),
                             json={"amount": 1, "refund_mode": "cash", "payment_date": "2026-01-10", "reason": "TEST_x"}).status_code == 404

    def test_all_refunds_list(self):
        r = requests.get(f"{BASE_URL}/api/crm/wallet/refunds?status=approved", headers=h("superadmin"))
        assert r.status_code == 200 and all(x["status"] == "approved" for x in r.json())
