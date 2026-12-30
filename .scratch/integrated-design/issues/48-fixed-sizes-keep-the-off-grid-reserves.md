<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# 48 A solve with fixed sizes keeps the off-grid reserves

Status: GO from GK GridSpine (29 December, on 78136f99d6); its conditions are in the text. Ready for P0 after #3351
Size: S to M, a PR of its own
Review: GK GridSpine (rows, checks), GK app (stored results out of date), UX (one sentence)
Blocked by: #3351 on master (it brings `HELD_ATTR`, the way to hold the rows on fixed sizes)
Needed before: 45 goes live

**Owner, FIXED-RESERVES-1 (29 December):** yes, where possible. A normal solve with all sizes fixed keeps the reserves for running without the grid. If they can't be kept, it runs as today and says so. The outage ranking keeps leaving them out. This replaces the choice of 12 October for the normal solve.

**Why:** the grid study reads the stored dispatch. On the data centre with all sizes fixed the UPS stands at 0 MWh, and the island check fails for it, although the site can hold 6.59 MWh at the same yearly cost (issue 47, step 0). A project is in that state after a design is taken into it (45). Then the integrated run and the project's own page would show two different answers for one design.

**30 December:** 45 went live before this issue. #3541 closes the gap and goes first. Only if its reviews are not through on 30 December, 16:00Z, does a small PR come before it, words only: the list and page of "Use this design", the solve's result and the campus island verdict say that the reserves are not held. **GK GridSpine, 30 December:** with the reserves not held, not known or switched off, and no "ups_bridged", an entry in `unjudged`: "not checked whether the site can run without the grid for the <x> h asked", with the fuel store where `fuel_autonomy_h` is entered. So no plain "pass". The check itself is issue 50.

## What changes

`services/solver/island.py`, `dispatch_only`, and its caller in the live solve (`solver_service.py`):

| Solve | Today | Then |
|---|---|---|
| "sizing off" (`_fixed_design`) | rows skipped | held |
| nothing the rows can size is extendable | rows skipped | held |
| outage ranking and other operational re-solves (`_ic_operational`) | rows skipped | **as today** |
| island rules off in the project | no rows | as today |

1. Reuse #3351's way of holding the rows. No second one.
2. **Three ways the rows can't be held,** each leads to one more solve without them, exactly as today:
   - an `IslandRefusal` for a row that the fixed sizes can't hold, told apart by an error type or a field, not by its text;
   - infeasible with the rows; "infeasible or unbounded" counts as infeasible;
   - the solve with the rows ends "optimal" but cuts load, in a project with load shedding. Serves the second solve more load, it is kept, with the sentence of point 4. Cuts it as much, the reserves weren't the cause.
   Any other refusal (rolling horizon, SCOPF, a settings file that fails validation) stays a refusal. Frequency limits that don't lie around the site's frequency (47.5 to 51.5 Hz at 60 Hz) are a settings error: solve as today and name that reason, not the sizes (`other_frequency` in #3351 has the test). Time-out, stop and solver error lead to no second solve; the message of a time-out says that the reserves were held and where to switch them off.
3. If the solve without the rows is infeasible too, the reserves weren't the cause: today's error, not the sentence of point 4.
4. The result carries which of the two it is, with the reason and the rows that could not be held where they are known; the list is called incomplete, since a refusal stops at the first one. All rows are dropped together. Every island result that reads this dispatch shows it beside its figure: "These sizes can't keep the reserves for running without the grid. The hours shown are run without them." Final words: UX.
5. `n.meta`'s reserve record agrees with the dispatch: written when held, removed when not.
6. Linearised unit commitment in a fixed-size run stays as it is, in both solves.
7. **Stored results that change read out of date:** rules on and all sizes fixed. Other results stay valid; a result with a size left free must not change by a digit.

8. **A network that already carries `HELD_ATTR`** (the integrated run) handles its own second solve; the live solve adds none inside it.
9. **The mark of point 4 travels with the saved network** to the campus study, which reads it in another process, and stands in its island check, stored-energy check and loss-of-one-unit check. No mark (older file): "not known whether the reserves were held", never silence. The mark goes with the dispatch: a later solve with a free size or with the rule off doesn't keep the old one.
10. The rule belongs in the rules digest, only for "rule on and all sizes fixed" (point 7).
11. **The PR lists every caller that solves with fixed sizes** (`_fixed_design`, nothing extendable, frozen myopic periods, studies and scenarios, `island_survival`'s own copy), each with "held" or "as today". A caller that compares two solves has the rows in both or in neither.
12. **Old frequency cuts (#3468):** `services/solver/cut_origin.py` assumes that a solve with fixed sizes holds no cuts (`record` returns early for `fixed_sizes == "capacity_run"`, `infeasible_line` is silent for any fixed size). Revisit both.

## Tests, each with a mutant that fails it

- Data centre, 4 generators, second transformer, all sizes fixed, through the live solve: UPS at 6.59 MWh, yearly cost unchanged at EUR 47.174 million, stored energy check passes. Mutant: rows skipped.
- The same design in the integrated run and in the live solve: same rows held, same yearly cost, same verdict of the island check. The hourly dispatch may differ until PR 0 of issue 47 reaches the live solve too: compare the verdicts that rest on the rows.
- The data centre as it is today (can't hold the rows): solves as today, and says so. Mutant: the sentence is missing.
- Infeasible with and without the rows: today's error. Mutant: the reserves are blamed.
- Outage ranking on the template: same result as before, to the last digit. Mutant: rows held there.
- Load shedding on, sizes too small for the reserves: the second result is kept. Sheds as much without them: the reserves aren't blamed.
- 60 Hz site with limits of 47.5 to 51.5 Hz: the settings are named, not the sizes.
- Number of solves counted: one when held, two when not, none added inside the integrated run.
- The mark is gone after a solve with a free size, and after one with the rule off; the campus study reads it from the saved file; an older file reads "not known".
- Fixed sizes and an old cut: the result says which cuts it used; a cut the sizes can't hold is named as a possible cause.
- Stopped during the first solve: no second solve.
- One stored result with fixed sizes reads out of date; one with a free size doesn't.
- "Sizing off" and "nothing extendable" each have a test of their own.

**In the same PR:** the docstring of `island.py` ("Dispatch-only solves skip the rows") and the same paragraph in `docs/superpowers/plans/2026-10-07-campus-island-operation.md`; the wording stands on this branch.

**Not in it:** room on the import and equal sharing between engines (PR 0 of issue 47); the templates' own settings (MG-REPAIR-1).
