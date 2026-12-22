<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# E2-16 A site without a load gets no planning screen and no grid strength

Status: fixed by #3120 (open)
Rank: C
Size: S

**Already covered.** #3120 (issue 24) allows an empty load table when the network has no load, with a test. Nothing more to build; this file keeps the check.

**What.** A campus run of a site that has generation and storage but no load fails in two later studies. Both stop with:

> loads table has no rows for hour 2363; it covers []...

The load flow, the short-circuit study and the grid-code table of the same run work.

**Who sees it.** Anyone who runs the shipped template `eh_ipp_hybrid` through the campus study. The planning screen (outages) and the grid strength (short-circuit ratio at the converters) both read "failed". For a plant made of solar, wind and storage, the short-circuit ratio is one of the first figures a grid operator asks for. No wrong figure is shown.

**Line.** `gridspine/static/loadflow.py:83` (`_apply_loads`): a table without rows for the hour is refused, also when the network has no load. The refusal is right as long as the network has a load; the check after it (`uncovered`) already covers that case.

**Direction.** With no row in `net.load` and an empty table, there is nothing to apply and nothing to refuse. An empty table for a network that has loads stays refused.

**Test.** A site with one converter and no load: the planning screen and the strength study give figures; the same site with a load and an empty table is still refused.
