cd /home/user/pypsa-eur/pypsa-gui/backend
export PYTHONPATH=/tmp/claude-0/s/544671803912/scratchpad/rev-island:.:/home/user/pypsa-eur
exec bash /tmp/claude-0/s/544671803912/scratchpad/rev-island/run.sh -m pytest -p no:cacheprovider -p tests.conftest --rootdir=/tmp/claude-0/s/544671803912/scratchpad/rev-island -q -s "$@"
