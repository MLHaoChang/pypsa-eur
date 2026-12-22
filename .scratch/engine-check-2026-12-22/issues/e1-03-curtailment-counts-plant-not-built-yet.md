<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# E1-03: Curtailment counts the output of plant that is not built yet

Status: needs-triage
Rank: A

Plant that starts in a later period is shown as fully curtailed in the periods before.

**Reproduction.** Solar plant built in 2035, periods 2030 and 2035. On the shipped `eh_h2_hub_staged` template the same fault is large. Run `PYTHONPATH=pypsa-gui/backend:. python .scratch/engine-check-2026-12-22/harness/e1_findings.py` (case e1-03).

| | |
|---|---|
| Engine | 4 MW curtailed in 2030. Template, 2027: solar 62 206 and wind 176 555 MWh/yr; horizon wind 2 513 853 MWh (30.0 %) |
| Right | 0 MW. Template, 2027: solar 2 732 and wind 97 787 MWh/yr; horizon wind 1 940 733 MWh (about 24.8 %) |

Second route: the excess equals the full potential of the 2030 and 2035 candidates, counted by hand; dispatch is 0 in those hours.

**Who sees it.** Everyone on a staged project: Curtailment tab, carrier table, statistics table, project comparison.

**Line at fault** (under `pypsa-gui/`). `backend/services/results/curtailment.py:33-110`, `backend/services/results/carrier_kpis.py:95-160`, `backend/services/compare/curtailment.py:26-90`

**Fix and test.** Multiply the potential by the active-asset mask in one shared helper used by all three. Test: the toy gives 0, and the template 2 732 MWh/yr.
