#!/bin/bash
# usage: run.sh test_x.py  (from anywhere)
D=$(cd "$(dirname "$0")" && pwd)
export B=$D; cd /home/user/pypsa-eur/pypsa-gui/backend; export PYTHONDONTWRITEBYTECODE=1 PYTHONPATH=$D:$PWD:/home/user/pypsa-eur
timeout 590 /root/.venv-pypsa-gui/bin/python -m pytest -p tests.conftest -p no:cacheprovider -p no:logging --rootdir=$D -c /dev/null -q -s -W ignore $D/$1 > $D/${1%.py}.out 2>&1
grep -vE "numba|Probably the exec|slow execution|massive speedup|^Running HiGHS|^WARNING|^INFO" $D/${1%.py}.out
