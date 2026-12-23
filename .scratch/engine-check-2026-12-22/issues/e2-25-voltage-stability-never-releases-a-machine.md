<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# E2-25 The voltage stability sweep keeps a machine at its reactive limit when it could hold its voltage again

Status: ready-for-agent
Rank: A by the rule (a wrong figure without a note), small in size
Size: S

**What.** `gridspine/static/voltage_stability.py` (`_run` and `_Probe.solve`) solves with pandapower's `enforce_q_lims`. That option fixes a machine that goes beyond a limit and never releases it in the same solve. When other machines are fixed after it, the first one can be left giving its highest reactive power at a voltage above its set value, or its lowest at a voltage below.

**Example.** IEEE 118-bus grid at 105 % load, 57 single-line outages compared with a solve that releases (`gridspine/static/q_limits.py`, E2-21). In 2 of 57 the voltages differ. The largest difference is line 150 out, bus 104: 0.955 pu with pandapower's option, 0.965 pu with release.

**What did not change.** The largest load at that bus (the nose of the P-V curve) is 173.8 MW with both. Only this one bus was searched.

**Who sees it.** Nobody in the app today, as far as I found: the campus grids that this sweep runs on have no machine that holds a voltage. It starts to matter when one does.

**Lines.** `gridspine/static/voltage_stability.py` `_run`, `_Probe.solve`.

**Fix.** Use `q_limits.solve` for each point, with the point before as its start.
