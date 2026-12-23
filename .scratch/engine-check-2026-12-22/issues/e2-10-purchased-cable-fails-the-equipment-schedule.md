<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# E2-10 The investment buys cables that the equipment schedule rejects

Status: fix in #3239 (open), CABLE-80-1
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

**Where the 80 % comes from.** Nowhere outside the code. `CableAssumptions.derating = 0.8` is written as "grouping x soil x temperature, on the library's reference ampacity" and tagged `assumed`. It names no standard, no table and no laying condition. The library's own currents are tagged `assumed` too. So 0.8 is a usual planning value, not a sourced one, and the owner decides on it as an assumption.

**What changes in the nine templates.** Nothing. The investment was run on all nine with the library's current and with 80 % of it: same assets, same total cost, same open points. No template buys a library cable. One (`eh_ipp_hybrid`) needs a cable at 110 kV; the library has none there, so it stays "unresolved" with either rule. The rule matters for a user's own network with a medium-voltage cable that is too small.

**What a build has to do** (after a check by a second reader, points held against the code):

- The 80 % applies to library cables only. A cable derived from the network has the current `s_nom / (sqrt(3) x kV)` (`producers/campus.py:835`), which is already a rating.
- One rule in four places: the candidates, the overload check, the MILP and the compliance row. The load flow table already has a derating column (`df`), and the outage screen and the MILP already multiply by it, so a bought cable can carry 0.8 there. The hand-off files (RAW, DGS, EMT workbook) do not read that column and must then send the reduced current.
- A transformer choice changes the fault level, so the short-circuit withstand of a bought cable is checked again afterwards.
- The 80 % is shown and can be changed (finding E2-15).
- At 1.00 kA nothing in the library passes: the investment then says "unresolved" and gives no total that leaves the cable out without a word.

**For the owner.** Which rule holds for both?

1. (Recommended) The schedule's: derating, voltage drop and withstand count in the investment too. Reason: it is the stricter and shows its assumptions. Cables cost more in some runs.
2. The library's current as it is, in both. Reason: a user may have entered a current that is already reduced. The schedule then needs a sentence that no derating is taken.
3. Keep both, and flag a bought cable that the schedule rejects.

**Test.** For the three currents above, both parts name the same cable, or both say that none passes.
