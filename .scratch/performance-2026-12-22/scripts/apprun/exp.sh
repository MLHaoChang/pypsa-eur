#!/bin/bash
cd "$(dirname "$0")"; PY=/home/user/pypsa-eur/.pixi/envs/test/bin/python
r(){ t=$1; tag=$2; shift 2; $PY -B bench.py $t --tag $tag "$@" > out/$tag.$t.log 2>&1; echo $t $tag; }










r eh_microgrid_staged direct --patch direct --stages solve --lphash
r eh_datacenter_staged direct0 --stages solve --lphash
r eh_datacenter_staged direct --patch direct --stages solve --lphash
r eh_microgrid_staged digest --patch digest
r eh_microgrid_staged yaml --patch yaml
r eh_microgrid_staged island --patch island
r eh_datacenter_staged b2
r eh_datacenter_staged all --patch rows,digest,yaml,island
r eh_microgrid_staged all --patch rows,digest,yaml,island
r eh_h2_hub_staged b2
r eh_h2_hub_staged all --patch rows,digest,yaml,island
echo EXPDONE
