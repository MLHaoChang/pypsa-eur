<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# 25 With an objective scale, the stored objective constant is too small

Status: ready-for-agent
Size: S
Review: GK A
Source: found while building issue 01 (2026-12-22)
Evidence: CONFIRMED: `recording_hub` of `pypsa-gui/backend/tests/test_saved_run_state.py`, solved and saved twice

## What

`_rescale_results_for_objective` multiplies `n._objective_constant` by `1/user_objective_scale` after a solve. Its comment says the constant is added before the scale is applied, but the solve writes it in EUR. So it is divided once too often.

| `user_objective_scale` | `_objective` | `_objective_constant` |
|---|---|---|
| 1 | 8,884.53 | 480 |
| 10 | 8,884.53 | 72 |

The same project costs EUR 408 less in `n.objective + n.objective_constant`. The 72 is not 48, so the constant kept from the solve before (`_baseline_objective_constant`) probably adds to it too. That part is not traced.

## Acceptance

- [ ] `_objective` and `_objective_constant` are the same at scale 1 and scale 10, with and without the curtailment wrapper, on a first solve and on a re-solve (red on master)

## Files

`pypsa-gui/backend/services/solver/objective.py` (`_rescale_results_for_objective`, the wrapper's baseline)
