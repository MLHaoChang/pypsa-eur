# check.sh <worktree> <branch> <push|nopush> <extra tests...>: prepush + extra tests; pushes only when both pass
W=$1 B=$2 P=$3; shift 3; set -o pipefail; S=/tmp/claude-0/s/269909315304/scratchpad
cd $W; export PYTHONPATH=$W:$W/pypsa-gui/backend
r=0; if [ -z "$SKIP_PREPUSH" ]; then scripts/coord/prepush.sh 2>&1 | cut -c1-200 | tail -24; r=$?; fi
(cd pypsa-gui/frontend; npx vitest run src/uiCopyGuard.test.ts >$S/guard.log 2>&1) || { echo "COPY GUARD RED"; r=1; }
cd pypsa-gui/backend; python -m pytest -q --tb=short -p no:cacheprovider "$@" > $S/check-$(basename $W).log 2>&1; t=$?
grep "^FAILED\|^ERROR" $S/check-$(basename $W).log | cut -c1-220 | head -20; echo "prepush=$r extra=$t"
if [ $r = 0 ] && [ $t = 0 ] && [ $P = push ]; then git push -u origin $B 2>&1 | tail -2; else echo "NOT PUSHED"; fi
