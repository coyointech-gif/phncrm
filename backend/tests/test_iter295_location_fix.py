# Iter 295: Customer location fix (XX codes) list/patch, legacy code search, roles, staff dues house_name fallback
import os, uuid, jwt, pytest, requests
from datetime import datetime, timedelta, timezone
from dotenv import load_dotenv
from pymongo import MongoClient

load_dotenv("/app/frontend/.env"); load_dotenv("/app/backend/.env")
BASE_URL = os.environ["REACT_APP_BACKEND_URL"].rstrip("/")
API = f"{BASE_URL}/api"
TID = "tenant_rescigo_default"
db = MongoClient(os.environ["MONGO_URL"])[os.environ["DB_NAME"]]
SUF = uuid.uuid4().hex[:3].upper()


def tok_for(email=None, role=None):
    u = db.users.find_one({"email": email} if email else {"role": role, "status": {"$nin": ["inactive", "deleted", "suspended", "terminated"]},
                                                           "deleted_at": {"$in": [None, ""]}}, {"_id": 0, "password_hash": 0})
    if not u:
        return None
    t = jwt.encode({"sub": u["id"], "email": u["email"], "role": u["role"], "tenant_id": u.get("tenant_id") or TID,
                    "type": "access", "exp": datetime.now(timezone.utc) + timedelta(hours=2)},
                   os.environ["JWT_SECRET"], algorithm="HS256")
    s = requests.Session(); s.headers["Authorization"] = f"Bearer {t}"
    return s


@pytest.fixture(scope="module")
def s():
    return tok_for("hello.reactdm@gmail.com")


@pytest.fixture(scope="module")
def locs():
    ward = db.locations.find_one({"tenant_id": TID, "type": "ward"}, {"_id": 0})
    lsgd = db.locations.find_one({"id": ward["parent_id"]}, {"_id": 0})
    other_ward = db.locations.find_one({"tenant_id": TID, "type": "ward", "parent_id": {"$ne": lsgd["id"]}}, {"_id": 0})
    return lsgd, ward, other_ward


@pytest.fixture(scope="module")
def seeded():
    ids = []
    docs = []
    for i in range(3):
        cid = f"TEST_locfix_{uuid.uuid4().hex[:8]}"
        docs.append({"id": cid, "tenant_id": TID, "name": f"TEST_LocFix {SUF}{i}", "phone": f"90000{SUF}{i}".ljust(10, "0")[:10],
                     "customer_code": f"XX26K9{SUF}{i}", "lsgd_id": None, "ward_id": None, "district_id": None,
                     "address": "", "house_name": f"TEST_House {i}", "status": "active",
                     "created_at": datetime.now(timezone.utc).isoformat()})
    # non-XX code with missing ward
    docs.append({"id": f"TEST_locfix_{uuid.uuid4().hex[:8]}", "tenant_id": TID, "name": f"TEST_LocFix {SUF}N",
                 "phone": "9000099999", "customer_code": f"TV26K9{SUF}N", "lsgd_id": None, "ward_id": None,
                 "address": "", "house_name": "TEST_House N", "status": "active",
                 "created_at": datetime.now(timezone.utc).isoformat()})
    db.customers.insert_many(docs)
    ids = [d["id"] for d in docs]
    yield docs
    db.customers.delete_many({"id": {"$in": ids}})
    db.audit_logs.delete_many({"target": {"$in": ids}})


# list returns seeded rows + stats
def test_list_contains_seeded(s, seeded):
    r = s.get(f"{API}/customers-location-fix", params={"q": f"TEST_LocFix {SUF}"}, timeout=30)
    assert r.status_code == 200, r.text
    d = r.json()
    assert d["total"] == 4
    assert {x["id"] for x in d["rows"]} == {x["id"] for x in seeded}
    assert d["stats"]["xx_codes"] >= 3 and d["stats"]["no_lsgd_or_ward"] >= 4
    assert all("_id" not in x for x in d["rows"])


def test_list_paging_and_search_by_code(s, seeded):
    r = s.get(f"{API}/customers-location-fix", params={"page": 1, "page_size": 10}, timeout=30)
    assert r.status_code == 200 and len(r.json()["rows"]) <= 10 and r.json()["page_size"] == 10
    r = s.get(f"{API}/customers-location-fix", params={"q": seeded[0]["customer_code"]}, timeout=30)
    assert [x["id"] for x in r.json()["rows"]] == [seeded[0]["id"]]


