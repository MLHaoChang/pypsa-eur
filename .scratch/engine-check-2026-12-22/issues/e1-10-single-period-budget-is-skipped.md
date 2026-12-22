<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# E1-10: An investment budget is skipped when no asset carries that build year

Status: needs-triage
Rank: D

On a single-period project the budget is not applied and only the solve log says so.

**Reproduction.** 4 MEUR budget, unit at 1 MEUR/MW. Run `PYTHONPATH=pypsa-gui/backend:. python .scratch/engine-check-2026-12-22/harness/e1_findings.py` (case e1-10).

| | |
|---|---|
| Engine | 10 MW built, status optimal |
| Right | 4 MW, or a refusal |

Second route: the same budget on a staged project builds 4 MW.

**Who sees it.** Rare: the budget field sits in the staged settings; a saved setting or the API can reach it.

**Line at fault** (under `pypsa-gui/`). `backend/services/solver/objective.py:55-92`

**Fix and test.** Refuse, or apply the budget to the one period. Test: the case above.
