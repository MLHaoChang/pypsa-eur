<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# E1-25 · A scenario solved before a corrected solve rule keeps its place in the ranking

Status: done (#3221); merged 2026-12-24, checked against master 2026-12-30

Rank A. Found in the review of E1-22.

**What happened.** The scenario comparison solves a changed copy of the project for each scenario and keeps a planning record. `comparison_state` compared that record by the network's inputs only. After an app update corrects how a project is solved (E1-22, the clean energy share per year), a scenario solved before it still read current and was ranked beside scenarios solved after it.

**Fix.** The planning record keeps the solve rules that reached the project when it ran. It reads out of date when a rule that reaches the project today is not among them, and the scenario then has no cost in the ranking. A record without that list is from before the rules, or no rule reached its project. A project that no rule reaches keeps its record as it was, field for field.

**Which network is asked.** The project, not the solved copy: a mix can leave out the asset that a rule is about, and the record is later compared with the project. Planning can also add a reserve margin from the scenario's firm floor, which the project does not have, so the rules are asked a second time with a margin set. That second answer counts where the scenario had a floor.

**Limit.** An old scenario whose mix left out that asset reads out of date once although its figures were right. Running it again settles it.
