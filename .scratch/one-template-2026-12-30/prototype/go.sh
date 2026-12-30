cd /tmp/claude-0/s/731654885884/scratchpad/tplpics; python3 up6.py && python3 addtests.py && [ -f addtests6.py ] && python3 addtests6.py; bash fchk2.sh 2>&1 | grep -v "node:internal" | head -${1:-14}
