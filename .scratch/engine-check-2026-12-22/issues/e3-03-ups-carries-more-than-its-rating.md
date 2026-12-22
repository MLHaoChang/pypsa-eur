<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# A UPS carries more load than its rating

Status: ready-for-agent
Rank: A
Area: E3, control design and dynamics

The bridge check divides stored energy by the IT load and never compares the IT load with the UPS's rated power. An 8 MW UPS with 10 MWh carries 20 MW for 1,800 s and passes a 600 s requirement. By hand 8 MW is below 20 MW, so it cannot carry the load at all. The islanding event gives the same UPS 20 MW of relief.

The hub solve caps the relief at the rating (`Island-ups-relief-cap`), so the two engines disagree on the same UPS.

Who sees it: the bridge energy table and the UPS-bridged start.
Lines: `gridspine/static/frequency.py`, `e4_ups_bridged` (`autonomy`), `_ups_step`, `simulate`.
Fix: pass the rating and fail the bridge row by name when the IT load exceeds it; cap the relief. Test: 8 MW against 20 MW, and 20 MW against 20 MW.

Reproduce: `PYTHONPATH=.:pypsa-gui/backend python .scratch/engine-check-2026-12-22/harness/e3_findings.py` (section e3-03).
