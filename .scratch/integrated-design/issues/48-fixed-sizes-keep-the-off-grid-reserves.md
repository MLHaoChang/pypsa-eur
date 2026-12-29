<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# 48 A solve with fixed sizes keeps the off-grid reserves

Status: ready for P0, after GK GridSpine has read it
Size: S, a PR of its own
Review: GK GridSpine (rows, checks), GK app (stored results out of date), UX (one sentence)
Blocked by: #3351 on master (it brings `HELD_ATTR`, the way to hold the rows on fixed sizes)
Needed before: 45 goes live

**Owner, FIXED-RESERVES-1 (29 December):** yes, where possible. A normal solve with all sizes fixed keeps the reserves for running without the grid. If they can't be kept, it runs as today and says so. The outage ranking keeps leaving them out. This replaces the choice of 12 October for the normal solve.

**Why:** the grid study reads the stored dispatch. On the data centre with all sizes fixed the UPS stands at 0 MWh, and the island check fails for it, although the site can hold 6.59 MWh at the same yearly cost (issue 47, step 0). A project is in that state after a design is taken into it (45). Then the integrated run and the project's own page would show two different answers for one design.

## What changes

`services/solver/island.py`, `dispatch_only`, and its caller in the live solve (`solver_service.py`):

| Solve | Today | Then |
|---|---|---|
| "sizing off" (`_fixed_design`) | rows skipped | held |
| nothing the rows can size is extendable | rows skipped | held |
| outage ranking and other operational re-solves (`_ic_operational`) | rows skipped | **as today** |
| island rules off in the project | no rows | as today |

1. Reuse #3351's way of holding the rows. No second one.
2. **Rows that can't be held:** an `IslandRefusal` for a row that the fixed sizes can't hold, or a solve that is infeasible with the rows. Then solve once more without them, exactly as today. Any other refusal (rolling horizon, SCOPF, a settings file that fails validation) stays a refusal, and time-out, stop and solver error don't lead to the second solve.
3. If the solve without the rows is infeasible too, the reserves weren't the cause: today's error, not the sentence of point 4.
4. The result carries which of the two it is, with the reason and the rows that could not be held where they are known. Every island result that reads this dispatch shows it beside its figure: "These sizes can't keep the reserves for running without the grid. The hours shown are run without them." Final words: UX.
5. `n.meta`'s reserve record agrees with the dispatch: written when held, removed when not.
6. Linearised unit commitment in a fixed-size run stays as it is, in both solves.
7. **Stored results that change read out of date:** rules on and all sizes fixed. Other results stay valid; a result with a size left free must not change by a digit.

## Tests, each with a mutant that fails it

- Data centre, 4 generators, second transformer, all sizes fixed, through the live solve: UPS at 6.59 MWh, yearly cost unchanged at EUR 47.174 million, stored energy check passes. Mutant: rows skipped.
- The same design in the integrated run and in the live solve: same rows held, same yearly cost, same verdict of the island check. The hourly dispatch may differ until PR 0 of issue 47 reaches the live solve too: compare the verdicts that rest on the rows.
- The data centre as it is today (can't hold the rows): solves as today, and says so. Mutant: the sentence is missing.
- Infeasible with and without the rows: today's error. Mutant: the reserves are blamed.
- Outage ranking on the template: same result as before, to the last digit. Mutant: rows held there.
- Stopped during the first solve: no second solve.
- One stored result with fixed sizes reads out of date; one with a free size doesn't.
- "Sizing off" and "nothing extendable" each have a test of their own.

**In the same PR:** the docstring of `island.py` ("Dispatch-only solves skip the rows") and the same paragraph in `docs/superpowers/plans/2026-10-07-campus-island-operation.md`; the wording stands on this branch.

**Not in it:** room on the import and equal sharing between engines (PR 0 of issue 47); the templates' own settings (MG-REPAIR-1).
