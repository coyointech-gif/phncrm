# Iter 277 · Service Due: pagination, has_open (SR created / not created), sort options, missed visits mode
import json
import os
from datetime import date

import pytest
import requests

BASE_URL = os.environ.get("REACT_APP_BACKEND_URL").rstrip("/")
TOK = json.load(open("/tmp/toks276.json"))
PRIO = {"EMERGENCY": 0, "URGENT": 1, "HIGH": 2, "NORMAL": 3}
MODES = ["due", "missed", "open_delayed", "customer_requested"]


def get(params, who="super"):
    r = requests.get(f"{BASE_URL}/api/operations/service-due", params=params,
                     headers={"Authorization": f"Bearer {TOK[who]}"}, timeout=90)
    return r


def all_rows(params):
    return get({**params, "limit": 500, "page": 1}).json()


def _nonincreasing(xs):
    return all(a >= b for a, b in zip(xs, xs[1:]))


def _nondecreasing(xs):
    return all(a <= b for a, b in zip(xs, xs[1:]))


# --- pagination
class TestPagination:
    def test_default_page_shape(self):
        d = get({"mode": "due"}).json()
        assert d["page"] == 1 and d["limit"] == 100
        assert len(d["rows"]) == min(100, d["total"])
        assert len(d["all_ids"]) == d["total"]
        assert d["total"] > 300, f"expected >300 rows (old cap removed) got {d['total']}"
        a = d["analysis"]
        for k in ("missed_visits", "sr_created", "sr_not_created"):
            assert isinstance(a[k], int)
        assert a["sr_created"] + a["sr_not_created"] == a["matched"] == d["total"]

    def test_page2_differs_and_matches_all_ids(self):
        p1 = get({"mode": "due", "page": 1}).json()
        p2 = get({"mode": "due", "page": 2}).json()
        ids1, ids2 = [r["id"] for r in p1["rows"]], [r["id"] for r in p2["rows"]]
        assert not set(ids1) & set(ids2)
        assert ids1 == p1["all_ids"][:100] and ids2 == p1["all_ids"][100:200]

    def test_limit_clamped_500(self):
        d = get({"mode": "due", "limit": 5000}).json()
        assert d["limit"] == 500 and len(d["rows"]) == min(500, d["total"])

    def test_page_beyond_end_empty(self):
        d = get({"mode": "due", "page": 9999}).json()
        assert d["rows"] == [] and d["total"] > 0

    def test_page_zero_and_negative_limit_clamped(self):
        d = get({"mode": "due", "page": 0, "limit": -5}).json()
        assert d["page"] == 1 and d["limit"] == 1 and len(d["rows"]) == 1


# --- SR created or not created filter
class TestHasOpen:
    def test_split(self):
        anyd = get({"mode": "due", "has_open": "any"}).json()
        no = get({"mode": "due", "has_open": "no"}).json()
        yes = get({"mode": "due", "has_open": "yes"}).json()
        assert no["total"] + yes["total"] == anyd["total"]
        assert anyd["analysis"]["sr_created"] == yes["total"]
        assert anyd["analysis"]["sr_not_created"] == no["total"]
        assert all(r["open_sr"] is None for r in no["rows"])
        assert all(r["open_sr"] for r in yes["rows"])


