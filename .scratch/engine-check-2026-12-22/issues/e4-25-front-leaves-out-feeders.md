<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# E4-25 — The cost, reliability and CO₂ front leaves out the feeders

Status: ready-for-agent
Rank: B (proposed)
Area: E4, front (`services/adequacy/front.py`)

**What is wrong.** Each point's shortfall leaves out the outages of the feeders of loads that must stay on. The hub study counts them. On the data centre template the site transformer alone adds up to 43.8 h/yr to every point.

**Fix.** `front._mc_point` counts them with the function that E4-13, part B, gives the run and the loops. No point says "met" today. Points stored before the fix read as out of date.
