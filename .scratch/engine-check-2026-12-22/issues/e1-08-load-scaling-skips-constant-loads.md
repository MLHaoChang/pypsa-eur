<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# E1-08: Load growth per period does not reach a load typed as one constant value

Status: needs-triage
Rank: B

A period factor scales loads that have a profile and silently skips loads with a single number.

**Reproduction.** Two 10 MW electrical loads, one with a profile and one constant; factor 1.5 in 2035. Run `PYTHONPATH=pypsa-gui/backend:. python .scratch/engine-check-2026-12-22/harness/e1_findings.py` (case e1-08).

| | |
|---|---|
| Engine | 25 MW in 2035 |
| Right | 30 MW |

Second route: hand sum. The behaviour is deliberate in code (`tests/test_adequacy_demand_basis.py`, case D4, keeps every engine equal to the solve), but the user is not told; the log says the factor was applied to "electrical".

**Who sees it.** Anyone who types a constant load and a growth factor.

**Line at fault** (under `pypsa-gui/`). `backend/services/adequacy/demand.py:44-51,76`

**Fix and test.** Scale constant loads in the shared helper so solve, reliability and margin stay equal; or at least name the skipped loads. Test: 30 MW here, and D4 rewritten.
