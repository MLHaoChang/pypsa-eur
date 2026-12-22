S=/tmp/claude-0/s/560570305793/scratchpad; WT=$S/wt0; cd $WT/pypsa-gui/backend
one(){ i=$1; awk "NR%4==$i" $S/ids.txt > $S/ids$i; mapfile -t A < $S/ids$i; CC_REPO=$WT CC_OUT=$S/cov.$i PYTHONPATH=$WT:$WT/pypsa-gui/backend:$S/covlib OMP_NUM_THREADS=1 timeout 1500 python -m pytest -p covctx --durations=0 -vv -o cache_dir=$S/c$i "${A[@]}" > $S/cov$i.txt 2>&1; echo "$i exit $?"; }
{ one 0; one 2; } & { one 1; one 3; } & wait
