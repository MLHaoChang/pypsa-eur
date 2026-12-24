cd /home/user/pypsa-eur/pypsa-gui/backend
PYTHONDONTWRITEBYTECODE=1 PYTHONPATH=.:/tmp/claude-0/s/235147101268/scratchpad/rev-b timeout 580 /root/.venv-pypsa-gui/bin/python -m pytest -p tests.conftest -p no:cacheprovider -s -q --rootdir=/tmp/claude-0/s/235147101268/scratchpad/rev-b "$@" 2>&1
