S=/tmp/claude-0/s/311573811944/scratchpad; export OMP_NUM_THREADS=1
for w in "$@"; do cd $S/$w/pypsa-gui/backend; PYTHONPATH=$PWD:$S/$w /root/.venv-pypsa-gui/bin/python tests/run_qa_drivers.py > $S/qaall_$w.txt 2>&1; echo "$w rc $?"; grep "^FAILED" $S/qaall_$w.txt; done
