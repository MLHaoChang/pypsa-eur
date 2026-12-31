<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# E8-03 (A): converged exactly in the freeze round, the round-up is not in the cost and nothing says so

Status: done (#3096); merged 2026-12-22, checked against master 2026-12-30

**What is wrong.** With `reduce` off, a run that converges in round 2 (the default freeze round) reports the cost of the unrounded transformer beside the rounded size, without the warning the loop has for this case.

**Numbers.** Same campus as E8-01, `reduce` off: the loop solves 103.36 MVA, names 125 MVA and shows 78,572,083 EUR/yr, `warnings` empty. With 125 MVA in the objective the plan costs 80,590,177 EUR/yr: 2,018,093 more.

**Line at fault.** `sizing_loop.run_sizing_loop`: the freeze at `k == freeze_after` runs before the "nothing failing" break, so `unfrozen` is empty and the `library_in_cost` warning is skipped. Converging in round 1 does warn.

**Who sees it.** The comparison's cost column, only when `reduce` is off.

**Fix.** Judge from the state the last round was solved with (`last["frozen"]`), not from the table after the freeze. Test: converge at `freeze_after` with no `final_solve` and expect the warning.

## Comments

Built: `unfrozen` is read from the sizes the last round was solved with, so the warning shows.

The gatekeeper's GO on the plan (22 December 2026) set these conditions:

- **C4** With a capex budget and `reduce` off, never "converged" on the unrounded size; one closing solve at the rounded size. Without a budget the warning is enough. Test: a budget 103 MVA meets and 125 MVA does not.
