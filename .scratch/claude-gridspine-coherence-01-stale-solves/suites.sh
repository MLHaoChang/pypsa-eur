S=/tmp/claude-0/s/198618997912/scratchpad; R=/home/user/pypsa-eur; mkdir -p $S/su; rm -rf $S/suclaims; mkdir $S/suclaims
{ ls $R/pypsa-gui/backend/tests/test_gridspine_*.py | sed "s#.*/tests/#tests/#"; head -${N:-75} $S/suite-files.txt; } | awk '!x[$0]++' > $S/su/list
lane(){ cd $R/pypsa-gui/backend; while read f; do n=$(basename $f .py); mkdir $S/suclaims/$n 2>/dev/null || continue; timeout 900 python -m pytest -o cache_dir=$S/su/c$1 $f > $S/su/$n.txt 2>&1; echo "$? $f" >> $S/su/result; done < $S/su/list; }
rm -f $S/su/result; for i in 1 2 3; do lane $i & done
( cd $R; timeout 1800 python -m pytest -q $(grep -lE "run_study|year_study|drivers.study|dispatch_from_network" -r tests/gridspine --include=*.py) > $S/su/gridspine12.txt 2>&1; echo "$? gridspine12" >> $S/su/result; lane 4 ) & wait
grep -v "^0 " $S/su/result; wc -l < $S/su/result; tail -1 $S/su/gridspine12.txt
