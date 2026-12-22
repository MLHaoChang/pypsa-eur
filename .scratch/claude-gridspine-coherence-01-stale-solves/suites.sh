S=/tmp/claude-0/s/560570305793/scratchpad; WT=$S/wt2; mkdir -p $S/su; rm -rf $S/suclaims $S/su/*; mkdir $S/suclaims
{ ls $WT/pypsa-gui/backend/tests/test_gridspine_*.py | sed "s#.*/tests/#tests/#"; head -75 $S/suite-files.txt; } | awk '!x[$0]++' > $S/su/list
export OMP_NUM_THREADS=1
lane(){ cd $WT/pypsa-gui/backend; while read f; do n=$(basename $f .py); [ -f $f ] || { echo "MISSING $f" >> $S/su/result; continue; }; mkdir $S/suclaims/$n 2>/dev/null || continue; PYTHONPATH=$WT:$WT/pypsa-gui/backend timeout 1200 python -m pytest -o cache_dir=$S/su/c$1 $f > $S/su/$n.txt 2>&1; echo "$? $f" >> $S/su/result; done < $S/su/list; }
lane 1 & lane 2 & wait
grep -v "^0 " $S/su/result; wc -l < $S/su/result