# ward outside lsgd -> 400; bad ids -> 400; missing body -> 422; unknown cid -> 404
def test_patch_validation(s, seeded, locs):
    lsgd, ward, other = locs
    cid = seeded[0]["id"]
    r = s.patch(f"{API}/customers-location-fix/{cid}", json={"lsgd_id": lsgd["id"], "ward_id": other["id"]})
    assert r.status_code == 400, r.text
    r = s.patch(f"{API}/customers-location-fix/{cid}", json={"lsgd_id": "nope", "ward_id": ward["id"]})
    assert r.status_code == 400
    r = s.patch(f"{API}/customers-location-fix/{cid}", json={"lsgd_id": lsgd["id"]})
    assert r.status_code == 422
    r = s.patch(f"{API}/customers-location-fix/does-not-exist", json={"lsgd_id": lsgd["id"], "ward_id": ward["id"]})
    assert r.status_code == 404
    assert db.customers.find_one({"id": cid})["customer_code"] == seeded[0]["customer_code"]


# XX code -> new code from LSGD, old kept, still searchable via /customers
def test_patch_xx_regenerates_code(s, seeded, locs):
    lsgd, ward, _ = locs
    c = seeded[0]
    r = s.patch(f"{API}/customers-location-fix/{c['id']}",
                json={"lsgd_id": lsgd["id"], "ward_id": ward["id"], "address": "TEST_addr 1"})
    assert r.status_code == 200, r.text
    d = r.json()
    prefix = "".join(ch for ch in lsgd["name"].upper() if ch.isalpha())[:2]
    assert d["customer_code"].startswith(prefix) and not d["customer_code"].startswith("XX")
    assert d["old_customer_code"] == c["customer_code"]
    assert d["lsgd"] == lsgd["name"] and d["ward"] == ward["name"]
    doc = db.customers.find_one({"id": c["id"]}, {"_id": 0})
    assert doc["customer_code"] == d["customer_code"]
    assert doc["old_customer_code"] == c["customer_code"]
    assert c["customer_code"] in doc["legacy_codes"]
    assert doc["lsgd_id"] == lsgd["id"] and doc["ward_id"] == ward["id"]
    assert doc["district_id"] == lsgd["parent_id"]
    assert doc["address"] == "TEST_addr 1"
    # gone from fix list
    r = s.get(f"{API}/customers-location-fix", params={"q": f"TEST_LocFix {SUF}"})
    assert c["id"] not in {x["id"] for x in r.json()["rows"]} and r.json()["total"] == 3
    # old code search via /customers
    r = s.get(f"{API}/customers", params={"q": c["customer_code"]}, timeout=30)
    assert r.status_code == 200, r.text
    body = r.json()
    items = body if isinstance(body, list) else (body.get("items") or body.get("rows") or body.get("customers") or [])
    assert c["id"] in {x["id"] for x in items}, str(body)[:300]


# blank address does not wipe address; non-XX keeps code
def test_patch_non_xx_keeps_code(s, seeded, locs):
    lsgd, ward, _ = locs
    c = seeded[3]
    r = s.patch(f"{API}/customers-location-fix/{c['id']}", json={"lsgd_id": lsgd["id"], "ward_id": ward["id"], "address": "  "})
    assert r.status_code == 200, r.text
    assert r.json()["customer_code"] == c["customer_code"] == r.json()["old_customer_code"]
    doc = db.customers.find_one({"id": c["id"]}, {"_id": 0})
    assert doc["customer_code"] == c["customer_code"] and "legacy_codes" not in doc
    assert doc["ward_id"] == ward["id"]


# roles: hr / govt -> 403, no token -> 401
@pytest.mark.parametrize("role", ["hr", "govt", "office"])
def test_roles_forbidden(role, seeded, locs):
    ss = tok_for(role=role)
    if not ss:
        pytest.skip(f"no {role} user")
    r = ss.get(f"{API}/customers-location-fix")
    assert r.status_code == 403, (role, r.status_code)
    r = ss.patch(f"{API}/customers-location-fix/{seeded[1]['id']}", json={"lsgd_id": locs[0]["id"], "ward_id": locs[1]["id"]})
    assert r.status_code == 403


def test_unauth():
    assert requests.get(f"{API}/customers-location-fix").status_code == 401


# staff dues: address falls back to house_name
def test_staff_dues_house_name_fallback(s):
    p = {"from_date": "2026-01-01", "to_date": "2026-12-31"}
    sb = s.get(f"{API}/finance/invoice-analytics/staff-billing", params=p, timeout=90).json()
    checked = 0
    for row in [x for x in sb["staff"] if x["due"] > 0][:4]:
        d = s.get(f"{API}/finance/invoice-analytics/staff-billing/dues", params={**p, "staff_key": row["staff_key"]}, timeout=90).json()
        ids = [c["customer_id"] for c in d["customers"]]
        dbc = {c["id"]: c for c in db.customers.find({"id": {"$in": ids}}, {"_id": 0, "id": 1, "address": 1, "house_name": 1})}
        for c in d["customers"]:
            x = dbc.get(c["customer_id"])
            if x:
                assert c["address"] == (x.get("address") or x.get("house_name") or None)
                if not x.get("address") and x.get("house_name"):
                    checked += 1
    print("house_name fallback rows:", checked)
