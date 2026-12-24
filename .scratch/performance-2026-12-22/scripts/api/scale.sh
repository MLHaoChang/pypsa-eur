#!/bin/bash
# usage: scale.sh PROJECT... : one fresh server per project
S=/tmp/perf/api; cd $S
for p in "$@"; do ./serve.sh 8766 data2 1 >/dev/null; timeout 560 /home/user/pypsa-eur/.pixi/envs/test/bin/python scale.py 8766 data2 $p; kill $(cat data2/pid); sleep 3; done
