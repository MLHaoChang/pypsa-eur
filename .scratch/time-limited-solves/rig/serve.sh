# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
# SPDX-License-Identifier: MIT
export PYPSAGUI_APP_DATA_DIR=/tmp/claude-0/s/985384511701/scratchpad/shots/data CORS_ALLOWED_ORIGINS=http://127.0.0.1:5180 PYTHONPATH=/tmp/claude-0/s/985384511701/scratchpad/tl/pypsa-gui/backend:/tmp/claude-0/s/985384511701/scratchpad/tl
cd /tmp/claude-0/s/985384511701/scratchpad/tl/pypsa-gui/backend && /root/.venv-pypsa-gui/bin/python -m uvicorn main:app --host 127.0.0.1 --port 8010 > /tmp/claude-0/s/985384511701/scratchpad/shots/backend.log 2>&1 &
cd /tmp/claude-0/s/985384511701/scratchpad/tl/pypsa-gui/frontend && PYPSA_GUI_API_ORIGIN=http://127.0.0.1:8010 node_modules/.bin/vite --config vite.shots-8010.config.ts > /tmp/claude-0/s/985384511701/scratchpad/shots/vite.log 2>&1 &
wait
