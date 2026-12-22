<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# 30 Published failure data where the templates have none

Status: ready-for-agent: the table waits for nothing, values go into the templates after OUTAGE-DATA-3, builder session_01G7qCujivZVhezLxTxntsGc; data first, no product code
Size: M
Review: GK A2; the owner chooses where published values differ
Blocked by: - (same files as OUTAGE-DATA-2 and -3 for the values themselves)

**Goal:** A table of published failure rates and repair times, so that the hybrid plant and concentrate can be judged at all.

**Why (2):** a missing failure rate refuses "Validated" (VALIDATED-1), however small the unit.

**Why:** a site whose main producers have no failure data stays "not decided" (issue 16, T3). Which figures lack a source: `.scratch/template-outage-data/issues/01-failure-figures-in-the-templates.md` on `claude/sourced-outage-data`.

1. **No data today:** wind turbines, PV (inverter block, not the whole park; the data centre's rooftop solar of 4 MW and the microgrid's PV too), ammonia synthesis, crushers, mills, flotation, stores and tanks.
2. **Data without a source:** gensets (3 %, 24 h), diesels (5 %, 48 h), electrolysers (4 %, 48 h), fuel cells (5 %, 36 h), batteries (2 %, 24 h).
3. Per value: document, table or page, what was measured, unit it holds for, failures a year and hours to repair apart from planned stops, and whether it is per machine or per site.
4. Published values that differ by more than a factor of two: both, with the result each gives on the template.
5. No good source: say so. The result then stays "not decided"; no value is made up.
6. On-site fuel store with its transfer pumps: the library's 0.05 a year and 24 h are judgement; on the microgrid they take 0.46 of the 3 h/yr.
