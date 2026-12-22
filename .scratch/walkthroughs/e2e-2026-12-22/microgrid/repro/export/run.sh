#!/bin/bash
S=/tmp/claude-0/s/544671803912/scratchpad/rev-export
export PYPSAGUI_DEV=1 XDG_DATA_HOME=$S/xdg TMPDIR=$S/tmp OMP_NUM_THREADS=1 PYTHONDONTWRITEBYTECODE=1
mkdir -p $S/xdg $S/tmp
cd /home/user/pypsa-eur/pypsa-gui/backend
exec nice taskset -c 0 timeout ${T:-300} /root/.venv-pypsa-gui/bin/python -m pytest -c pytest.ini --rootdir=. -p no:cacheprovider -p tests.conftest -s "$@"
