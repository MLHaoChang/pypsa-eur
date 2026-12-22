<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# E1-09: A ramp limit ties the first hour of a period to the last hour of the period before

Status: needs-triage
Rank: A

Plant with a ramp limit starts 2035 from its last output in 2030, so it cannot reach its level in time.

**Reproduction.** 50 MW unit with a 10 %/h ramp limit; load 10 MW in 2030 and 40 MW in 2035, 4 hours each. Run `PYTHONPATH=pypsa-gui/backend:. python .scratch/engine-check-2026-12-22/harness/e1_findings.py` (case e1-09).

| | |
|---|---|
| Engine | 33 507 000 EUR; output in 2035 is 15, 20, 25, 30 MW |
| Right | 4 380 000 EUR; 40 MW throughout |

Second route: solving each period alone gives 876 000 + 3 504 000 EUR.

**Who sees it.** Staged projects with ramp-limited plant. The effect fades with longer periods. `eh_ammonia_staged` has such a unit (20 %/h); its size of the effect was not measured.

**Line at fault** (under `pypsa-gui/`). PyPSA ramp constraints, called from `backend/services/solver_service.py:1550`; no correction in the app

**Fix and test.** Drop the ramp rows of the first hour of each later period in the wrapped constraints. Test: the case above.
