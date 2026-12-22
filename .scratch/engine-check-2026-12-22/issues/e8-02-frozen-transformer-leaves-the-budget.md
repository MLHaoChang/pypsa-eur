<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# E8-02 (A): a plan over the capex budget reads converged once the transformer is frozen

Status: needs-triage

**What is wrong.** The capex budget counts only extendable assets, so freezing the transformer frees its share of the budget and the loop accepts a plan the project cannot pay for.

**Numbers.** The same campus, two hours weighted to a year, `reduce` off, `freeze_after=1`, budget 198,271,073 EUR for period 0. The loop ends "converged". The budget row reads 65,338,346 EUR in the last round. With the 125 MVA transformer (1,428,571 EUR/MVA upfront, `objective.budget_coefficient`) the plan costs 243,909,774 EUR: 123 % of the budget. In round 1, with the transformer still extendable at 104.0 MVA, the same row reads 194,383,405 EUR, so it did count the transformer then.

**Who sees it.** The verdict of the design-intent comparison, for a project with a capex budget.

**Line at fault.** `sizing_loop_runner._freeze` with `solver/objective._wrap_with_capex_budget` (extendable assets only). `test_the_project_capex_budget_binds_inside_the_loop` misses it: its budget is set to 0.9 x the last round's row, which already lacks the transformer.

**Fix.** As E8-01: freeze by equal bounds, not by switching extendable off (with `p_nom` at its original value, since the budget counts the build above `p_nom`). Test: the budget above must end `failed`.
