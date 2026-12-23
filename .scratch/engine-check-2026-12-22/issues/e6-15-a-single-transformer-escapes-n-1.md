<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# E6-15 (B): a single transformer is not asked what happens when it fails, so it can win by avoiding the rule

Status: needs-info
Blocks: 33/11 kV transformers of 63 and 80 MVA in the library (TRAFO-PRICE-1)

**What is wrong.** The investment step asks two or more units to carry the load plus the margin when one is out. One unit is not asked. If the site was drawn with one transformer, one large unit and three smaller ones compete on price alone, and the result does not say that the single one has no spare.

**Where.** `gridspine/static/campus_invest.py`, `_trafo_candidates`: `if criteria.n_minus_1 and n >= 2 and s_n1 / (n - 1) * (1 + m) > rating` skips the check at `n == 1`; `if criteria.n_minus_1 and n_old >= 2 and n < 2` keeps a spare only where two or more were drawn.

**On purpose?** Yes. The module's text says "A single unit has no N-1 to size for", and the hydrogen hubs rely on it: one 220/110 kV unit at the grid connection, accepted by GK A (`.scratch/campus-library-gaps/issues/01-h2-hub-220-110kv-transformer.md`).

**Scope.** The grid connection's transformer is not part of this finding: the owner decided "one, no spare" for it (OUTAGE-DATA-2 and -4), so one unit stays allowed there and the study shows that it has no reserve. The finding is the choice between one and several units inside the site, where nobody accepted a single one.

**Numbers** (least-cost method, 33/11 kV, 20 % margin, without the bay count of E6-10; the prices are those of issue 06):

| Template, peak | Without 63 MVA | With 63 MVA at 1,281,400 EUR |
|---|---|---|
| Data centre, 38.9 MVA | 3 x 31.5 MVA, total 6,108,500 EUR; 63 MVA left with one out | 1 x 63 MVA, total 4,362,700 EUR; nothing left |
| Data centre, staged, 47.9 MVA | 3 x 31.5 MVA, total 6,336,200 EUR; 63 MVA left | 1 x 63 MVA, total 4,590,400 EUR; nothing left |

At 1,510,100 EUR for the 63 MVA unit the choice is the same. The data centre's grid checks have the same status in both cases, so nothing in the result warns.

**To decide.** (1) The search of issue 08 weighs the outage of a single unit against the cost of a spare; (2) the user says per transformer inside the site whether one unit is accepted, and the investment step asks N-1 where it is not; (3) one unit stays free, and the result names it as having no spare. (3) can come first in any case.

**Test.** A site drawn with one transformer, 63 MVA on offer: three smaller units are chosen where a spare is asked for, one unit where it is accepted, and the result says which. A grid connection keeps its single unit.
