<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# E8-31 (B): the status bar shows the old plan's cost after a loop has kept its own

Status: needs-triage

**What is wrong.** The reserve-margin loop can keep its result: it writes the margin to the settings and solves the project again. The network then holds the new plan. The run's cost in the status bar is still the one from before the loop. Nothing marks it as old. `coupling_loop_runner.py` closes in the same way, but its case here ended without a plan to keep, so that one is read, not run.

**Numbers** (`harness/e8_kept_plan_cost.py`, through the app):

| | Status bar | Economics tab |
|---|---|---|
| Before the loop | 26,280 EUR | 26,280 EUR |
| **After the loop kept its plan** | **26,280 EUR** | 72,533 EUR |
| After solving again by hand | 72,533 EUR | 72,533 EUR |

The loop's own table also gives 72,533 EUR.

**Line at fault.** `margin_loop_runner.py` and `coupling_loop_runner.py`, `_restore_closing`: they call `run_simulation` directly and never set the run's cost, which a normal run does with `_compute_run_objective`.

**Fix.** Set the cost in the closing solve, or clear it. Test: the table above.
