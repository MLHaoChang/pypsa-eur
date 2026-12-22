<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# E4-23 — The cost, reliability and CO₂ front leaves out the feeders

Status: ready-for-agent
Rank: B (proposed)
Area: E4, front (`services/adequacy/front.py`)

**What is wrong.** Each point's shortfall leaves out the outages of the feeders of loads that must stay on. The hub study, the Monte Carlo run and the loops count them (E4-13). On the data centre template the site transformer alone adds up to 43.8 h/yr to every point.

**Until then (E4-13).** A sentence beside the front names these feeders. No point says "met".

**Fix.** `front._mc_point` samples through `site_shortfall`, as the run and the loops do. Points stored before the fix read as out of date.
