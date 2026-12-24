# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
# SPDX-License-Identifier: MIT
# up.sh <worktree>: reseed and restart the backend and vite of the shots on that worktree
W=$1; D=/tmp/t/shots/data-$(basename $W)
for f in be vite; do [ -f $f.pid ] && pkill -TERM -s $(cat $f.pid) 2>/dev/null; done; sleep 1
[ -n "$KEEP" ] || rm -rf $D; mkdir -p $D; export PYPSAGUI_APP_DATA_DIR=$D
[ -n "$KEEP" ] || timeout 100 /root/.venv-pypsa-gui/bin/python seed.py $W > seed.log 2>&1; echo seed $?
export PYTHONPATH=$W/pypsa-gui/backend:$W
cp /home/user/pypsa-eur/.scratch/grid-compliance/shots/vite.shots-8010.config.ts $W/pypsa-gui/frontend/
cd $W/pypsa-gui/backend; CORS_ALLOWED_ORIGINS=http://127.0.0.1:5180 setsid bash -c 'echo $$ > /tmp/t/shots/be.pid; exec /root/.venv-pypsa-gui/bin/python -m uvicorn main:app --host 127.0.0.1 --port 8010 >/tmp/t/shots/be.log 2>&1' </dev/null &
cd $W/pypsa-gui/frontend; PYPSA_GUI_API_ORIGIN=http://127.0.0.1:8010 setsid bash -c 'echo $$ > /tmp/t/shots/vite.pid; exec npx vite --config vite.shots-8010.config.ts >/tmp/t/shots/vite.log 2>&1' </dev/null &
for i in $(seq 1 25); do curl -sf -o /dev/null http://127.0.0.1:8010/api/health && curl -sf -o /dev/null http://127.0.0.1:5180/ && break; sleep 1; done; echo up $i
