#!/bin/bash
S=/tmp/claude-0/s/544671803912/scratchpad/rev-reliab
cd /home/user/pypsa-eur/pypsa-gui/backend
export PYPSAGUI_DEV=1 XDG_DATA_HOME=$S/xdg PYTHONDONTWRITEBYTECODE=1 OMP_NUM_THREADS=1 OPENBLAS_NUM_THREADS=1 PYTHONPATH=$S:.${GS-:/home/user/pypsa-eur} TMPDIR=$S/tmp GRIDSPINE_WORKERS=1
mkdir -p $TMPDIR
nice taskset -c 3 timeout ${T:-400} /root/.venv-pypsa-gui/bin/python -m pytest -p tests.conftest -p no:cacheprovider -c pytest.ini --rootdir=. -s -q "$@" 2>&1 | grep -E "^\[|^study|Error|assert|passed|failed|^E  |^>>" | cut -c1-3500 | tail -${L:-80}
