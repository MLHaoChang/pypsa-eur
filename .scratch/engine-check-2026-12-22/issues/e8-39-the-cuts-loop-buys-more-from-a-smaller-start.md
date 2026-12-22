<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# E8-39 (B): the frequency-cuts loop buys a different battery for the same site, depending on where it starts

Status: needs-triage

**What is wrong.** The cuts are found once, for the design at that moment, and are never loosened. A small starting battery gives high requirements, and the design then keeps them. The loop does not say that a cheaper design passes the same checks.

**Numbers** (`harness/e8_cuts_and_tuning.py`, hub of the suite's end-to-end test, 20 MW load):

| Start | Battery | Cost | Still failing afterwards |
|---|---|---|---|
| Battery of 10 MW | 382.9 MW | 48,042 EUR | inertia in hour 0, no cut possible |
| Cuts taken back, solved, loop again | 327.4 MW | 42,489 EUR | the same |
| Battery of at least 60 MW | 268.2 MW | 36,571 EUR | the same |

The first design costs 31 % more than the third, and all three end with the same one failure. The third is not proven to be the cheapest.

**Line at fault.** `services/campus_island_cuts.py` `apply_loop`: `_merge` only tightens, and the loop ends as soon as no new cut is proposed.

**Fix.** Once the loop has passed, ask the campus run for the requirement at the final design and solve again with it, as long as the design still passes and gets cheaper. Until then, say on the page that the result is a design that passes, not the cheapest one. Test: the three starts end within 1 % of each other.
