#!/bin/bash
# usage: serve.sh PORT DATADIR [WORKERS] [APP] ; prints pid, waits for health
S=/tmp/perf/api
PORT=$1; D=$S/$2; W=${3:-1}; APP=${4:-main:app}
mkdir -p $D/home $D/projects $D/legacy $D/flat
cd /home/user/pypsa-eur/pypsa-gui/backend
env -u DATABASE_URL -u ANTHROPIC_API_KEY HOME=$D/home PYTHONDONTWRITEBYTECODE=1 PYTHONPATH=$S \
 PYPSAGUI_APP_DATA_DIR=$D/app PYPSAGUI_PROJECTS_ROOT=$D/projects LEGACY_ROOT=$D/legacy FLAT_PROJECTS_ROOT=$D/flat \
 SECRET_KEY=bench-only-9f3a71c2d4e85b60 $EXTRA_ENV \
 nohup /home/user/pypsa-eur/.pixi/envs/test/bin/python -m uvicorn $APP --host 127.0.0.1 --port $PORT --workers $W --no-access-log > $D/server.log 2>&1 &
echo $! > $D/pid
for i in $(seq 120); do curl -sf -o /dev/null http://127.0.0.1:$PORT/api/health && { echo "up pid $(cat $D/pid)"; exit 0; }; sleep 1; done
echo FAILED; tail $D/server.log; exit 1
