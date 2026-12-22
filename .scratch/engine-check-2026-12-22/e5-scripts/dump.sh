#!/bin/bash
S=/tmp/e5; B=$S/e5/pypsa-gui/backend; cd $B
export OMP_NUM_THREADS=1 PYTHONPATH=$B:$S/e5 TID=$1 OUT=$S/e5n/out/${2:-$1}.pkl
/root/.venv-pypsa-gui/bin/python -m pytest -q -p no:cacheprovider -p tests.conftest --rootdir=$B -c pytest.ini $S/e5n/dump.py > $S/e5n/out/${2:-$1}.log 2>&1; echo "${2:-$1} rc=$?"
