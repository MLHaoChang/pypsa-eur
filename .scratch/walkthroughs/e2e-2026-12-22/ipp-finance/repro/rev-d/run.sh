cd /home/user/pypsa-eur/pypsa-gui/backend; export PYTHONDONTWRITEBYTECODE=1; unset ANTHROPIC_API_KEY ANTHROPIC_BASE_URL PROBE_ANTHROPIC_KEY
D=/tmp/claude-0/s/235147101268/scratchpad/rev-d
exec /root/.venv-pypsa-gui/bin/python -m pytest -p tests.conftest -p no:cacheprovider --rootdir=$D -c /home/user/pypsa-eur/pypsa-gui/backend/pytest.ini -s -q "$@"
