<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# E1-61 An on/off unit's stored state is not rounded, so its minimum up time starts again

Status: closed, covered by E1-36 (its builder checked it on that branch, 2026-12-24)
Rank: A (GK A)
Found by: GK A (74), 2026-12-24; not repeated by the coordinator

The solver returns the state of a running unit as 0.9999999999999992, and PyPSA (`define_committable_variables_constraints`) compares it with whole numbers exactly at the start of a rolling window. The hours it has been on are counted too short and its minimum up time starts again. GK A's case: one hour on too long, 560.7 instead of 440.7 in that hour. Minimum down times are read the same way.

**Do**
1. Round the stored state after each window and each stage, in whole-number runs only. GridSpine's own solves already round.
2. A solve rule for stored plans solved in windows or stage by stage that this can reach, no others.

The extra start at each window with a minimum up time of 0 is E1-36, not this issue. If the builder can bring both in one small PR without a second round of out-of-date plans, that is welcome; GK A decides.

**Tests:** a minimum up time of several hours across a window's edge gives the plan of the solve in one piece; the same for a minimum down time; relaxed units unchanged.
