cd /home/user/pypsa-eur/pypsa-gui/backend
export PYPSAGUI_DEV=1 XDG_DATA_HOME=/tmp/claude-0/s/544671803912/scratchpad/rev-island/xdg PYTHONDONTWRITEBYTECODE=1 OMP_NUM_THREADS=1 TMPDIR=/tmp/claude-0/s/544671803912/scratchpad/rev-island
exec timeout ${T:-110} taskset -c 0,1 /root/.venv-pypsa-gui/bin/python "$@"
