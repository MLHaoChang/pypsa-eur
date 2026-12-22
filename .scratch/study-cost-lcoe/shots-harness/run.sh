#!/usr/bin/env bash
# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
# SPDX-License-Identifier: MIT
# Shots of PR 3060. Real studies (seed.mjs, about 5 min) for 4-*; 3-* mock the answers in shoot.mjs;
# 5-* reopen the data centre as a project saved before the PR (old.py). ONLY=<project> seeds one.
#   SHOTS_DIR=<scratch dir> .scratch/study-cost-lcoe/shots-harness/run.sh [seed|noseed] [name prefix]
set -euo pipefail
here=$(cd "$(dirname "$0")" && pwd); fe=$here/../../../pypsa-gui/frontend; py=${PYTHON:-/root/.venv-pypsa-gui/bin/python}
export SHOTS_DIR NODE_PATH=$(npm root -g) PYPSAGUI_APP_DATA_DIR=$SHOTS_DIR/data PROJECTS_ROOT=$SHOTS_DIR/data/projects; mkdir -p "$SHOTS_DIR/data" "$SHOTS_DIR/shots"; rm -f "$SHOTS_DIR/login.json"
cleanup() { kill $(jobs -p) 2>/dev/null || true; rm -f "$fe"/{vite.shots-8010.config.ts,shots3060.tmp.html,.shots3060.vite.mjs} "$fe/src/.shots3060.tmp.tsx"; }
trap cleanup EXIT
cp "$here/../../grid-compliance/shots/vite.shots-8010.config.ts" "$fe/"; cp "$here/vite.mjs" "$fe/.shots3060.vite.mjs"; cp "$here/harness.tsx" "$fe/src/.shots3060.tmp.tsx"
echo '<!doctype html><html><body class="bg-bg text-text"><div id="root"></div><script type="module" src="/src/.shots3060.tmp.tsx"></script></body></html>' > "$fe/shots3060.tmp.html"
(cd "$fe/../backend" && PYPSAGUI_DEV=1 CORS_ALLOWED_ORIGINS=http://127.0.0.1:5180 exec "$py" -m uvicorn main:app --host 127.0.0.1 --port 8010 >"$SHOTS_DIR/backend.log" 2>&1) &
(cd "$fe" && exec npx vite --config vite.shots-8010.config.ts >"$SHOTS_DIR/vite.log" 2>&1) &
(cd "$fe" && exec node .shots3060.vite.mjs >"$SHOTS_DIR/vite2.log" 2>&1) &
for _ in $(seq 60); do curl -sf -o /dev/null http://127.0.0.1:8010/api/health && curl -sf -o /dev/null http://127.0.0.1:5181/shots3060.tmp.html && break; sleep 1; done
[ "${1:-seed}" = noseed ] || node "$here/seed.mjs"
[ "${2:-}" = 5- ] || node "$here/shoot.mjs" ${2:-}
"$py" "$here/old.py" "$SHOTS_DIR/data"; node "$here/shoot.mjs" 5-
