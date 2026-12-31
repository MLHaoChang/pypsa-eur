<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# E4-26 · A link built in stages counts at its full size from the first stage

Status: done (#3177); merged 2026-12-25, checked against master 2026-12-30

Rank A. Found while building E8-15, confirmed by the engine review.

**What happened.** `activity.vintage_breakdown` read the sizes per period of generators and storage units only. A link (grid connection, converter, heat pump, electrolyser, cable, the two links of a split battery) or a store with sizes per period counted at the sum of its stages in every period. A link of 10 MW from 2030 plus 20 MW from 2040 read [30, 30] instead of [10, 30], so the hours of unserved load in the first stage came out too low.

**Fix.** The same reader now covers links and stores. A split battery carries its own MWh per period, so cells added later behind the same converters count from their own year.

**Stored results from before.** The reliability studies, the front, the FMEA and the stored report read out of date with the reason, only in a project with such links or stores. A stored business case does so where one of its lines takes its quantity from the capacity of such a link.

**Templates.** None has sizes per period (their stages are separate assets with a build year), before or after the solve.
