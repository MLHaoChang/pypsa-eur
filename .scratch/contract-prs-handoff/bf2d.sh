#!/bin/bash
B=/tmp/claude-0/s/311573811944/scratchpad/bf2/pypsa-gui/backend; cd $B
export OMP_NUM_THREADS=1 PYTHONPATH=$B:/tmp/claude-0/s/311573811944/scratchpad/bf2 TID=$1 OUT=/tmp/claude-0/s/311573811944/scratchpad/bf2out/$1.pkl
/root/.venv-pypsa-gui/bin/python -m pytest -q -p no:cacheprovider -p tests.conftest --rootdir=$B -c pytest.ini /tmp/claude-0/s/311573811944/scratchpad/e5n/dump.py > /tmp/claude-0/s/311573811944/scratchpad/bf2out/$1.log 2>&1; echo "$1 rc=$?"
