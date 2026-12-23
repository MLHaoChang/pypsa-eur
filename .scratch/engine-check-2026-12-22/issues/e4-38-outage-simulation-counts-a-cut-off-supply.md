<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# E4-38 The outage simulation counts a supply that no open branch connects to the load

Status: needs-triage
Suggested rank: A (false pass)
Builder: the one of #3170 (`mc.py`); plan to GK A2 first
Related: E1-31 (the same cause in the reserve margin and the N-1 firm-power rule; `.scratch/adequacy-loops/issues/06-*` on claude/margin-loop-open-tie)

**Measured** on E1-31's hand case (load 60 MW, diesel 50 MW at the site, 70 MW of wind behind an ordinary cable shut in every hour, then a 40 MW grid import), outage rates of 1 %:

- Without a grid-import role the simulation counts the cut-off 70 MW: 0.23 h of lost load, where all 24 h are short.
- With the role it counts the import's 40 MW, though nothing can feed it.
- By the builder's reading, the analytic outage table and the contingency co-optimisation count it too. The outage sweep that solves the network again for each outage should be right; read, not run.

**Done when:**
- A supply counts only in the hours in which an open path leads from it to the load, in the simulation, the analytic table and the co-optimisation, with one shared function (E1-31's `_open_edges`, if it fits).
- The hand case gives 24 h; a cable shut for some hours counts by the hour.
- A supply on an island with its own load keeps its credit there.
- The nine templates before and after.
