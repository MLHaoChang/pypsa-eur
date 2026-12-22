<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# An empty battery holds the island's frequency

Status: ready-for-agent
Rank: A
Area: E3, control design and dynamics

The frequency check gives a battery its full power whatever it has stored. The stored energy is read for UPSs only.

Load step of 3 MW, genset 10 MW at 5 MW, battery 20 MW. With 20 MWh and with 0 MWh stored the engine gives the same figures: 0.48 Hz/s, lowest 49.76 Hz, pass. With the battery empty the genset is alone: 2.49 Hz/s and 48.75 Hz, a fail at the shipped 1 Hz/s limit (separate integration).

The only energy check for a grid-forming battery covers event E1 while cold gensets start. With the gensets already running there is no such row, and E2, E3 and E5 never have one.

Who sees it: every event at an hour when the battery is empty (or full, for a surplus).
Lines: `gridspine/static/frequency.py`, `units_from_campus` (`soc` reaches UPSs only) and `_gfm_bridge` (returns nothing without a cold genset).
Fix: limit the battery's upward power at zero stored energy and downward power when full, and count its energy over the event. Without a stored-energy figure the row reads "not checked". Test: the same step at 20 MWh and at 0 MWh.

Reproduce: `PYTHONPATH=.:pypsa-gui/backend python .scratch/engine-check-2026-12-22/harness/e3_findings.py` (section e3-02).
