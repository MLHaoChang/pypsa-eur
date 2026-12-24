# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
#
# SPDX-License-Identifier: MIT
# groups.sh <worktree> <workers>: every reliability test file, 8 per process; finished groups are skipped when started again
S=/tmp/claude-0/s/229233188968/scratchpad; W=$1; D=$S/g-$W; mkdir -p $D; cd /home/user/$W/pypsa-gui/backend; export PYTHONPATH=.:/home/user/$W OMP_NUM_THREADS=1
[ -e $D/list ] || { grep -lE "adequacy|eh_study|energy_hub|integrated_design|reliab|margin_loop|lole|coupling|harness_run|run_profile|copt" tests/test_*.py | sort > $D/list; split -l 8 -d -a 3 $D/list $D/f; }
ls $D | grep -E "^f[0-9]+$" | xargs -P $2 -I{} sh -c '[ -e '$D'/{}.done ] || { /root/.venv-pypsa-gui/bin/python -m pytest -p no:warnings -p no:cacheprovider -o addopts= -q $(cat '$D'/{}) > '$D'/{}.out 2>&1; echo $? > '$D'/{}.done; }'
echo "groups $(ls $D/f???.done | wc -l) of $(ls $D | grep -cE '^f[0-9]+$')"; grep -hE "^FAILED|^ERROR " $D/*.out | cut -c1-220; grep -hE " passed" $D/*.out | grep -oE "[0-9]+ passed" | awk '{s+=$1} END{print s" passed"}'
