<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# E8-15 (A): the peak check and the readiness facts read the entered size of a connection the solve sizes

Status: needs-triage

**What is wrong.** `services/adequacy/site_peak.py` `_own_mw` takes `p_nom` times `p_max_pu`, and `services/adequacy/eh_readiness.py` `_import_firm_mw` reads the entered `p_nom` too. For a link the solve sizes, that is the entered value and not the solved one (`p_nom_opt`). The peak check, the headroom and the smoothing check (`smoothing.py`) rest on it.

**Numbers.** Entered 0 MW, solved 30 MW, schedule 30 MW: the import counts as 0 MW. By reading, not run: `grid_readiness` then says that the connection "is normally open", though the plan uses it.

It is wrong without a schedule too, so it is not part of E8-12.

**Possible fix.** Read the solved size after a solve, as `copt.solved_capacity` does. What the check should say before the first solve, when only the entered size is known, is a question for the gatekeeper.

Rank A and its own issue: GK A2 (12), 22 December 2026.
