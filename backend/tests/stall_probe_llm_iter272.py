# Iter 272 · probe: does the LLM summary call (POST /ai-analytics/summary) block the event loop? (manual script)
import os, time, threading, requests
B = os.environ["REACT_APP_BACKEND_URL"].rstrip("/")
H = {"Authorization": "Bearer " + open("/tmp/sa.tok").read().strip()}
M = "8769131f-db26-4a8c-b8e3-564634ef5e17"
r = {}
def llm():
    t0 = time.time()
    x = requests.post(f"{B}/api/customers/{M}/ai-analytics/summary", params={"period": "30d", "refresh": "true"}, headers=H, timeout=90)
    r["llm"] = (x.status_code, round(time.time() - t0, 2), str(x.json())[:80])
th = threading.Thread(target=llm); th.start(); time.sleep(1.5)
for i in range(4):
    t = time.time(); z = requests.get(f"{B}/api/zones", headers=H, timeout=60)
    print(f"zones during LLM: {z.status_code} {time.time()-t:.2f}s")
    time.sleep(0.5)
th.join(); print(r)
