S=/tmp/claude-0/s/198618997912/scratchpad; cd /home/user/pypsa-eur/pypsa-gui/backend
for i in 0 1 2 3; do awk "NR%4==$i" $S/ids.txt > $S/ids$i; ( mapfile -t A < $S/ids$i; CC_REPO=/home/user/pypsa-eur CC_OUT=$S/cov.$i PYTHONPATH=$PYTHONPATH:$S/covlib timeout 900 python -m pytest -p covctx --durations=0 -vv -o cache_dir=$S/c$i "${A[@]}" > $S/cov$i.txt 2>&1; echo "$i exit $?" ) & done; wait
grep -h "^FAILED\|^ERROR\|passed" $S/cov?.txt
