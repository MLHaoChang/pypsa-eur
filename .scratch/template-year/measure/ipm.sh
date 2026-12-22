O='{"solver_options":{"solver":"ipm"}}'
for t in "$@"; do timeout 7000 /root/.venv-pypsa-gui/bin/python $OUT/yr.py $t year "$O" > $OUT/$t.year.ipm.out 2>&1; done
