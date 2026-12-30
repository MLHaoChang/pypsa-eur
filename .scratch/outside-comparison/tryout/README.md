# Try-out

`case.py` (case and allowed differences), `outside.py` (GLPK, OpenDSS; writes `outside.json`), `app.py` (the app's engine, compares), `result.txt`.

`outside.py` needs `swiglpk`, `opendssdirect.py`. `app.py` needs the app's Python environment; run `outside.py` from this folder.
Run with Python 3.12, pypsa 1.1.2, highspy 1.16.1, linopy 0.8.0, pandapower 3.1.2, pandas 2.3.3, not the locked pixi environment (not installed in that session).

## Changes after the outside figures were first committed (allowed differences unchanged)

- The app refuses an unlimited build size (`need finite p_nom_min < p_nom_max`), so both sides got a 10 MW ceiling on the diesel and the battery; none reaches it.
- `app.py` had left the slack generator's set-point blank in the power-flow step (the script's error, not the app's); it now passes the solved diesel dispatch.
