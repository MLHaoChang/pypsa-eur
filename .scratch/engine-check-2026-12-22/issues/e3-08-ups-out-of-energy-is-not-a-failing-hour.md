<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# A UPS that runs out of energy is not counted as a failing hour

Status: ready-for-agent
Rank: B
Area: E3, control design and dynamics

The study writes `autonomy_ok` per UPS and event, but the event's own verdict and the summary's failing hours do not read it. An islanding in which the UPS battery runs out, or the load never comes back, can read as a pass with a "no" in another table.

Found by reading, not reproduced as a whole campus run.
Lines: `gridspine/static/frequency.py`, `judge`, `_event_row`; `gridspine/drivers/campus_study.py`, `island_frequency_campus` (`failing_hours`).
Fix: add the UPS result to the event's verdict and to the failing hours. Test: a UPS with too little energy at one hour.

Reproduce: `PYTHONPATH=.:pypsa-gui/backend python .scratch/engine-check-2026-12-22/harness/e3_findings.py` (section none: found by reading).
