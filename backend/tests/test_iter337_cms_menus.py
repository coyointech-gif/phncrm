# Iter 337 · Customer App CMS — top/bottom menu manager (On / Off / Coming soon + custom menus)
import copy
import json
import os

import pytest
import requests

BASE_URL = os.environ.get("REACT_APP_BACKEND_URL", "").rstrip("/")
if not BASE_URL:
    for line in open("/app/frontend/.env"):
        if line.startswith("REACT_APP_BACKEND_URL="):
            BASE_URL = line.split("=", 1)[1].strip().rstrip("/")
SA = open("/root/sa_tok.txt").read().strip()
CUST = json.load(open("/root/ctok2.json"))["token"]
H_SA = {"Authorization": f"Bearer {SA}"}
H_C = {"Authorization": f"Bearer {CUST}"}
MENUS_URL = f"{BASE_URL}/api/crm/cms/customer-app/menus"
CMS_URL = f"{BASE_URL}/api/crm/cms/customer-app"


def _strip(rows):
    return [{k: r[k] for k in ("key", "label", "to", "icon", "state", "soon_note") if k in r} for r in rows]


@pytest.fixture(scope="module")
def original():
    r = requests.get(CMS_URL, headers=H_SA, timeout=60)
    assert r.status_code == 200
    doc = r.json()
    yield doc
    # Restore menus exactly as they were (never POST /reset).
    body = {p: _strip(doc["menus"][p]) for p in ("top", "bottom")}
    rr = requests.put(MENUS_URL, headers=H_SA, json=body, timeout=60)
    assert rr.status_code == 200


def put(body, headers=H_SA):
    return requests.put(MENUS_URL, headers=headers, json=body, timeout=60)


def base(original):
    return {p: _strip(copy.deepcopy(original["menus"][p])) for p in ("top", "bottom")}


# GET shape
def test_get_menus_shape(original):
    m = original["menus"]
    assert [x["key"] for x in m["top"]][:4] == ["health", "hygiene", "rentals", "store"] or {"health", "hygiene", "rentals", "store"} <= {x["key"] for x in m["top"]}
    assert {"care", "rewards", "home", "bookings", "checkout"} <= {x["key"] for x in m["bottom"]}
    home = next(x for x in m["bottom"] if x["key"] == "home")
    assert home.get("protected") is True
    for x in m["top"] + m["bottom"]:
        for k in ("key", "label", "to", "icon", "state", "soon_note", "order", "builtin"):
            assert k in x, (x, k)
        assert x["state"] in ("on", "off", "soon")


# Auth
def test_customer_token_rejected(original):
    r = put(base(original), headers=H_C)
    assert r.status_code in (401, 403)
    r2 = requests.put(MENUS_URL, json=base(original), timeout=60)
    assert r2.status_code in (401, 403)


# Save label/icon/state/order; builtin `to` immutable; me endpoint hides off
def test_save_and_me_filter(original):
    b = base(original)
    top = b["top"]
    h = next(x for x in top if x["key"] == "health")
    h["label"] = "TEST_Health"; h["icon"] = "stethoscope"; h["to"] = "/evil"
    hy = next(x for x in top if x["key"] == "hygiene"); hy["state"] = "off"
    rt = next(x for x in top if x["key"] == "rentals"); rt["state"] = "soon"; rt["soon_note"] = "TEST_note"
    top.reverse()
    r = put(b)
    assert r.status_code == 200, r.text
    out = r.json()["menus"]["top"]
    oh = next(x for x in out if x["key"] == "health")
    assert oh["label"] == "TEST_Health" and oh["icon"] == "stethoscope" and oh["to"] == "/me/health"
    assert [x["key"] for x in out] == [x["key"] for x in top]
    g = requests.get(CMS_URL, headers=H_SA, timeout=60).json()["menus"]["top"]
    assert next(x for x in g if x["key"] == "hygiene")["state"] == "off"
    me = requests.get(f"{BASE_URL}/api/me/cms/customer-app", headers=H_C, timeout=60).json()["menus"]
    keys = [x["key"] for x in me["top"]]
    assert "hygiene" not in keys
    assert keys == [x["key"] for x in top if x["state"] != "off"]
    assert next(x for x in me["top"] if x["key"] == "rentals")["soon_note"] == "TEST_note"


