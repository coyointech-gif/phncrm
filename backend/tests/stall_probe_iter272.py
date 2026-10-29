# Iter 272 · probe: does uncached AI analytics stall the event loop? (manual script)
import os, time, random, threading, requests
B = os.environ["REACT_APP_BACKEND_URL"].rstrip("/")
H = {"Authorization": "Bearer " + open("/tmp/sa.tok").read().strip()}
M = "8769131f-db26-4a8c-b8e3-564634ef5e17"
for i in range(6):
    t = time.time(); requests.get(f"{B}/api/zones", headers=H, timeout=30); solo = time.time() - t
    r = {}
    def heavy():
        t0 = time.time()
        d = f"20{random.randint(10,24)}-0{random.randint(1,9)}-1{random.randint(0,9)}"
        x = requests.get(f"{B}/api/customers/{M}/ai-analytics", params={"period": "custom", "date_from": d}, headers=H, timeout=60)
        r["ai"] = (x.status_code, round(time.time() - t0, 2))
    th = threading.Thread(target=heavy); th.start(); time.sleep(0.02)
    t = time.time(); z = requests.get(f"{B}/api/zones", headers=H, timeout=30); zt = time.time() - t
    th.join()
    print(f"solo_zones={solo:.2f}s parallel_zones={zt:.2f}s ai={r['ai']}")
