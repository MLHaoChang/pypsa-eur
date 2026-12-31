#!/bin/bash
# shard16.sh <worktree> <outfile> <tests...>; HIGHS16: a folder with highspy 1.16.1 (pip install --target)
w=$1; o=$2; shift 2; cd "$w/pypsa-gui/backend"
PYTHONPATH=$HIGHS16:$w/pypsa-gui/backend:$w OMP_NUM_THREADS=1 python -m pytest -q -p no:randomly "$@" > "$o" 2>&1; echo "exit $?" >> "$o"
