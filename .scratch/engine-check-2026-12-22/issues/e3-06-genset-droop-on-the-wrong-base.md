<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# The genset droop reaches PSS/E on another base

Status: ready-for-agent
Rank: B
Area: E3, control design and dynamics

The campus droop is on rated MW. The DEGOV1 record sits on the machine's MVA, and TMAX in the same record is converted to it, but the droop is not. The battery's droop in the same pack is converted.

A 10 MW, 12.5 MVA genset with 4 % droop is written as 0.04. On 12.5 MVA that settles a 3 MW step at 49.52 Hz; the frequency check gives 49.40 Hz. The right value is 0.04 x 12.5 / 10 = 0.05, which gives 49.40 Hz. The genset looks 25 % stiffer in PSS/E than in the check.

Two routes: by hand, and a separate simulation of the record. That DEGOV1 reads droop on machine MVA is inferred from TMAX in the same record; the PSS/E library text was not available to confirm it. The steam turbine's TGOV1 droop has the same form (`_steam_governor`) and was not simulated. GGOV1 is right: its base is given as rated MW.

Line: `gridspine/handoff/campus_bundle.py`, `_degov1`, `_steam_governor`.
Fix: droop x MVA / MW, and K as its reciprocal. Test: the settled frequency of the record against the check.

Reproduce: `PYTHONPATH=.:pypsa-gui/backend python .scratch/engine-check-2026-12-22/harness/e3_findings.py` (section e3-06).
