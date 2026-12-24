S=/tmp/perf/api; cd $S; PY=/home/user/pypsa-eur/.pixi/envs/test/bin/python
case $1 in
idle) ./serve.sh 8769 data5 1; for m in polls mix; do for n in 1 5 20 50; do $PY conc.py 8769 data5 $n 12 $m idle-$m p_eh_datacenter; done; done;;
solve) ./serve.sh 8769 data5 1; for n in 1 5 20 50; do $PY conc.py 8769 data5 $n 0 polls othersolve p_eh_datacenter p_eh_microgrid_staged; done; for n in 1 20 50; do $PY conc.py 8769 data5 $n 0 mix samesolve p_eh_microgrid_staged p_eh_microgrid_staged; done;;
multi) ./serve.sh 8769 data5 2; $PY multi.py 8769 data5;;
cold) cp -n out/dummy /dev/null 2>/dev/null; ./serve.sh 8769 data2 1; $PY cold.py 8769 data2 x_snap_8760; kill $(cat data2/pid); sleep 2; ./serve.sh 8769 data2 1; $PY cold2.py 8769; kill $(cat data2/pid); exit;;
esac
kill $(cat data5/pid)
