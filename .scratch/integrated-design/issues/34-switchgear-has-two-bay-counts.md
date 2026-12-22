<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# 34 The same switchgear has two quantities and two prices

Status: needs-triage
Size: S
Review: GK GridSpine, UX
Found by UX, 22 December 2026, in the pictures of issue 24's second PR. Older than that PR.

One run shows, for the switchgear of bus GRID (type SG_110_31p5):

| Place | Bays | Price |
|---|---|---|
| Investment | 3 | €1.03 M |
| Equipment schedule | 2 | €687 k |

**Cause.** `gridspine/static/campus_invest.py` `_bays` also counts the grid connection at the connection point's bus and the compensation at a bus. `_bays` in `pypsa-gui/backend/services/equipment_schedule.py` counts only transformers, cables and units.

**To do.** One function counts the bays, and both places call it. A test runs the study with compensation and compares quantity and price per bus.

**Open, for GK GridSpine:** do the grid connection's own bay and the compensation's bay belong to the campus? That decides which count is right.
