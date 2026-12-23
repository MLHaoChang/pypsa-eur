<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# E4-44 The analytic loss-of-load table is wrong for small sites

Status: in progress (with E8-36's PR)
Rank: A
Found by: the microgrid builder, checking fixed MW steps for E8-36

`screening_analysis` (`services/adequacy/copt.py`) always calculates on a 1 MW grid. Four equal units (outage rates 30, 10, 10, 10 %) with a load that scales with them must give the same hours at every size. Exact enumeration: 8.6 h. The app: 8.6 h at 5 and 50 MW, 18.7 h at 1.5 MW, 43.1 h at 0.5 MW, 117.7 h at 0.1 MW. Unserved energy and the criticality table's euros are off in the same direction. The Monte Carlo has no such grid.

**Do:** let the step follow the unit sizes and the load, with a stated error bound and a limit on table size. Check sizes that aren't whole multiples of the step.

**Done when:** the table agrees with exact enumeration at every size, the nine templates are shown before and after, and saved results with the old table read out of date.
