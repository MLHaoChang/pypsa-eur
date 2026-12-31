#!/bin/bash
# case.sh <tid> <mode> <timeout_s> [K=V ...]   (FY_TAG=x among them names the files)
cd /home/user/pypsa-eur/pypsa-gui/backend
S=/tmp/claude-0/s/352874391488/scratchpad
tid=$1; mode=$2; to=$3; shift 3
tag=""; for kv in "$@"; do case $kv in FY_TAG=*) tag=".${kv#FY_TAG=}";; esac; done
t0=$(date +%s)
env FY_TID=$tid FY_MODE=$mode FY_OUT=$S/out "$@" timeout $to python -m pytest tests/test_zz_full_year_tmp.py -x -q -p no:cacheprovider > $S/out/$tid.$mode$tag.log 2>&1
echo "$tid $mode$tag exit $? after $(( $(date +%s) - t0 )) s" >> $S/out/done.txt
