# Iter 322 · Customer list server-side paging / map view / legacy plain list
import os
import pytest
import requests

BASE_URL = os.environ.get("REACT_APP_BACKEND_URL").rstrip("/")
TOK = open("/app/memory/.tok").read().strip()
H = {"Authorization": f"Bearer {TOK}"}
SORTS = ["due_desc", "due_newest", "customers_new", "customers_old", "vip_first",
         "wallet_desc", "waste_delay_desc", "name", "updated_at"]


def get(qs, timeout=90):
    r = requests.get(f"{BASE_URL}/api/customers?{qs}", headers=H, timeout=timeout)
    assert r.status_code == 200, r.text[:300]
    return r.json()


# Legacy: no page → plain list
def test_plain_list_without_page():
    d = get("limit=5000")
    assert isinstance(d, list) and len(d) > 3000
    assert "id" in d[0] and "customer_due" in d[0]


# Paged envelope shape
def test_paged_shape():
    d = get("page=1&page_size=50")
    assert set(["items", "total", "page", "page_size", "pages"]) <= set(d)
    assert len(d["items"]) == 50 and d["page"] == 1 and d["page_size"] == 50
    full = get("limit=5000")
    assert d["total"] == len(full)
    assert d["pages"] == -(-len(full) // 50)


# Last page and beyond-range page
def test_last_page_and_out_of_range():
    d = get("page=1&page_size=50")
    last = get(f"page={d['pages']}&page_size=50")
    assert 1 <= len(last["items"]) <= 50
    assert len(last["items"]) == d["total"] - 50 * (d["pages"] - 1)
    beyond = get(f"page={d['pages'] + 5}&page_size=50")
    assert beyond["items"] == [] and beyond["total"] == d["total"]


# Sorts: paged slices equal un-paged slices
@pytest.mark.parametrize("sort", SORTS)
def test_sort_paging_consistency(sort):
    full = [r["id"] for r in get(f"sort_by={sort}&limit=5000")]
    for pg in (1, 2, 30):
        d = get(f"sort_by={sort}&page={pg}&page_size=50")
        assert [r["id"] for r in d["items"]] == full[(pg - 1) * 50: pg * 50], f"{sort} page {pg}"
        assert d["total"] == len(full)


# Filters apply before paging
@pytest.mark.parametrize("qs", ["status=active", "q=a", "waste_delay=never", "q=98"])
def test_filters_before_paging(qs):
    full = [r["id"] for r in get(f"{qs}&limit=5000")]
    d = get(f"{qs}&page=1&page_size=50")
    assert d["total"] == len(full)
    assert [r["id"] for r in d["items"]] == full[:50]


def test_district_filter_before_paging():
    full_all = get("limit=5000")
    dists = [r.get("district_id") for r in full_all if r.get("district_id")]
    if not dists:
        pytest.skip("no district ids")
    did = max(set(dists), key=dists.count)
    full = [r["id"] for r in get(f"district_id={did}&limit=5000")]
    d = get(f"district_id={did}&page=2&page_size=50")
    assert d["total"] == len(full) == dists.count(did)
    assert [r["id"] for r in d["items"]] == full[50:100]


# Map view light rows
def test_map_view_light_rows():
    d = get("view=map&limit=5000")
    full = get("limit=5000")
    assert isinstance(d, list) and len(d) == len(full)
    keys = {"id", "name", "phone", "customer_code", "status", "latitude", "longitude",
            "vehicle_type", "vehicle_access", "customer_due"}
    assert set(d[0].keys()) == keys
    mf = get("view=map&status=active&limit=5000")
    assert len(mf) == len(get("status=active&limit=5000"))
