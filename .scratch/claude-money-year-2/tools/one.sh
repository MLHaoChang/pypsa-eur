#!/bin/bash
# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
#
# SPDX-License-Identifier: MIT
# one.sh <tree> <label> <tid>
B=$1/pypsa-gui/backend; cd $B; export PYTHONPATH=$B:$1 TID=$3 OUT=/tmp/claude-0/s/103869748011/scratchpad/m/out/$2-$3.json
/root/.venv-pypsa-gui/bin/python -m pytest -q -p no:cacheprovider -p tests.conftest --rootdir=$B -c pytest.ini /tmp/claude-0/s/103869748011/scratchpad/m/measure.py > ${OUT%.json}.log 2>&1; echo "$2 $3 rc=$?"
