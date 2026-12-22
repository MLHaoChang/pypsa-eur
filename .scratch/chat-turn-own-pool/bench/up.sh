#!/bin/bash
# up.sh PORT NAME LIMIT  (REPO env = checkout)
# Start smoke/stub_openai_endpoint.py with STUB_REPLY_DELAY_MS=6000 first. DB= a database URL (seed.py makes the sign-in).
# Postgres needs initdb -E UTF8 --locale=C.UTF-8, or psycopg returns bytes and SQLAlchemy fails.
B=$(cd $(dirname $0); pwd); D=$B/$2; mkdir -p $D/{home,app,projects,legacy,flat}; R=${REPO:-/home/user/pypsa-eur}
cd $R/pypsa-gui/backend
env -u DATABASE_URL -u ANTHROPIC_API_KEY HOME=$D/home PYTHONDONTWRITEBYTECODE=1 PYTHONPATH=$B:$R:$R/pypsa-gui/backend SAMPLES=$D/samples LIMIT=$3 \
 PYPSAGUI_APP_DATA_DIR=$D/app PYPSAGUI_PROJECTS_ROOT=$D/projects LEGACY_ROOT=$D/legacy FLAT_PROJECTS_ROOT=$D/flat DATABASE_URL=${DB:-sqlite:///$D/app/x.db} SECRET_KEY=bench-only-9f3a71c2d4e85b60 NO_PROXY=127.0.0.1,localhost \
 PYPSA_GUI_CHAT_MAX_TURNS_PER_USER=100 bash -c '/root/.venv-pypsa-gui/bin/python "$1/seed.py" && exec /root/.venv-pypsa-gui/bin/python -m uvicorn bench_app:app --host 127.0.0.1 --port "$2" --no-access-log' _ $B $1 > $D/server.log 2>&1 &
echo $! > $D/pid
for i in $(seq 90); do curl --noproxy '*' -sf -o /dev/null http://127.0.0.1:$1/api/health && exit 0; sleep 1; done; tail $D/server.log; exit 1
