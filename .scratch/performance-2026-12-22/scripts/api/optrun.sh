S=/tmp/perf/api; cd $S
./serve.sh 8768 data3 1 opt:app && /home/user/pypsa-eur/.pixi/envs/test/bin/python optbench.py 8768 data3 p_eh_datacenter p_eh_h2_hub_staged; kill $(cat data3/pid)
