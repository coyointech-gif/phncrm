# Iter 282 · Invoice Analytics → Staff-wise billing API (summary, filters, CSV, RBAC)
import os, json, csv, io
import pytest, requests

BASE_URL = os.environ.get("REACT_APP_BACKEND_URL", "").rstrip("/") or open("/app/frontend/.env").read().split("REACT_APP_BACKEND_URL=")[1].split()[0].rstrip("/")
EP = f"{BASE_URL}/api/finance/invoice-analytics/staff-billing"
RANGE = {"from_date": "2026-01-01", "to_date": "2026-12-31"}
T = json.load(open("/tmp/toks281.json"))


def get(params=None, tok="super", path=""):
    return requests.get(EP + path, params={**RANGE, **(params or {})},
                        headers={"Authorization": f"Bearer {T[tok]}"}, timeout=90)


@pytest.fixture(scope="module")
def base():
    r = get()
    assert r.status_code == 200, r.text
    return r.json()


# Totals reconcile with Invoices summary
def test_totals(base):
    t = base["totals"]
    assert t["billed"] == 12018.3 and t["collected"] == 449.22 and t["due"] == 11569.08
    assert round(t["collected"] + t["due"], 2) == t["billed"]
    assert t["customers"] == len(base["customers"])
    assert t["invoices"] == sum(c["invoices"] for c in base["customers"])


# Each group_by sums to the same totals
@pytest.mark.parametrize("g", ["bill_field_staff", "bill_creator", "resp_field_staff", "resp_office_staff"])
def test_group_by(base, g):
    d = get({"group_by": g}).json()
    assert d["group_by"] == g
    assert round(sum(s["billed"] for s in d["staff"]), 2) == base["totals"]["billed"]
    assert sum(s["invoices"] for s in d["staff"]) == base["totals"]["invoices"]
    for s in d["staff"]:
        assert set(s) >= {"staff", "role", "customers", "invoices", "billed", "collected", "due", "collection_pct"}
        if s["billed"]:
            assert abs(s["collection_pct"] - round(100 * s["collected"] / s["billed"], 1)) < 0.11


def test_invalid_group_by():
    assert get({"group_by": "bogus"}).status_code == 422


# Staff filters narrow results
@pytest.mark.parametrize("fk,ok,rowkey", [("field_staff_id", "bill_field_staff", "bill_field_staff"),
                                          ("created_by_id", "bill_creator", "bill_creators"),
                                          ("resp_field_id", "resp_field_staff", "resp_field_staff")])
def test_filters(base, fk, ok, rowkey):
    opts = base["options"][ok]
    if not opts:
        pytest.skip("no options")
    o = opts[0]
    d = get({fk: o["id"]}).json()
    assert d["totals"]["billed"] <= base["totals"]["billed"]
    assert d["customers"], "filter returned nothing"
    for c in d["customers"]:
        assert o["name"] in c[rowkey]
    # options stay complete while filtered
    assert d["options"][ok] == opts


def test_unknown_filter_id_empty():
    d = get({"field_staff_id": "nope"}).json()
    assert d["customers"] == [] and d["staff"] == [] and d["totals"]["billed"] == 0


def test_min_due_and_due_only(base):
    d = get({"min_due": 300}).json()
    assert all(c["due"] >= 300 for c in d["customers"])
    d2 = get({"due_only": "true"}).json()
    assert all(c["due"] > 0 for c in d2["customers"])
    big = get({"min_due": 99999999}).json()
    assert big["customers"] == [] and big["staff"] == []


def test_csv_customers_and_staff(base):
    r = get(path="/customers.csv")
    assert r.status_code == 200 and "text/csv" in r.headers.get("content-type", "")
    rows = list(csv.reader(io.StringIO(r.content.decode("utf-8-sig"))))
    assert rows[0][0] == "Customer code" and len(rows) - 1 == len(base["customers"])
    r2 = get({"group_by": "bill_creator"}, path="/staff.csv")
    assert r2.status_code == 200
    rows2 = list(csv.reader(io.StringIO(r2.content.decode("utf-8-sig"))))
    assert rows2[0] == ["Staff", "Role", "Customers", "Invoices", "Billed", "Collected", "Due", "Collection %"]
    assert "bill_creator" in r2.headers.get("content-disposition", "")


def test_csv_bad_kind():
    assert get(path="/bogus.csv").status_code in (404, 422)


def test_rbac():
    assert get(tok="admin").status_code == 200
    assert get(tok="manager").status_code == 200
    assert requests.get(EP, params=RANGE, timeout=30).status_code in (401, 403)


def test_bad_range():
    assert get({"from_date": "2026-12-31", "to_date": "2026-01-01"}).status_code == 400
