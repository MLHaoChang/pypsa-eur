<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# E2-10 The investment buys cables that the equipment schedule rejects

Status: needs-info
Rank: B
Size: S

**What.** Two parts choose a cable from the same library for the same current and use different rules. The investment takes the library's current as it is. The equipment schedule takes 80 % of it (grouping, soil, temperature), and also checks voltage drop and short-circuit withstand.

Current with 1 km of cable, 20 % margin, shipped library, 20 kV:

| Current | Investment buys | Equipment schedule needs |
|---|---|---|
| 0.30 kA | 1 x 240 mm2 | 1 x 400 mm2 |
| 0.45 kA | 2 x 150 mm2 | 2 x 240 mm2 |
| 1.00 kA | 3 x 400 mm2 | nothing in the library passes |

At 11 and 33 kV the pattern is the same. The compliance row "cable loading" then passes at up to 83 % of the undiminished current, which is 104 % of what the schedule allows.

**Who sees it.** The investment table and its cost, the cable row of the grid-code table, and the equipment schedule of the same run.

**Line.** `gridspine/static/campus_invest.py:631` (`_cable_candidates`) and `:695` (overload above 100 % of `max_i_ka`) against `gridspine/static/campus_ratings.py` (`choose_cable`, `CableAssumptions.derating`).

**For the owner.** Which rule holds for both?

1. (Recommended) The schedule's: derating, voltage drop and withstand count in the investment too. Reason: it is the stricter and shows its assumptions. Cables cost more in some runs.
2. The library's current as it is, in both. Reason: a user may have entered a current that is already reduced. The schedule then needs a sentence that no derating is taken.
3. Keep both, and flag a bought cable that the schedule rejects.

**Test.** For the three currents above, both parts name the same cable, or both say that none passes.
