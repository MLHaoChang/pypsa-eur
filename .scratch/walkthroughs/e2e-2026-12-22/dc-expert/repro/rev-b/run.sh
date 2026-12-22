#!/bin/bash
cd /home/user/pypsa-eur/pypsa-gui/backend
export PYTHONDONTWRITEBYTECODE=1 PYTHONPATH=/home/user/pypsa-eur:/home/user/pypsa-eur/pypsa-gui/backend
exec /root/.venv-pypsa-gui/bin/python -m pytest -p no:cacheprovider -c /home/user/pypsa-eur/pypsa-gui/backend/pytest.ini -q -s $(for a in "$@"; do case $a in *.py*) echo /tmp/claude-0/s/557824004393/scratchpad/rev-b/$a;; *) echo $a;; esac; done)
