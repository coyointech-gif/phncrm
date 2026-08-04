#!/usr/bin/env bash
set -u

ENV_FILE="/app/backend/.env"
TEST_SCRIPT="/app/test_reports/test_referral_domain_iter87.py"
OUT_FILE="/app/test_reports/referral_domain_bad_env_iter87.json"
ORIG_PUBLIC_URL="$(python - <<'PY'
from pathlib import Path
for line in Path('/app/backend/.env').read_text().splitlines():
    if line.startswith('PUBLIC_APP_URL='):
        print(line.split('=', 1)[1])
        break
PY
)"

restore_env() {
  python - <<'PY'
from pathlib import Path
env_path = Path('/app/backend/.env')
orig = Path('/tmp/rescigo_public_app_url_original_iter87.txt').read_text().strip()
lines = env_path.read_text().splitlines()
updated = []
seen = False
for line in lines:
    if line.startswith('PUBLIC_APP_URL='):
        updated.append(f'PUBLIC_APP_URL={orig}')
        seen = True
    else:
        updated.append(line)
if not seen:
    updated.append(f'PUBLIC_APP_URL={orig}')
env_path.write_text('\n'.join(updated) + '\n')
PY
  sudo supervisorctl restart backend >/dev/null
}

printf '%s' "$ORIG_PUBLIC_URL" > /tmp/rescigo_public_app_url_original_iter87.txt
trap restore_env EXIT

python - <<'PY'
from pathlib import Path
env_path = Path('/app/backend/.env')
lines = env_path.read_text().splitlines()
updated = []
seen = False
for line in lines:
    if line.startswith('PUBLIC_APP_URL='):
        updated.append('PUBLIC_APP_URL="https://rescigo-master-panel.emergent.host"')
        seen = True
    else:
        updated.append(line)
if not seen:
    updated.append('PUBLIC_APP_URL="https://rescigo-master-panel.emergent.host"')
env_path.write_text('\n'.join(updated) + '\n')
PY

sudo supervisorctl restart backend >/dev/null
python - <<'PY'
import sys, time, requests
for _ in range(40):
    try:
        if requests.get('http://localhost:8001/api/health', timeout=2).status_code == 200:
            sys.exit(0)
    except Exception:
        pass
    time.sleep(1)
sys.exit('backend did not become healthy after bad-env restart')
PY

python "$TEST_SCRIPT" --label bad-public-app-url --backend-url http://localhost:8001 --output "$OUT_FILE"
TEST_EXIT=$?
exit "$TEST_EXIT"