# one.sh <tag> <file> (cwd = backend)
S=/tmp/claude-0/s/349824521385/scratchpad; f=$2; o=$S/t-$1-$(basename $f).tmp
timeout 1800 /root/.venv-pypsa-gui/bin/python -m pytest -q -p no:cacheprovider -W ignore $f > $o 2>&1; r=$?
if [ $r = 0 ]; then echo $f >> $S/done$1.txt; rm -f "$o"; else echo "rc=$r $f"; grep -E "^(FAILED|E  )" $o | head -6 | cut -c1-220; fi
