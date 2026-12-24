# rt.sh <worktree> tests...
S=/tmp/claude-0/s/349824521385/scratchpad; cd $S/$1/pypsa-gui/backend; shift; export PYTHONPATH=$PWD:$PWD/../..
/root/.venv-pypsa-gui/bin/python -m pytest -q -p no:cacheprovider -W ignore "$@" 2>&1 | grep -E "^E  |^FAILED|^ERROR|passed|failed"
/root/.venv-pypsa-gui/bin/python -m ruff check services/solver/solve_rules.py services/workflow_tools.py | tail -3
