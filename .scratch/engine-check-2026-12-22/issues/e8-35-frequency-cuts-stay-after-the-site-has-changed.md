<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# E8-35 (B): frequency cuts found for an earlier site stay in force without a note

Status: needs-triage

**What is wrong.** Applied cuts are fixed numbers for given hours, found for the site as it was. When the load changes, they stay. The next solve still buys for the old load, the campus run then passes, and the loop answers "nothing to apply". The page lists the applied cuts but does not say that they belong to an earlier site.

**Numbers** (`harness/e8_cuts_after_change.py`, hub of the suite's end-to-end test):

| Order | Battery | Cost | Inertia asked |
|---|---|---|---|
| 20 MW load, loop | 382.9 MW | 48,042 EUR | 507 MWs |
| **then 16 MW load, solve, campus run, loop again** | **382.9 MW** | **47,642 EUR** | **507 MWs** |
| 16 MW load from the start, loop | 262.5 MW | 35,602 EUR | 356 MWs |

The battery is 46 % too large and the design 34 % too dear. The opposite case, a load that grows, is caught: the campus run then proposes tighter cuts (read, not run).

**Line at fault.** `services/campus_island_cuts.py`: `_merge` only ever tightens, and `get_cuts` compares nothing with the current network.

**Fix.** Store with each cut the fingerprint of the inputs it was found for. When it differs, say so and offer "take the cuts back and search again". Test: the table above.