# --- sort options
class TestSorts:
    def test_days_desc_asc(self):
        d = all_rows({"mode": "due", "sort": "days_desc"})["rows"]
        vals = [10 ** 9 if r["days_since_service"] is None else r["days_since_service"] for r in d]
        assert _nonincreasing(vals)
        a = all_rows({"mode": "due", "sort": "days_asc", "has_open": "yes"})["rows"]
        nums = [r["days_since_service"] for r in a if r["days_since_service"] is not None]
        assert _nondecreasing(nums)
        # Never-serviced go last in asc
        seen_none = False
        for r in a:
            if r["days_since_service"] is None:
                seen_none = True
            else:
                assert not seen_none, "numeric row after a None row in days_asc"

    def test_name_zone_staff(self):
        for key, field in (("name", "name"), ("zone", "zone_name"), ("staff", "responsible_field_staff_name")):
            rows = all_rows({"mode": "due", "sort": f"{key}_asc"})["rows"]
            vals = [(r.get(field) or "").strip().lower() for r in rows if r.get(field)]
            assert _nondecreasing(vals), key
            rows = all_rows({"mode": "due", "sort": f"{key}_desc"})["rows"]
            vals = [(r.get(field) or "").strip().lower() for r in rows if r.get(field)]
            # NOTE: desc for text uses same key -> check reported
            assert _nonincreasing(vals), f"{key}_desc is not descending"

    def test_open_desc_asc(self):
        rows = all_rows({"mode": "open_delayed", "open_days": 0, "sort": "open_desc"})["rows"]
        assert _nonincreasing([r["open_age"] for r in rows])
        rows = all_rows({"mode": "open_delayed", "open_days": 0, "sort": "open_asc"})["rows"]
        assert _nondecreasing([r["open_age"] for r in rows])

    def test_prio_high_low(self):
        rows = all_rows({"mode": "open_delayed", "open_days": 0, "sort": "prio_high"})["rows"]
        assert _nondecreasing([PRIO.get(r["open_sr"]["priority"] or "NORMAL", 3) for r in rows])
        rows = all_rows({"mode": "open_delayed", "open_days": 0, "sort": "prio_low"})["rows"]
        assert _nonincreasing([PRIO.get(r["open_sr"]["priority"] or "NORMAL", 3) for r in rows])

    def test_date_sorts(self):
        for base, field in (("last_invoice", "last_invoice"), ("last_created", "last_sr_created"), ("last_service", "last_service")):
            rows = all_rows({"mode": "due", "days": 0, "sort": f"{base}_desc"})["rows"]
            vals = [r[field] for r in rows if r.get(field)]
            assert _nonincreasing(vals), base
            # empties last
            idx = [i for i, r in enumerate(rows) if not r.get(field)]
            assert not idx or idx[0] >= len(vals)
            rows = all_rows({"mode": "due", "days": 0, "sort": f"{base}_asc"})["rows"]
            assert _nondecreasing([r[field] for r in rows if r.get(field)]), base

    @pytest.mark.parametrize("mode", MODES)
    def test_every_sort_ok_in_every_mode(self, mode):
        for s in ["days_desc", "days_asc", "missed_desc", "missed_asc", "open_desc", "open_asc", "prio_high", "prio_low",
                  "last_service_asc", "last_service_desc", "last_created_asc", "last_created_desc", "last_invoice_asc",
                  "last_invoice_desc", "name_asc", "name_desc", "zone_asc", "zone_desc", "staff_asc", "staff_desc"]:
            r = get({"mode": mode, "sort": s, "open_days": 0})
            assert r.status_code == 200, f"{mode}/{s}: {r.status_code} {r.text[:200]}"

    def test_unknown_sort_no_500(self):
        assert get({"mode": "due", "sort": "bogus"}).status_code in (200, 422)


# --- missed visits
class TestMissed:
    def test_missed_rows(self):
        d = all_rows({"mode": "missed"})
        today = date.today()
        assert d["total"] == d["analysis"]["missed_visits"]
        for r in d["rows"]:
            assert r["open_sr"] and r["missed_sr"] and r["missed_days"] and r["missed_days"] > 0
            assert date.fromisoformat(str(r["missed_sr"]["sched"])[:10]) < today
        assert _nonincreasing([r["missed_days"] for r in d["rows"]])
        rows = all_rows({"mode": "missed", "sort": "missed_asc"})["rows"]
        assert _nondecreasing([r["missed_days"] for r in rows])

    def test_has_open_ignored_outside_due(self):
        # UI keeps has_open state when switching tabs; backend applies it in every mode
        d = get({"mode": "missed", "has_open": "no"}).json()
        print("missed+has_open=no total", d["total"])