# Omitted builtins kept as off; home forced on
def test_omitted_builtin_kept_off_and_home_on(original):
    b = base(original)
    b["bottom"] = [x for x in b["bottom"] if x["key"] != "rewards"]
    for x in b["bottom"]:
        if x["key"] == "home":
            x["state"] = "off"
    r = put(b)
    assert r.status_code == 200, r.text
    bot = r.json()["menus"]["bottom"]
    rw = next(x for x in bot if x["key"] == "rewards")
    assert rw["state"] == "off" and rw["builtin"] is True
    assert next(x for x in bot if x["key"] == "home")["state"] == "on"
    # omitting home entirely keeps it on
    b2 = base(original); b2["bottom"] = [x for x in b2["bottom"] if x["key"] != "home"]
    r2 = put(b2)
    assert r2.status_code == 200
    assert next(x for x in r2.json()["menus"]["bottom"] if x["key"] == "home")["state"] == "on"


# Custom menu validation
def test_custom_menu_rules(original):
    b = base(original)
    b["bottom"] = [dict(x, state="off") if x["key"] == "checkout" else x for x in b["bottom"]]
    b["bottom"].append({"key": "test-x", "label": "TEST_X", "to": "https://evil.com", "icon": "star", "state": "on", "soon_note": ""})
    assert put(b).status_code == 400
    b["bottom"][-1]["to"] = ""; b["bottom"][-1]["state"] = "soon"
    r = put(b)
    assert r.status_code == 200, r.text
    me = requests.get(f"{BASE_URL}/api/me/cms/customer-app", headers=H_C, timeout=60).json()["menus"]["bottom"]
    cx = next(x for x in me if x["key"] == "test-x")
    assert cx["state"] == "soon" and cx["builtin"] is False
    b["bottom"][-1]["to"] = "/me/wallet"; b["bottom"][-1]["state"] = "on"
    r = put(b)
    assert r.status_code == 200 and next(x for x in r.json()["menus"]["bottom"] if x["key"] == "test-x")["to"] == "/me/wallet"
    # custom delete: omitting removes it entirely
    b["bottom"] = b["bottom"][:-1]
    r = put(b)
    assert r.status_code == 200 and "test-x" not in [x["key"] for x in r.json()["menus"]["bottom"]]


@pytest.mark.parametrize("mut,code", [
    (lambda b: b["top"][0].update(icon="bogus"), 400),
    (lambda b: b["top"][0].update(key="Bad Key"), 422),
    (lambda b: b["top"][0].update(label="x" * 21), 422),
    (lambda b: b["top"].append(dict(b["top"][0])), 400),
    (lambda b: b["bottom"].append({"key": "test-six", "label": "Six", "to": "/me/wallet", "icon": "star", "state": "soon", "soon_note": ""}), 400),
])
def test_validation_errors(original, mut, code):
    b = base(original)
    mut(b)
    r = put(b)
    assert r.status_code == code, r.text


# Existing full PUT keeps menus
def test_full_put_preserves_menus(original):
    b = base(original)
    b["top"][0]["label"] = "TEST_Keep"
    assert put(b).status_code == 200
    doc = requests.get(CMS_URL, headers=H_SA, timeout=60).json()
    body = {"pages": doc["pages"], "features": doc["features"], "unavailable_overlays": doc["unavailable_overlays"]}
    r = requests.put(CMS_URL, headers=H_SA, json=body, timeout=60)
    assert r.status_code == 200
    after = requests.get(CMS_URL, headers=H_SA, timeout=60).json()
    assert after["menus"]["top"][0]["label"] == "TEST_Keep"
    assert after["pages"] == doc["pages"]
