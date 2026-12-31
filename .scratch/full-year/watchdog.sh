#!/bin/bash
# Kills the real-starts (tag bin) run when memory runs short, so the other runs survive; logs its size.
S=/tmp/claude-0/s/352874391488/scratchpad
while true; do
  a=$(awk '/MemAvailable/{print int($2/1000)}' /proc/meminfo)
  if [ $a -lt 1500 ]; then
    for p in $(pgrep -f "^python -m pytest"); do
      if tr '\0' ' ' < /proc/$p/environ | grep -q "FY_TAG=bin"; then
        echo "watchdog: killed $p ($(tr '\0' ' ' < /proc/$p/environ | grep -o 'FY_TID=[a-z_0-9]*')) at $(ps -o rss= -p $p) kB, available $a MB, $(date -u +%H:%M)" >> $S/out/done.txt
        kill -9 $p
      fi
    done
  fi
  sleep 5
done
