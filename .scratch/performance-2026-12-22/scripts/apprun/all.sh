#!/bin/bash
# baseline over the six templates; bench.py takes the flock itself, per <=~10 min hold
cd "$(dirname "$0")"; PY=/home/user/pypsa-eur/.pixi/envs/test/bin/python
for t in ${T:-eh_microgrid eh_datacenter eh_h2_hub eh_microgrid_staged eh_datacenter_staged eh_h2_hub_staged}; do
  $PY -B bench.py $t "$@" > out/$t.log 2>&1
done; echo ALLDONE
