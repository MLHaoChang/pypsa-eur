<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# E4-41 A supply counts for more than the branches it leaves by can carry

Status: needs-triage
Suggested rank: A (false pass)
Related: E4-38 (an open path at all), whose review (GK A2) asked for this issue

E4-38 asks whether an open path leads from a supply to a load, not how much it carries. The outage simulation and the analytic table still add up all counted supply on one copper plate.

**Hand case:** load 60 MW, diesel 50 MW at the site, 70 MW of wind behind a cable of 1 MW that is always open. 51 MW can reach the load, so all 24 h of the day are short. The simulation counts 120 MW and reads about 0.24 h. The study's notes name the wind farm ("counted in full, although the open branches at its bus carry 1 MW at most"); the figure does not change.

The note compares a supply with the branches at its own bus only: a narrow branch further on, or two supplies sharing one branch, is not named.

**Also in the co-optimisation** (`contingency_dispatch`): stage 2 has no flows either. A branch still to be sized counts as open at its largest permitted size, so the plan may rest a scenario on a supply behind a cable that the plan then does not build.

**Done when:**
- The hand case reads 24 h in the simulation and in the table.
- What reaches the loads in an hour is limited by the branches' ratings (a transport model: the largest flow from the supplies to the loads), or a result that could depend on it reads "not decided".
- In the co-optimisation a supply behind a branch that is not built serves nothing.
- The nine templates before and after.
