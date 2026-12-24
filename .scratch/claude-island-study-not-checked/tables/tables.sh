# argv: backend, tag
S=/tmp/claude-0/s/005011417913/scratchpad
for t in eh_datacenter eh_h2_hub eh_microgrid eh_datacenter_staged eh_h2_hub_staged eh_microgrid_staged; do echo "$t shipped"; done > $S/jobs
for t in eh_datacenter eh_h2_hub eh_microgrid; do echo "$t fixed"; done >> $S/jobs
cd $1 && xargs -P 3 -L 1 sh -c 'OMP_NUM_THREADS=1 timeout 900 python3 '$S'/table.py . $0 '$S/$2'-$0-$1.json $1 > '$S/$2'-$0-$1.log 2>&1; echo "$0 $1 exit $?"' < $S/jobs
