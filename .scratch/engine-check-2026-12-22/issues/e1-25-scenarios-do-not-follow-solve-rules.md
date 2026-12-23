<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# E1-25 · A scenario solved before a corrected solve rule keeps its place in the ranking

Status: ready-for-agent

Rank A. Found in the review of E1-22.

**What happened.** The scenario comparison solves a changed copy of the project for each scenario and keeps a planning record. `comparison_state` compared that record by the network's inputs only. After an app update corrects how a project is solved (E1-22, the clean energy share per year), a scenario solved before it still read current and was ranked beside scenarios solved after it.

**Fix.** The planning record keeps the solve rules the app ran by. It reads out of date when a rule that reaches the project today is not among them, and the scenario then has no cost in the ranking. A record without that list is from before the rules.

**Why all rules and not only those that reached the copy.** A mix can leave out the asset that a rule is about. The record is compared with the project before that change, so a list of only the rules that reached the copy would never match, and the scenario would read out of date for good.

**Limit.** An old scenario whose mix left out that asset reads out of date once although its figures were right. Running it again settles it.
