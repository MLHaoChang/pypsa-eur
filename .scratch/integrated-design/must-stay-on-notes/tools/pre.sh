# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
#
# SPDX-License-Identifier: MIT
# pre.sh <worktree> <base>
S=/tmp/claude-0/s/229233188968/scratchpad; cd /home/user/$1; export PATH=/root/.venv-pypsa-gui/bin:$PATH PYTHONPATH=/home/user/$1/pypsa-gui/backend:/home/user/$1
N=pypsa-gui/frontend/node_modules; [ -e $N ] || { ln -s /home/user/pypsa-eur/$N $N; L=1; }
bash scripts/coord/prepush.sh $2 > $S/pre-$1.out 2>&1; echo "exit $?"; [ -n "$L" ] && rm $N
grep -E "^(PASS|FAIL|CUT|SKIP)|^FAILED" $S/pre-$1.out | cut -c1-200
cd pypsa-gui/backend; python -m pytest -p no:warnings -p no:cacheprovider tests/test_packaging_requirements.py tests/test_hourly_assumption_audit.py tests/test_lc06_d21_reports.py 2>&1 | tail -2
python tests/run_qa_drivers.py > $S/qa-$1.out 2>&1; echo "qa $?"; tail -3 $S/qa-$1.out; git -C /home/user/$1 status --short | head
