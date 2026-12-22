<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# E8-01 (A): the sizing loop's final cost leaves out the transformer it froze

Status: needs-triage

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
