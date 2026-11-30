# Iter 305 UI fixture: TEST_ staff on duty + RS1 package (380, D-BMW 1kg free) customer with 2 delivered bags + 1 issued bag for scan; `setup` / `cleanup`
import json, sys, uuid
import pos_waste_type_fixture as fx

STATE = "/tmp/pos_preview_ui_state.json"


def setup():
    st = fx.setup()
    run = st["run"]
    pkg = f"TEST_pkg_rs1_{run}"
    fx.mdb.packages.insert_one({"id": pkg, "tenant_id": fx.TID, "name": f"TEST_RS1 {run}", "price": 380.0, "gst_percent": 5.0,
                                "gst_inclusive": True, "status": "active",
                                "items": [{"kind": "waste", "category": "D-BMW", "name": "Category: D-BMW", "allowed_quantity": 1.0, "excess_rate": 50.0}]})
    st["packages"].append(pkg)
    for k in ("u1", "u2", "u3"):
        cid = f"TEST_cust_rs1_{k}_{run}"
        ph = "86" + str(uuid.uuid4().int)[:8]
        fx.mdb.customers.insert_one({"id": cid, "tenant_id": fx.TID, "name": f"TEST_POSUI {k} {run}", "phone": ph, "status": "active",
                                     "package_id": pkg, "address": "TEST addr", "customer_code": f"TESTRS1{k}{run}"})
        st["customers"].append(cid); st["rs_" + k] = cid; st["rs_" + k + "_phone"] = ph
    def bag(code, cid, status):
        fx.mdb.qr_bags.insert_one({"id": f"TEST_bag_{code}", "tenant_id": fx.TID, "qr_code": code, "prefix": "TQ", "waste_category": "D-BMW",
                                   "waste_type_id": None, "status": status, "customer_id": cid, "created_at": "2026-11-30T00:00:00+00:00"})
        st["bags"].append(code); return code
    st["u1_b1"] = bag(f"TQ{run}A1", st["rs_u1"], "delivered")
    st["u2_b1"] = bag(f"TQ{run}B1", st["rs_u2"], "delivered")
    st["u2_scan"] = bag(f"TQ{run}S1", st["rs_u2"], "issued")
    st["u3_scan"] = bag(f"TQ{run}S2", st["rs_u3"], "issued")
    json.dump(st, open(STATE, "w"))
    return st


def cleanup():
    fx.cleanup(json.load(open(STATE)))


if __name__ == "__main__":
    if sys.argv[1] == "setup":
        s = setup(); print(json.dumps({k: v for k, v in s.items() if k not in ("staff_user",)}))
    else:
        cleanup()
