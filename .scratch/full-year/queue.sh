#!/bin/bash
# queue.sh <file> <parallel>: runs each line of <file> as case.sh arguments
S=/tmp/claude-0/s/352874391488/scratchpad
grep -v '^#' "$1" | grep . | xargs -P "$2" -L 1 $S/case.sh
echo "queue $1 finished $(date -u +%H:%M)" >> $S/out/done.txt
