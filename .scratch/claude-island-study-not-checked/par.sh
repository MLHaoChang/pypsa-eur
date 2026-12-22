#!/bin/bash
# par.sh <new outdir> <pytest args>...: each argument is one pytest run, 3 at a time
out=$1; shift
mkdir "$out" || exit 1
cd /home/user/pypsa-eur/pypsa-gui/backend || exit 1
export PYTHONPATH=/home/user/pypsa-eur OMP_NUM_THREADS=1 OUT="$out"
one() {
  local n; n=$(printf '%s' "$1" | tr -c 'A-Za-z0-9_' _ | cut -c1-80)
  eval "/root/.venv-pypsa-gui/bin/python -m pytest -W ignore $1" > "$OUT/$n" 2>&1
}
export -f one
printf '%s\0' "$@" | xargs -0 -P 3 -I{} bash -c 'one "$1"' _ {}
for f in "$out"/*; do
  echo "$(basename "$f"): $(tail -n1 "$f")"
  grep -E '^(FAILED|ERROR|E   )' "$f" | cut -c1-260 | head -14
done
echo ALLDONE
