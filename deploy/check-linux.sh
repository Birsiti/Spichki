#!/bin/sh
# Isolated migration smoke-test. Never use production credentials or start polling.
set -eu
umask 077
cd "$(dirname "$0")/.."
root=$(pwd)
python3 -m venv .venv-test
.venv-test/bin/python -m pip install -r requirements.txt
test_home=$(mktemp -d "$root/.test-home.XXXXXX")
env -i HOME="$test_home" PATH=/usr/bin:/bin \
  SPIHKI_NO_WATCHDOG=1 PYTHONDONTWRITEBYTECODE=1 \
  "$root/.venv-test/bin/python" -m tests.run
env -i HOME="$test_home" PATH=/usr/bin:/bin \
  SPIHKI_NO_WATCHDOG=1 PYTHONDONTWRITEBYTECODE=1 \
  "$root/.venv-test/bin/python" - <<'PY'
import os
os.environ['SECRETARY_DB_PATH'] = os.path.join(os.environ['HOME'], 'smoke.db')
from db import db
db.ensure_schema()
from admin.app import app
from fastapi.testclient import TestClient
with TestClient(app) as client:
    assert client.get('/').status_code == 200
    assert client.get('/tasks').status_code == 200
    assert client.get('/api/tasks').status_code == 403
    assert client.get('/api/status').status_code == 403
print('LINUX_SMOKE_OK — no bot, no tunnel, no production database')
PY
