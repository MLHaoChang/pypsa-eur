<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# E8-01 (A): the sizing loop's final cost leaves out the transformer it froze

Status: done (#3096); merged 2026-12-22, checked against master 2026-12-30

**What is wrong.** Once the loop freezes the transformer at its library size, its annual cost is no longer in `cost_eur`, so the cost of the converged plan is too low by the whole transformer.

**Who sees it.** The design-intent comparison: its cost column (`services/compare/intent_table.py` `build_row`, `IntentComparisonSection.tsx`). Every run with a full-year solve (`reduce` on, the default) is affected, because that solve always freezes the library assets. The chain feedback's `cost_eur` reads the same row.

**Numbers.** The test campus of `tests/test_sizing_loop_runner.py`, first 24 hours weighted to a year, transformer at 100,000 EUR/MVA/yr, library 63/80/100/125 MVA:

| | EUR/yr |
|---|---|
| shown, converged, transformer 125 MVA | 68,090,177 |
| right: same cuts, transformer extendable and pinned at 125 MVA (cost in the objective) | 80,590,177 |
| difference | 12,500,000 = 125 x 100,000 |

The second route is the arithmetic itself: the gap equals size times unit cost to the euro.

**It turns the ranking round.** Both plans pass every check: 100 MVA costs 78,958,498 and 125 MVA 80,590,177. The loop would show 68,958,498 and 68,090,177, so the dearer plan looks cheaper.

**A false warning beside it.** When a round is solved after the freeze, the result says "LP cost fell ... so a cut was lost". No cut was lost; the transformer left the objective.

**Line at fault.** `sizing_loop_runner._freeze` sets `p_nom_extendable = False`; PyPSA's objective holds no capital cost for a fixed asset, and `solve_once` returns `n.objective` as `cost_eur`.

**Fix.** Keep the link extendable with `p_nom_min = p_nom_max = size`, or add size x capital cost to `cost_eur`. The first also closes E8-02. Test: frozen cost equals the pinned solve's cost, and the cost does not fall between rounds.

## Comments

Built: `_freeze` holds the link by equal bounds; it stays extendable with its `p_nom` as entered. 24 h campus: 68,090,177 before, 80,590,177 EUR/yr now, the pinned solve's cost.

The gatekeeper's GO on the plan (22 December 2026) set these conditions:

- **C1** Built link: p_nom, limits and extendable stay as entered in every round. Check the need against its own rating before the library. The result says it is existing, was not resized, and the typed sizes were not used.
- **C2** A check or cut on an assumed rating says "(assumed rating)". Test: tag missing, rating typed, rating saved.
- **C3** Choose only sizes up to the link's p_nom_max. None covers the need: fail with an import cut at the largest allowed. None allowed at all: refuse by name before the first solve. `p_nom_set` counts as a size the user fixed.
- **C5** "A cut was lost" compares two rounds only when their frozen sizes are the same. A test keeps the warning for a cut that really was lost.
- **C6** PR body: every reader of the link's p_nom in the loop's solve chain and on the solved copy (forward checks, `firm_power`, BESS table, `sheet_from_solved`, chain feedback) and what each reads now.
- **C7** An old pick reads out of date only where the new rule can give another figure (the link has a capital cost, was fixed, or has a p_nom_max below the picked size), with its own reason: the compared costs left out the transformer, run the comparison again. Any other old pick stays as it is. Test both sides with a file master wrote.
- **C8** Chain feedback's RAM check gets the transformer through `capacities()`: name each changed expectation, give one before/after.
