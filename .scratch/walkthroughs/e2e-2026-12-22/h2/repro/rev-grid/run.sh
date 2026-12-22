cd /tmp/claude-0/s/285990941961/scratchpad/rev-grid
for t in $2; do TID=$t timeout 2400 python -m pytest -p no:cacheprovider -s -q $PWD/$1 --rootdir $PWD -c /dev/null > ${1%.py}_$t.log 2>&1 & done; wait
