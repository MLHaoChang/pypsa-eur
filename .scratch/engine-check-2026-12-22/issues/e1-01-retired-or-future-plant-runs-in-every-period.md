<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# E1-01: Plant that has retired, or is not built yet, supplies power in every period

Status: needs-triage
Rank: A

On a staged project a plant whose typed years never touch a period is moved to the first period and runs throughout.

**Reproduction.** A 20 EUR/MWh unit built in 2000 with a 20-year life beside a 100 EUR/MWh unit, periods 2030 and 2035. Same result for a unit with build year 2040. Run `PYTHONPATH=pypsa-gui/backend:. python .scratch/engine-check-2026-12-22/harness/e1_findings.py` (case e1-01).

| | |
|---|---|
| Engine | 17 520 000 EUR |
| Right | 87 600 000 EUR (10 MW x 87 600 h x 100 EUR/MWh) |

Second route: the app's own validation calls these assets "already retired in every period" and "will never be built", and the reliability engine leaves them out.

**Who sees it.** Anyone with existing plant and typed build years on a staged project. The only trace is a line in the solve log.

**Line at fault** (under `pypsa-gui/`). `backend/services/solver/assumptions.py`, step 6 "Multi-period activity guard" (from line 1400; log line 1495)

**Fix and test.** Move the build year only when it was never typed (0 or empty). Test: both cases above cost 87 600 000 EUR; an asset with build year 0 still runs.
