<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# E8-38 (D): two grid searches stop at a fixed number of MW

Status: needs-triage

Both return the lower end of their bracket, so the error is on the safe side. `harness/e8_small_grid_limits.py`, one site at several sizes, so every row should match:

| Voltage collapse, planned load | App, per 100 MW planned | Closed form |
|---|---|---|
| 100 MW | 378.2 | 378.2 |
| 1 MW | 375.0 | 378.2 |
| 0.1 MW | 360.0 | 378.2 |

| Connection capacity | App |
|---|---|
| Site scale 1 | 61.9 MW |
| Site scale 0.1 | 5.6 MW |
| Site scale 0.01 | **0 MW**, about 0.62 expected |

The app runs the second search only on the built-in transmission grid, so no user meets the last row today.

**Lines.** `tol_mw = 0.1` in `gridspine/static/voltage_stability.py`; `tol_mw = 1.0` in `gridspine/static/capacity.py`.

**Fix.** Take both as a share of the planned load or of the first bracket.
