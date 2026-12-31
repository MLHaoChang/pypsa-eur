# Measuring scripts for the failure data (#3636)

Not part of the app or its tests. Each has the folder `/tmp/measure` written in; change it to your own. Copy the two `zz_` files to `pypsa-gui/backend/tests/` first and don't commit them there.

- `zz_m3.py`: the study of each template, as the app runs it. Set `M_TIDS`, `M_DRAWS=0`, `M_SEED=1` and `M_OUT` (with `{tid}`).
- `zz_tab.py`, started by `tab.sh <templates> <prefix> <worktree>`: the Reliability tab and both sizing searches. `rtabs.py <prefix>` shows the result.
- `gatecmp3.py <other mc.py>`: `store_gate` against another version, on random cases.
- `pilotlog.py`: pytest plugin that writes down each simulation of a harness pilot with its draws.
- `regen15.sh`: writes the generated files again.
